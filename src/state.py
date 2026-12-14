from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import threading
import time
from typing import Callable

VALID_DIRECTIONS = ("up", "down", "left", "right", "none")
VALID_BUTTONS = ("a", "b")

PLAYER_COLORS = [
    "#FF5964",
    "#2EC4B6",
    "#FFCA3A",
    "#38BDF8",
    "#B388EB",
    "#FF9F1C",
    "#6BF178",
    "#FF6B9D",
]
PLAYER_SHAPES = ["circle", "square", "triangle", "star", "diamond", "drop"]
# Medidas de ping que se recuerdan; vale la menor, la menos afectada por picos.
RTT_SAMPLES = 8


@dataclass
class Player:
    id: str
    number: int
    name: str
    color: str
    shape: str
    connected_at: float
    last_ping_at: float
    is_capitan: bool = False
    last_input_at: float = 0.0
    rtt: float | None = None  # ida y vuelta al móvil en segundos, medida por el servidor
    input_state: dict = field(
        default_factory=lambda: {
            "direction": "none",
            "buttons": {"a": False, "b": False},
        }
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "number": self.number,
            "name": self.name,
            "color": self.color,
            "shape": self.shape,
            "connected_at": self.connected_at,
            "last_ping_at": self.last_ping_at,
            "is_capitan": self.is_capitan,
            "last_input_at": self.last_input_at,
            "input_state": {
                "direction": self.input_state["direction"],
                "buttons": dict(self.input_state["buttons"]),
            },
        }


class LobbyState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._players: dict[str, Player] = {}
        self._counter = 0
        self._input_listener: Callable[[Player, str, str | None, str | None], None] | None = None
        self._event_listener: Callable[[str, Player], None] | None = None
        self._fullscreen_listener: Callable[[], None] | None = None
        self._haptic_listener: Callable[[str, list[int]], None] | None = None
        self._pause_listener: Callable[[], bool | None] | None = None
        self._roster_locked = False
        self._away: dict[str, Player] = {}
        self._sound_listener: Callable[[str, str], None] | None = None
        self._ping_listener: Callable[[str], None] | None = None
        self._rtt_samples: dict[str, deque[float]] = {}

    def _recalculate_capitan_locked(self) -> None:
        if not self._players:
            return
        oldest_id = min(self._players.values(), key=lambda p: p.connected_at).id
        for p in self._players.values():
            p.is_capitan = (p.id == oldest_id)

    def get_capitan_id(self) -> str | None:
        with self._lock:
            for p in self._players.values():
                if p.is_capitan:
                    return p.id
            return None

    def is_capitan(self, player_id: str) -> bool:
        with self._lock:
            player = self._players.get(player_id)
            return bool(player and player.is_capitan)

    def set_input_listener(
        self,
        callback: Callable[[Player, str, str | None, str | None], None] | None,
    ) -> None:
        with self._lock:
            self._input_listener = callback

    def set_event_listener(
        self,
        callback: Callable[[str, Player], None] | None,
    ) -> None:
        with self._lock:
            self._event_listener = callback

    def set_fullscreen_listener(
        self,
        callback: Callable[[], None] | None,
    ) -> None:
        with self._lock:
            self._fullscreen_listener = callback

    def trigger_fullscreen_toggle(self, player_id: str | None = None) -> bool:
        with self._lock:
            if player_id is not None:
                player = self._players.get(player_id)
                if player is None or not player.is_capitan:
                    return False
            listener = self._fullscreen_listener

        if listener is not None:
            try:
                listener()
            except Exception:
                pass
        return True

    def set_haptic_listener(
        self,
        callback: Callable[[str, list[int]], None] | None,
    ) -> None:
        with self._lock:
            self._haptic_listener = callback

    def send_haptic(self, player_id: str, pattern: list[int]) -> bool:
        """Pide que vibre el mando de un jugador. Retorna False si no se puede."""
        with self._lock:
            if player_id not in self._players:
                return False
            listener = self._haptic_listener

        if listener is None:
            return False
        try:
            listener(player_id, pattern)
        except Exception:
            return False
        return True

    def set_sound_listener(
        self,
        callback: Callable[[str, str], None] | None,
    ) -> None:
        with self._lock:
            self._sound_listener = callback

    def send_sound(self, player_id: str, name: str) -> bool:
        """Pide que suene un efecto en el mando de un jugador. Retorna False si no se puede."""
        with self._lock:
            if player_id not in self._players:
                return False
            listener = self._sound_listener

        if listener is None:
            return False
        try:
            listener(player_id, name)
        except Exception:
            return False
        return True

    def set_ping_listener(self, callback: Callable[[str], None] | None) -> None:
        with self._lock:
            self._ping_listener = callback

    def send_ping_rtt(self, player_id: str) -> bool:
        """Pide medir el retardo del móvil de un jugador. Retorna False si no se puede."""
        with self._lock:
            if player_id not in self._players:
                return False
            listener = self._ping_listener

        if listener is None:
            return False
        try:
            listener(player_id)
        except Exception:
            return False
        return True

    def record_rtt(self, player_id: str, rtt: float) -> None:
        with self._lock:
            player = self._players.get(player_id)
            if player is None:
                return
            samples = self._rtt_samples.setdefault(player_id, deque(maxlen=RTT_SAMPLES))
            samples.append(rtt)
            player.rtt = min(samples)

    def set_pause_listener(self, callback: Callable[[], bool | None] | None) -> None:
        with self._lock:
            self._pause_listener = callback

    def trigger_pause(self, player_id: str) -> str:
        """Retorna "paused", "resumed", "unavailable" o "forbidden"."""
        with self._lock:
            player = self._players.get(player_id)
            if player is None or not player.is_capitan:
                return "forbidden"
            listener = self._pause_listener

        paused = listener() if listener is not None else None
        if paused is None:
            return "unavailable"
        return "paused" if paused else "resumed"

    def set_roster_locked(self, locked: bool) -> None:
        """Con la lista cerrada solo pueden volver quienes ya estaban."""
        with self._lock:
            self._roster_locked = locked
            if not locked:
                self._away.clear()

    def _rejoin_locked(self, name: str, previous_id: str | None) -> Player | None:
        player = self._away.get(previous_id or "")
        if player is None or (name and name != player.name):
            player = next((p for p in self._away.values() if name and p.name == name), None)
        if player is None:
            return None
        del self._away[player.id]
        player.input_state = {"direction": "none", "buttons": {"a": False, "b": False}}
        player.last_ping_at = time.time()
        # Puede volver por otra red: el retardo se mide de nuevo.
        player.rtt = None
        self._rtt_samples.pop(player.id, None)
        self._players[player.id] = player
        self._recalculate_capitan_locked()
        return player

    def add_player(self, name: str = "", previous_id: str | None = None) -> Player | None:
        """Retorna None si la lista está cerrada y no es un jugador que vuelve."""
        with self._lock:
            if self._roster_locked:
                player = self._rejoin_locked((name or "").strip()[:16], previous_id)
                listener = self._event_listener
            else:
                player = None
        if self._roster_locked:
            if player is not None and listener is not None:
                try:
                    listener("join", player)
                except Exception:
                    pass
            return player

        with self._lock:
            self._counter += 1
            n = self._counter
            clean_name = (name or "").strip()[:16] or f"Jugador {n}"
            now = time.time()
            player = Player(
                id=f"p{n}",
                number=n,
                name=clean_name,
                color=PLAYER_COLORS[(n - 1) % len(PLAYER_COLORS)],
                shape=PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
                connected_at=now,
                last_ping_at=now,
                is_capitan=False,
                last_input_at=now,
                input_state={
                    "direction": "none",
                    "buttons": {"a": False, "b": False},
                },
            )
            self._players[player.id] = player
            self._recalculate_capitan_locked()
            listener = self._event_listener

        if listener is not None:
            try:
                listener("join", player)
            except Exception:
                pass
        return player

    def remove_player(self, player_id: str) -> None:
        removed: Player | None = None
        with self._lock:
            removed = self._players.pop(player_id, None)
            if removed is not None and self._roster_locked:
                self._away[removed.id] = removed
            self._recalculate_capitan_locked()
            listener = self._event_listener

        if listener is not None and removed is not None:
            try:
                listener("leave", removed)
            except Exception:
                pass

    def trigger_ping(self, player_id: str) -> bool:
        with self._lock:
            player = self._players.get(player_id)
            if player is None:
                return False
            player.last_ping_at = time.time()
            listener = self._event_listener

        if listener is not None and player is not None:
            try:
                listener("ping", player)
            except Exception:
                pass
        return True

    def update_player_input(
        self,
        player_id: str,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            player = self._players.get(player_id)
            if player is None:
                return False
            now = time.time()
            updated = False
            if action == "direction_change" and direction in VALID_DIRECTIONS:
                player.input_state["direction"] = direction
                player.last_input_at = now
                updated = True
            elif action == "press" and button in VALID_BUTTONS:
                player.input_state["buttons"][button] = True
                player.last_input_at = now
                updated = True
            elif action == "release" and button in VALID_BUTTONS:
                player.input_state["buttons"][button] = False
                player.last_input_at = now
                updated = True

            listener = self._input_listener

        if updated and listener is not None:
            try:
                listener(player, action, direction, button)
            except Exception:
                pass
        return updated

    def get_player_input(self, player_id: str) -> dict | None:
        with self._lock:
            player = self._players.get(player_id)
            if player is None:
                return None
            return {
                "direction": player.input_state["direction"],
                "buttons": dict(player.input_state["buttons"]),
                "last_input_at": player.last_input_at,
            }

    def snapshot(self) -> list[Player]:
        with self._lock:
            return list(self._players.values())
