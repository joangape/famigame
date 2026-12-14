"""Prepara la WiFi del equipo al arrancar el juego (requiere NetworkManager).

Si no hay una red disponible, crea un punto de acceso abierto para los móviles.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
import shutil
import subprocess
import threading
import time
from typing import Callable

HOTSPOT_SSID = "famigame_wifi"
HOTSPOT_IP = "10.42.0.1"
KNOWN_WIFI_TIMEOUT = 60.0
_POLL_SECONDS = 1.0


class NetworkError(RuntimeError):
    pass


def run_nmcli(args: list[str]) -> str:
    try:
        result = subprocess.run(
            ["nmcli", *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=40.0,
            env={**os.environ, "LC_ALL": "C.UTF-8"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise NetworkError(str(exc)) from exc
    if result.returncode != 0:
        raise NetworkError(result.stderr.strip() or f"nmcli salió con código {result.returncode}")
    return result.stdout


def can_manage_network() -> bool:
    return shutil.which("nmcli") is not None


@dataclass(frozen=True)
class NetworkInfo:
    mode: str  # "adhoc" (WiFi propia), "wlan", "cable" o "none"
    ssid: str | None = None


def _devices(run: Callable[[list[str]], str]) -> list[tuple[str, str, str, str]]:
    """Lista de (dispositivo, tipo, estado, conexión)."""
    out = run(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"])
    rows = (line.split(":", 3) for line in out.splitlines())
    return [(r[0], r[1], r[2], r[3]) for r in rows if len(r) == 4]


def _has_cable(devices: list[tuple[str, str, str, str]]) -> bool:
    return any(
        kind == "ethernet" and state.startswith("connected") and "externally" not in state
        for _, kind, state, _ in devices
    )


def _active_ssid(run: Callable[[list[str]], str]) -> str | None:
    out = run(["-t", "-f", "ACTIVE,SSID", "device", "wifi", "list", "--rescan", "no"])
    for line in out.splitlines():
        if line.startswith("yes:"):
            return line[4:].replace("\\:", ":").replace("\\\\", "\\")
    return None


def describe_network(run: Callable[[list[str]], str] = run_nmcli) -> NetworkInfo | None:
    """Cómo está conectada la consola, sin cambiar nada. None si no se puede saber."""
    try:
        devices = _devices(run)
        for _, kind, state, connection in devices:
            if kind == "wifi" and state.startswith("connected"):
                if connection == HOTSPOT_SSID:
                    return NetworkInfo("adhoc", HOTSPOT_SSID)
                # El nombre de la conexión no siempre coincide con el SSID.
                return NetworkInfo("wlan", _active_ssid(run) or connection)
        return NetworkInfo("cable" if _has_cable(devices) else "none")
    except NetworkError:
        return None


class NetworkSetup:
    """Fases: checking -> [waiting] -> [creating] -> done."""

    def __init__(
        self,
        run: Callable[[list[str]], str] = run_nmcli,
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[float], bool] | None = None,
        timeout: float = KNOWN_WIFI_TIMEOUT,
    ) -> None:
        self._run = run
        self._clock = clock
        self._cancel = threading.Event()
        # `wait` devuelve True si se ha cancelado mientras esperaba.
        self._wait = wait or self._cancel.wait
        self.timeout = timeout
        self.phase = "checking"
        self.hotspot = False
        self.error: str | None = None
        self.info: NetworkInfo | None = None
        self._deadline: float | None = None
        self._thread: threading.Thread | None = None

    @property
    def finished(self) -> bool:
        return self.phase == "done"

    @property
    def seconds_left(self) -> int:
        if self._deadline is None:
            return 0
        return max(0, math.ceil(self._deadline - self._clock()))

    def start(self) -> None:
        self._thread = threading.Thread(target=self.execute, name="famigame-wifi", daemon=True)
        self._thread.start()

    def execute(self) -> None:
        try:
            self._setup()
        except Exception as exc:  # El juego debe poder informar y seguir.
            self.error = str(exc)
            print(f"[WIFI] {self.error}", flush=True)
        finally:
            self.info = describe_network(self._run)
            self.phase = "done"

    def shutdown(self) -> None:
        """Cancela la preparación y apaga el punto de acceso, para volver a la WiFi habitual."""
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(timeout=45.0)
        if self.hotspot:
            try:
                self._run(["connection", "down", HOTSPOT_SSID])
            except NetworkError as exc:
                print(f"[WIFI] No se pudo apagar {HOTSPOT_SSID}: {exc}", flush=True)

    def _wifi_device(self) -> tuple[str, str, str]:
        """(dispositivo, estado, conexión) de la primera tarjeta WiFi."""
        for device, kind, state, connection in _devices(self._run):
            if kind == "wifi":
                return device, state, connection
        raise NetworkError("No se ha encontrado ninguna tarjeta WiFi")

    def _setup(self) -> None:
        device, state, connection = self._wifi_device()

        # Punto de acceso que quedó encendido de una ejecución anterior.
        if connection == HOTSPOT_SSID and state.startswith("connected"):
            self.hotspot = True
            return

        # Con cable de red los móviles ya pueden llegar: no se toca la WiFi.
        if _has_cable(_devices(self._run)):
            return

        radio_off = self._run(["radio", "wifi"]).strip() == "disabled"
        if radio_off:
            self._run(["radio", "wifi", "on"])
        elif state.startswith("connected"):
            return

        # "connecting": al arrancar la Pi puede haber una conexión a medias; no se interrumpe.
        if radio_off or state.startswith("connecting"):
            if self._wait_for_known_wifi():
                return

        if not self._cancel.is_set():
            self._create_hotspot(device)

    def _wait_for_known_wifi(self) -> bool:
        """True si no hay que crear el punto de acceso (conectada o cancelado)."""
        self._deadline = self._clock() + self.timeout
        self.phase = "waiting"
        while self._clock() < self._deadline:
            if self._wifi_device()[1].startswith("connected"):
                return True
            if self._wait(_POLL_SECONDS):
                return True
        return False

    def _create_hotspot(self, device: str) -> None:
        self.phase = "creating"
        try:
            self._run(["connection", "delete", HOTSPOT_SSID])
        except NetworkError:
            pass  # No existía.
        # `nmcli device wifi hotspot` obliga a poner contraseña; por eso se define a mano.
        self._run(
            [
                "connection", "add",
                "type", "wifi",
                "ifname", device,
                "con-name", HOTSPOT_SSID,
                "autoconnect", "no",
                "ssid", HOTSPOT_SSID,
                "802-11-wireless.mode", "ap",
                "802-11-wireless.band", "bg",
                "ipv4.method", "shared",
                "ipv4.addresses", f"{HOTSPOT_IP}/24",
                "ipv6.method", "disabled",
            ]
        )
        self._run(["--wait", "30", "connection", "up", HOTSPOT_SSID])
        self.hotspot = True
