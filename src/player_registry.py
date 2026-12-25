from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
import unicodedata

MAX_NAME_LENGTH = 16
FORMAT_VERSION = 1


def default_players_file() -> Path:
    """Fuera de la carpeta del código, para sobrevivir a las actualizaciones."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return Path(base) / "famigame" / "players.json"


def clean_name(name: str) -> str:
    """Nombre listo para mostrar y guardar: sin espacios sobrantes ni caracteres de control."""
    text = unicodedata.normalize("NFC", name)
    # Cs: mitades sueltas de un emoji, que no se pueden escribir en UTF-8.
    text = "".join(" " if unicodedata.category(c) == "Cc" else c for c in text if unicodedata.category(c) != "Cs")
    text = " ".join(text.split())[:MAX_NAME_LENGTH].rstrip()
    return text if name_key(text) else ""


def name_key(name: str) -> str:
    """Clave de comparación: ignora mayúsculas, tildes y espacios, pero distingue ñ de n."""
    kept: list[str] = []
    for char in unicodedata.normalize("NFD", name.casefold()):
        if unicodedata.combining(char):
            if char == "\u0303" and kept and kept[-1] == "n":
                kept[-1] = "ñ"
        elif unicodedata.category(char) not in ("Cf", "Mn", "Me"):  # invisibles
            kept.append(char)
    return " ".join("".join(kept).split())


class PlayerRegistry:
    """Jugadores conocidos, del más reciente al más antiguo.

    El orden de la lista es la antigüedad: la Pi no tiene reloj con pila y sin red su
    hora no es fiable. Sin ruta, solo vive en memoria.
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()  # protege los datos
        self._save_lock = threading.Lock()  # una sola escritura a la vez
        self._data: dict = {"version": FORMAT_VERSION, "players": []}
        self._dirty = False
        if path is not None:
            self._load(path)

    def _load(self, path: Path) -> None:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return
        except OSError as err:
            # Puede estar intacto: no se escribe encima.
            print(f"No se pueden leer los jugadores guardados: {err}", file=sys.stderr)
            self._path = None
            return
        try:
            data = json.loads(raw)
            if not isinstance(data["players"], list):
                raise ValueError("falta la lista de jugadores")
            keys = [name_key(record["name"]) for record in data["players"]]
            if not all(keys) or len(set(keys)) != len(keys):
                raise ValueError("nombres vacíos o repetidos")
            self._data = data
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as err:
            print(f"Fichero de jugadores dañado, se aparta: {err}", file=sys.stderr)
            self._set_aside(path)

    def _set_aside(self, path: Path) -> None:
        n = 1
        while (target := path.with_name(f"{path.name}.corrupt-{n}")).exists():
            n += 1
        try:
            os.replace(path, target)
        except OSError as err:
            print(f"No se pudo apartar: {err}", file=sys.stderr)
            self._path = None

    def names(self) -> list[str]:
        with self._lock:
            return [record["name"] for record in self._data["players"]]

    def find(self, name: str) -> str | None:
        """El nombre tal como se registró, o None si no se conoce."""
        key = name_key(name)
        return next((known for known in self.names() if name_key(known) == key), None)

    def suggest_name(self) -> str:
        keys = {name_key(name) for name in self.names()}
        n = 1
        while name_key(f"Jugador {n}") in keys:
            n += 1
        return f"Jugador {n}"

    def remember(self, name: str) -> None:
        """Pone al jugador el primero, y lo registra si es nuevo. No escribe en disco."""
        key = name_key(name)
        with self._lock:
            players = self._data["players"]
            index = next((i for i, r in enumerate(players) if name_key(r["name"]) == key), None)
            if index == 0:
                return
            players.insert(0, {"name": name} if index is None else players.pop(index))
            self._dirty = True

    def rename(self, name: str, new_name: str) -> None:
        """Conserva la posición y el resto de sus datos. No escribe en disco."""
        key = name_key(name)
        with self._lock:
            for record in self._data["players"]:
                if name_key(record["name"]) == key and record["name"] != new_name:
                    record["name"] = new_name
                    self._dirty = True

    def forget(self, name: str) -> None:
        """No escribe en disco."""
        key = name_key(name)
        with self._lock:
            players = self._data["players"]
            kept = [record for record in players if name_key(record["name"]) != key]
            if len(kept) != len(players):
                self._data["players"] = kept
                self._dirty = True

    def save(self) -> bool:
        """Escritura atómica: un corte de corriente deja el fichero viejo o el nuevo."""
        with self._save_lock:
            with self._lock:
                if self._path is None or not self._dirty:
                    return True
                content = json.dumps(self._data, ensure_ascii=False, indent=2)
                self._dirty = False
            path = self._path
            temp = path.with_name(path.name + ".tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(temp, "w", encoding="utf-8") as file:
                    file.write(content)
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(temp, path)
                self._sync_folder(path.parent)
            except (OSError, ValueError) as err:
                print(f"No se pudieron guardar los jugadores: {err}", file=sys.stderr)
                with self._lock:
                    self._dirty = True  # se reintenta en la próxima entrada
                return False
            return True

    @staticmethod
    def _sync_folder(folder: Path) -> None:
        try:
            fd = os.open(folder, os.O_RDONLY)
        except OSError:
            return  # en Windows no se puede abrir una carpeta
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)
