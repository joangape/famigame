from __future__ import annotations

from dataclasses import dataclass
import functools
import math
import random
import threading

import pygame

from src.audio import SoundEngine
from src.host_ui import (
    ACCENT_CORAL,
    ACCENT_MINT,
    ACCENT_YELLOW,
    CARD_WHITE,
    DOT_CREAM,
    INK_DARK,
    _draw_shadow_card,
    _star_points,
    draw_cute_avatar,
)
from src.minigames.base import BaseMinigame
from src.minigames.reflexes import ReflexesMinigame
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
POND_LEFT: float = 16.0
POND_WIDTH: float = 1248.0
DOCK_Y: float = 204.0
WATER_TOP: float = 216.0
POND_BOTTOM: float = 708.0
ROD_TIP_Y: float = 166.0
# La caña se mueve dentro del tramo de su muelle, dejando sitio para el pescador.
ROD_MARGIN_LEFT: float = 48.0
ROD_MARGIN_RIGHT: float = 16.0
ROD_SPEED: float = 220.0

DURATION: float = 90.0
CHARGE_TIME: float = 1.2
MIN_DEPTH: float = 270.0
MAX_DEPTH: float = 660.0
SINK_SPEED: float = 700.0

# Picada: cuanto más cerca pase el pez, más probable es que muerda.
BITE_RADIUS: float = 60.0
BITE_RATE: float = 1.8  # picadas por segundo con el pez encima del anzuelo
MIN_BITE_DELAY: float = 0.6  # tras lanzar
# Tiempo para clavar el anzuelo; a esto se le suma el retardo del Wi-Fi.
BITE_WINDOW: float = 0.5
# Pulsar [A] sin picada espanta a los peces: así no vale aporrear el botón.
SPOOK_TIME: float = 1.5
SHY_TIME: float = 3.0  # un pez que se ha soltado tarda en volver a picar

# Recogida. La tensión y el progreso van de 0 a 1.
START_PROGRESS: float = 0.2
START_TENSION: float = 0.3
TENSION_DECAY: float = 0.55  # por segundo
SLACK_TENSION: float = 0.4  # lo que baja [B]
SLACK_PROGRESS: float = 0.08  # lo que cuesta
CAUGHT_TIME: float = 1.2
LOST_TIME: float = 1.0  # sin poder lanzar tras perder un pez
RESPAWN_TIME: float = 2.0
NOTE_TIME: float = 1.2

SMALL = "small"
MEDIUM = "medium"
BIG = "big"
BOOT = "boot"


@functools.lru_cache(maxsize=512)
def _avatar_translation_safe(shape: str, radius: int) -> bool:
    """
    Si el avatar se dibuja igual en un lienzo que en la pantalla, estén donde estén. Casi todo el
    dibujo usa enteros, pero la estrella y la gota calculan los vértices con decimales y pygame los
    trunca: si un vértice cae a una milmillonésima de un entero (el radio es múltiplo de 25 y el
    radio por 1,12 sale 28,000000000000004), el truncado depende del error de redondeo de la suma
    con la posición del centro, y el sprite pinta distinto que a mano. Esos tamaños se dibujan a mano.
    """
    r = max(10, int(radius))
    if shape == "star":
        points = _star_points(0.0, 0.0, r * 1.12, r * 0.56, 5)
    elif shape == "drop":
        points = [(0.0, -r * 1.12)]
        for i in range(17):
            ang = -math.pi * 0.15 + (math.pi * 1.3 * i / 16)
            points.append((math.cos(ang) * r * 0.92, r * 0.15 + math.sin(ang) * r * 0.85))
    else:
        return True
    for point in points:
        for v in point:
            d = v - round(v)
            if d != 0.0 and abs(d) < 1e-9 and not (round(v) == 0 and d > 0):
                return False
    return True


def _avatar_half(radius: int) -> int:
    """Medio lado del cuadrado que contiene el avatar (la figura más ancha sobresale 1,12 radios)."""
    return int(max(10, radius) * 1.25) + 4


@dataclass(frozen=True)
class Species:
    points: int
    size: float  # media longitud
    depth: tuple[float, float]
    speed: tuple[float, float]
    gain: float  # progreso por cada [A]
    pull: float  # tensión por cada [A]
    slip: float  # sedal que se lleva el pez cada segundo
    color: tuple[int, int, int]


SPECIES: dict[str, Species] = {
    SMALL: Species(1, 15.0, (270, 420), (70, 130), 0.15, 0.28, 0.03, (255, 159, 28)),
    MEDIUM: Species(3, 25.0, (390, 540), (50, 95), 0.11, 0.30, 0.05, (46, 196, 182)),
    BIG: Species(6, 42.0, (530, 645), (35, 65), 0.085, 0.34, 0.06, (178, 90, 220)),
    BOOT: Species(0, 17.0, (300, 640), (12, 25), 0.2, 0.3, 0.0, (122, 84, 58)),
}

BITE_HAPTIC: list[int] = [250, 80, 250]
CATCH_HAPTIC: list[int] = [50, 50, 50, 50, 50, 50, 180]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

AIMING = "AIMING"
CHARGING = "CHARGING"
WAITING = "WAITING"
BITE = "BITE"
REELING = "REELING"
CAUGHT = "CAUGHT"

WATER_COLOR = (116, 190, 230)
WATER_DEEP_COLOR = (62, 132, 190)
WOOD_COLOR = (189, 140, 92)
TENSION_COLORS = (ACCENT_MINT, ACCENT_YELLOW, ACCENT_CORAL)
GREY = (141, 153, 174)

FISHING_INFO = MinigameInfo(
    id="fishing",
    title="¡Pesca!",
    subtitle="¡A ver quién pica!",
    instructions="Mantén [A] y suelta para lanzar: más carga, más hondo. Si el móvil vibra, ¡pulsa [A] ya! Recoge dando golpes de [A] sin romper el sedal; [B] afloja (o saca el anzuelo). Pez 1, 3 o 6 puntos; la bota, 0.",
    controls_hint="Cruceta: Caña | [A]: Lanzar y recoger | [B]: Aflojar",
    duration=6.0,
)


@dataclass
class Fish:
    kind: str
    x: float
    base_y: float
    vx: float
    amplitude: float
    phase: float
    y: float = 0.0
    owner: str | None = None  # id del jugador que lo tiene en el anzuelo
    hidden_until: float = 0.0  # recién pescado: aún no ha vuelto al estanque
    shy_until: float = 0.0

    @property
    def species(self) -> Species:
        return SPECIES[self.kind]


@dataclass
class Angler:
    player: Player
    left: float  # tramo del muelle
    right: float
    x: float  # punta de la caña
    move: int = 0  # -1 izquierda, 1 derecha
    phase: str = AIMING
    charge: float = 0.0
    depth: float = MIN_DEPTH
    hook_y: float = DOCK_Y
    cast_at: float = 0.0
    bite_at: float = 0.0
    fish: Fish | None = None
    progress: float = 0.0
    tension: float = 0.0
    spooked_until: float = 0.0
    ready_at: float = 0.0
    points: int = 0
    catch: str = ""  # especie de la última captura
    note: str = ""
    note_at: float = -NOTE_TIME
    connected: bool = True

    @property
    def min_x(self) -> float:
        return self.left + ROD_MARGIN_LEFT

    @property
    def max_x(self) -> float:
        return self.right - ROD_MARGIN_RIGHT


class FishingMinigame(BaseMinigame):
    """
    Cada jugador pesca desde su muelle en un estanque común: lanza, clava el
    anzuelo cuando pican y recoge sin romper el sedal. Gana quien más puntos pesca.
    """

    def __init__(
        self,
        info: MinigameInfo = FISHING_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
        rng: random.Random | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con la capa y los sprites en caché; False dibuja todo a mano en cada fotograma y es
        # la referencia con la que las pruebas comparan píxeles (tests/test_fishing_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._scene_boxes: list[pygame.Rect] = []
        self._texts: dict[tuple, pygame.Surface] = {}
        self._cards: dict[tuple, tuple[pygame.Surface, tuple[int, int]]] = {}
        self._docks: dict[tuple, pygame.Surface] = {}
        self._avatars: dict[tuple, pygame.Surface] = {}
        self._rng = rng if rng is not None else random.Random()
        super().__init__(
            info=info,
            players=players or [],
            screen_size=screen_size,
            sound_engine=sound_engine,
        )

    # ------------------------------------------------------------------ estado

    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        with self._lock:
            self.players = list(players)
            self.screen_size = screen_size
            # Reloj propio: solo avanza con update(), así la pausa no cuenta.
            self.elapsed = 0.0
            width = POND_WIDTH / max(1, len(self.players))
            self.anglers: dict[str, Angler] = {}
            for i, p in enumerate(self.players):
                left = POND_LEFT + i * width
                self.anglers[p.id] = Angler(
                    p, left, left + width,
                    x=left + (width + ROD_MARGIN_LEFT - ROD_MARGIN_RIGHT) / 2,
                )
            self.fish = self._stock(len(self.players))
            self._paused = False
            self._finished = False
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self._pings: list[str] = []
            self._cues: set[str] = set()  # sonidos de la tele pendientes

    def _stock(self, players: int) -> list[Fish]:
        """Los peces del estanque: más cuantos más jugadores."""
        counts = {
            SMALL: 5 + players // 2,
            MEDIUM: 3 + players // 2,
            BIG: 2 + players // 4,
            BOOT: 1 + players // 4,
        }
        return [
            self._new_fish(kind, self._rng.uniform(POND_LEFT, POND_LEFT + POND_WIDTH))
            for kind, count in counts.items()
            for _ in range(count)
        ]

    def _new_fish(self, kind: str, x: float) -> Fish:
        species = SPECIES[kind]
        fish = Fish(
            kind=kind,
            x=x,
            base_y=self._rng.uniform(*species.depth),
            vx=self._rng.uniform(*species.speed) * self._rng.choice((-1, 1)),
            amplitude=self._rng.uniform(8.0, 30.0),
            phase=self._rng.uniform(0.0, math.tau),
        )
        fish.y = fish.base_y + fish.amplitude * math.sin(fish.phase)
        return fish

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            angler = self.anglers.get(player.id)
            if angler is None or self.is_finished():
                return False
            angler.connected = True  # quien volvió tras caerse el Wi-Fi sigue jugando
            if action in ("direction", "direction_change"):
                target = (direction or "none").lower()
                if target not in ("left", "right", "up", "down", "none"):
                    return False
                # Arriba y abajo no mueven la caña, pero sueltan izquierda/derecha.
                angler.move = {"left": -1, "right": 1}.get(target, 0)
                return True
            if self._paused or button not in ("a", "b"):
                return False
            if action in ("press", "button_down"):
                return self._press(angler, button)
            if action in ("release", "button_up") and button == "a":
                return self._cast(angler)
            return False

    def _press(self, angler: Angler, button: str) -> bool:
        if angler.phase == AIMING:
            if button != "a" or self.elapsed < angler.ready_at:
                return False
            angler.phase = CHARGING
            angler.charge = 0.0
        elif angler.phase == WAITING:
            if button == "b":  # sacar el anzuelo para lanzar a otra profundidad
                self._reset_line(angler)
            else:
                angler.spooked_until = self.elapsed + SPOOK_TIME
        elif angler.phase == BITE:
            if button != "a" or self._reaction(angler) > BITE_WINDOW + 1e-9:
                return False
            angler.phase = REELING
            angler.progress = START_PROGRESS
            angler.tension = START_TENSION
        elif angler.phase == REELING:
            self._reel(angler, button)
        else:
            return False
        return True

    def _cast(self, angler: Angler) -> bool:
        """Al soltar [A] sale el anzuelo, tan hondo como se haya cargado."""
        if angler.phase != CHARGING:
            return False
        angler.phase = WAITING
        angler.depth = MIN_DEPTH + (MAX_DEPTH - MIN_DEPTH) * angler.charge
        angler.hook_y = WATER_TOP
        angler.cast_at = self.elapsed
        angler.spooked_until = 0.0
        # Se mide el retardo del móvil antes de que pueda llegar la picada.
        self._pings.append(angler.player.id)
        self._cues.add("jump")
        return True

    def _reel(self, angler: Angler, button: str) -> None:
        species = angler.fish.species
        if button == "b":
            angler.tension = max(0.0, angler.tension - SLACK_TENSION)
            angler.progress -= SLACK_PROGRESS
            if angler.progress <= 0.0:
                self._lose(angler, "¡Se escapó!")
            return
        angler.tension += species.pull
        if angler.tension >= 1.0 - 1e-9:
            self._lose(angler, "¡Se rompió!")
            self._sounds.append((angler.player.id, "hit"))
            self._cues.add("warning")
            return
        angler.progress += species.gain
        if angler.progress >= 1.0 - 1e-9:
            self._land(angler)

    def _land(self, angler: Angler) -> None:
        fish = angler.fish
        angler.phase = CAUGHT
        angler.catch = fish.kind
        angler.points += fish.species.points
        angler.ready_at = self.elapsed + CAUGHT_TIME
        angler.fish = None
        # Vuelve al estanque otro igual, entrando por un lado.
        fresh = self._new_fish(fish.kind, 0.0)
        fresh.x = -60.0 if fresh.vx > 0 else 1340.0
        fresh.hidden_until = self.elapsed + RESPAWN_TIME
        self.fish[self.fish.index(fish)] = fresh
        self._haptics.append((angler.player.id, list(CATCH_HAPTIC)))
        self._cues.add("score" if fish.species.points else "warning")

    def _release_fish(self, angler: Angler) -> None:
        fish = angler.fish
        if fish is None:
            return
        fish.owner = None
        fish.shy_until = self.elapsed + SHY_TIME
        angler.fish = None

    def _reset_line(self, angler: Angler) -> None:
        self._release_fish(angler)
        angler.phase = AIMING
        angler.charge = 0.0
        angler.hook_y = DOCK_Y

    def _lose(self, angler: Angler, note: str) -> None:
        self._reset_line(angler)
        angler.ready_at = self.elapsed + LOST_TIME
        self._note(angler, note)

    def _note(self, angler: Angler, text: str) -> None:
        angler.note = text
        angler.note_at = self.elapsed

    def _reaction(self, angler: Angler) -> float:
        """Tiempo desde la picada, descontado el retardo del Wi-Fi como en Reflejos."""
        return self.elapsed - angler.bite_at - ReflexesMinigame.compensation(angler.player)

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            angler = self.anglers.get(player_id)
            if angler is None or not angler.connected or self.is_finished():
                return
            angler.connected = False
            angler.move = 0
            self._reset_line(angler)
            remaining = sum(a.connected for a in self.anglers.values())
            if remaining <= (1 if len(self.anglers) >= 2 else 0):
                self._finished = True

    def on_pause(self) -> None:
        with self._lock:
            self._paused = True
            for angler in self.anglers.values():
                # En pausa no llega el «soltar»: la carga se anula.
                if angler.phase == CHARGING:
                    self._reset_line(angler)
                # La picada ya se ha visto: se anula, o se clavaría sabiéndola.
                elif angler.phase == BITE:
                    angler.fish.owner = None
                    angler.fish = None
                    angler.phase = WAITING

    def on_resume(self) -> None:
        with self._lock:
            self._paused = False

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    def drain_pings(self) -> list[str]:
        with self._lock:
            pending, self._pings = self._pings, []
            return pending

    # ------------------------------------------------------------------ simulación

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished() or not self.anglers:
                return
            self.elapsed += dt
            self._swim(dt)
            for angler in self.anglers.values():
                if angler.connected:
                    self._step(angler, dt)
            # Uno de cada clase por fotograma: con ocho cañas se amontonarían.
            for name in self._cues:
                self.sound_engine.play(name)
            self._cues.clear()

    def _swim(self, dt: float) -> None:
        for fish in self.fish:
            if fish.owner is not None or self.elapsed < fish.hidden_until:
                continue
            fish.x += fish.vx * dt
            # Al salir por un lado vuelve a entrar por el otro.
            fish.x = (fish.x + 60.0) % 1400.0 - 60.0
            fish.phase += 1.6 * dt
            fish.y = fish.base_y + fish.amplitude * math.sin(fish.phase)

    def _step(self, angler: Angler, dt: float) -> None:
        if angler.phase in (AIMING, CHARGING, WAITING):
            x = angler.x + angler.move * ROD_SPEED * dt
            angler.x = min(angler.max_x, max(angler.min_x, x))
        if angler.phase == CHARGING:
            angler.charge = min(1.0, angler.charge + dt / CHARGE_TIME)
        elif angler.phase == WAITING:
            angler.hook_y = min(angler.depth, angler.hook_y + SINK_SPEED * dt)
            self._try_bite(angler, dt)
        elif angler.phase == BITE:
            # El margen es el mismo que se concede al pulsar.
            if self._reaction(angler) > BITE_WINDOW + 1e-9:
                self._release_fish(angler)
                angler.phase = WAITING
                self._note(angler, "¡Se escapó!")
        elif angler.phase == REELING:
            angler.tension = max(0.0, angler.tension - TENSION_DECAY * dt)
            angler.progress -= angler.fish.species.slip * dt
            if angler.progress <= 0.0:
                self._lose(angler, "¡Se escapó!")
        elif angler.phase == CAUGHT and self.elapsed >= angler.ready_at - 1e-9:
            self._reset_line(angler)

    def _try_bite(self, angler: Angler, dt: float) -> None:
        if (angler.hook_y < angler.depth
                or self.elapsed - angler.cast_at < MIN_BITE_DELAY
                or self.elapsed < angler.spooked_until):
            return
        for fish in self.fish:
            if (fish.owner is not None
                    or self.elapsed < fish.hidden_until
                    or self.elapsed < fish.shy_until):
                continue
            distance = math.hypot(fish.x - angler.x, fish.y - angler.hook_y)
            if distance >= BITE_RADIUS:
                continue
            if self._rng.random() < BITE_RATE * (1.0 - distance / BITE_RADIUS) * dt:
                self._bite(angler, fish)
                return

    def _bite(self, angler: Angler, fish: Fish) -> None:
        fish.owner = angler.player.id
        angler.fish = fish
        angler.phase = BITE
        angler.bite_at = self.elapsed
        self._haptics.append((angler.player.id, list(BITE_HAPTIC)))
        # El iPhone no vibra desde el navegador: el sonido es su única señal.
        self._sounds.append((angler.player.id, "bump"))
        self._cues.add("ping")

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self._finished or self.elapsed >= DURATION - 1e-9

    def get_scores(self) -> list[PlayerScore]:
        """Por puntos de pesca; quien no pesca nada o se desconecta no suma."""
        with self._lock:
            def key(a: Angler) -> tuple[bool, int]:
                return a.connected, a.points if a.connected else 0

            ordered = sorted(self.anglers.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, angler in enumerate(ordered):
                if i > 0 and key(angler) < key(ordered[i - 1]):
                    rank = i + 1
                points = 0
                if angler.connected and angler.points and rank <= len(TIERED_BASE_SCORES):
                    points = TIERED_BASE_SCORES[rank - 1]
                scores.append(PlayerScore(player=angler.player, round_score=points,
                                          total_score=points, rank=rank))
            return scores

    # ------------------------------------------------------------------ dibujo

    def _font(self, size: int) -> pygame.font.Font:
        size = max(10, size)
        if size not in self._fonts:
            if not pygame.font.get_init():
                pygame.font.init()
            font = pygame.font.Font(None, int(size * 1.35))
            font.set_bold(True)
            self._fonts[size] = font
        return self._fonts[size]

    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        if screen is None:
            return
        with self._lock:
            w, h = screen.get_size()
            s = min(w / 1280.0, h / 720.0)
            ox, oy = (w - 1280 * s) / 2, (h - 720 * s) / 2

            def pt(x: float, y: float) -> tuple[int, int]:
                return int(ox + x * s), int(oy + y * s)

            if not (self.scene_cache_enabled and self._blit_scene(screen, w, h, s, pt)):
                _draw_neobrutalist_background(screen, w, h)
                self._render_timer(screen, s, pt)
                self._render_legend(screen, s, pt)
                self._render_water(screen, s, pt)
            self._render_pond(screen, s, pt)
            for angler in self.anglers.values():
                self._render_angler(screen, angler, s, pt, now)
            for angler in self.anglers.values():
                self._render_card(screen, angler, s, pt, now)

    def _time_left(self) -> int:
        return max(0, math.ceil(DURATION - self.elapsed - 1e-9))

    def _render_timer(self, screen, s, pt) -> None:
        left = self._time_left()
        self._pill(screen, f"{left} s", pt(640, 30), 22, s,
                   ACCENT_CORAL if left <= 10 else CARD_WHITE)

    def _render_legend(self, screen, s, pt, boxes: list[pygame.Rect] | None = None) -> None:
        """Leyenda: qué vale cada cosa. Con `boxes`, anota lo que ocupa cada elemento."""
        x = 44.0
        for kind, step in ((SMALL, 100), (MEDIUM, 120), (BIG, 150), (BOOT, 100)):
            species = SPECIES[kind]
            reach = species.size * 0.75
            self._draw_fish(screen, kind, pt(x, 30), reach * s, 1, s)
            self._pill(screen, f"+{species.points}" if species.points else "0",
                       pt(x + reach + 26, 30), 15, s, CARD_WHITE, boxes)
            if boxes is not None:
                half = int(reach * s * 1.4) + max(1, int(2 * s)) + 3
                boxes.append(pygame.Rect(0, 0, 2 * half, 2 * half).move(
                    pt(x, 30)[0] - half, pt(x, 30)[1] - half))
            x += step
        self._pill(screen, "[A] lanzar y recoger  [B] aflojar", pt(1080, 30), 15, s, CARD_WHITE, boxes)

    def _render_water(self, screen, s, pt) -> None:
        """El agua del estanque (clara y, más abajo, oscura): lo que hay bajo los peces."""
        pond = self._pond_rect(s, pt)
        radius = int(14 * s)
        pygame.draw.rect(screen, WATER_COLOR, pond, border_radius=radius)
        deep = pond.copy()
        deep.top = pt(0, 470)[1]
        deep.height = pond.bottom - deep.top
        pygame.draw.rect(screen, WATER_DEEP_COLOR, deep,
                         border_bottom_left_radius=radius, border_bottom_right_radius=radius)

    @staticmethod
    def _pond_rect(s, pt) -> pygame.Rect:
        return pygame.Rect(pt(POND_LEFT, WATER_TOP), (int(POND_WIDTH * s),
                                                      int((POND_BOTTOM - WATER_TOP) * s)))

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, s: float, pt) -> bool:
        """
        El fondo (727 círculos), la leyenda y el agua del estanque no cambian en toda la partida:
        se dibujan una vez en una capa y se copian de una vez. Solo la rehace un cambio de tamaño.
        El cronómetro, que cambia cada segundo, se dibuja encima; en el original iba debajo de la
        leyenda, así que si sus cajas se tocan (pantallas diminutas) se devuelve False y se dibuja
        todo a mano.
        """
        key = (w, h)
        if self._scene is None or self._scene_key != key:
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            boxes: list[pygame.Rect] = []
            _draw_neobrutalist_background(scene, w, h)
            self._render_legend(scene, s, pt, boxes)
            self._render_water(scene, s, pt)
            self._scene, self._scene_key, self._scene_boxes = scene, key, boxes
        timer = self._text(int(22 * s), f"{self._time_left()} s")
        if self._pill_extent(timer, pt(640, 30), s).collidelist(self._scene_boxes) >= 0:
            return False
        screen.blit(self._scene, (0, 0))
        self._render_timer(screen, s, pt)
        return True

    def _render_pond(self, screen, s, pt) -> None:
        """Los peces (recortados al estanque) y el borde; el agua ya está dibujada debajo."""
        pond = self._pond_rect(s, pt)
        radius = int(14 * s)
        previous = screen.get_clip()
        screen.set_clip(pond)
        for fish in self.fish:
            if fish.owner is None and self.elapsed >= fish.hidden_until:
                self._draw_fish(screen, fish.kind, pt(fish.x, fish.y), fish.species.size * s,
                                1 if fish.vx >= 0 else -1, s)
        screen.set_clip(previous)
        pygame.draw.rect(screen, INK_DARK, pond, max(2, int(3 * s)), border_radius=radius)

    def _render_angler(self, screen, angler: Angler, s, pt, now) -> None:
        """Muelle, pescador, caña, sedal y lo que haya en el anzuelo."""
        line = max(2, int(3 * s))
        width = angler.right - angler.left
        dock = pygame.Rect(pt(angler.left + 8, DOCK_Y),
                           (int((width - 16) * s), int((WATER_TOP - DOCK_Y) * s)))
        if not (self.scene_cache_enabled and self._blit_dock(screen, dock, angler.connected, s, line)):
            self._draw_dock(screen, dock, angler.connected, s, line)

        color = angler.player.color if angler.connected else "#8D99AE"
        fisher = pt(angler.x - 30, DOCK_Y - 18)
        tip = pt(angler.x, ROD_TIP_Y)
        pygame.draw.line(screen, INK_DARK, fisher, tip, max(3, int(5 * s)))
        if not (self.scene_cache_enabled
                and self._blit_avatar(screen, fisher, int(17 * s), color, angler.player.shape, now)):
            draw_cute_avatar(screen, fisher, int(17 * s), color_hex=color,
                             shape=angler.player.shape, is_pinging=False, t=now)
        if not angler.connected:
            return

        hook_y = angler.hook_y
        shake = 0.0
        if angler.phase == BITE:
            shake = math.sin(self.elapsed * 50) * 4
        elif angler.phase == REELING:
            hook_y = angler.depth + (WATER_TOP + 16 - angler.depth) * angler.progress
            shake = math.sin(self.elapsed * 30) * 6 * angler.tension
        elif angler.phase in (AIMING, CHARGING):
            hook_y = DOCK_Y - 10
        elif angler.phase == CAUGHT:
            hook_y = DOCK_Y - 28
        hook = pt(angler.x + shake, hook_y)
        taut = angler.phase == REELING and angler.tension > 0.7
        pygame.draw.line(screen, ACCENT_CORAL if taut else INK_DARK, tip, hook,
                         max(1, int(2 * s)))
        pygame.draw.circle(screen, CARD_WHITE, hook, max(3, int(6 * s)))
        pygame.draw.circle(screen, INK_DARK, hook, max(3, int(6 * s)), max(1, int(2 * s)))

        if angler.phase in (BITE, REELING):
            fish = angler.fish
            self._draw_fish(screen, fish.kind, hook, fish.species.size * s,
                            1 if fish.vx >= 0 else -1, s)
        elif angler.phase == CAUGHT:
            self._draw_fish(screen, angler.catch, hook, min(22.0, SPECIES[angler.catch].size) * s,
                            1, s)
        if angler.phase == BITE:
            pulse = 1.0 + 0.15 * math.sin(self.elapsed * 20)
            center = pt(angler.x, hook_y - 46)
            radius = int(22 * s * pulse)
            pygame.draw.circle(screen, ACCENT_YELLOW, center, radius)
            pygame.draw.circle(screen, INK_DARK, center, radius, line)
            mark = self._text(int(30 * s), "!")
            screen.blit(mark, mark.get_rect(center=center))

    @staticmethod
    def _draw_dock(surface: pygame.Surface, dock: pygame.Rect, connected: bool, s, line: int) -> None:
        pygame.draw.rect(surface, WOOD_COLOR if connected else GREY, dock, border_radius=int(4 * s))
        pygame.draw.rect(surface, INK_DARK, dock, line, border_radius=int(4 * s))

    def _blit_dock(self, screen: pygame.Surface, dock: pygame.Rect, connected: bool, s, line: int) -> bool:
        """
        El muelle como sprite: solo cambia con el tamaño, el grosor del borde y si el jugador sigue
        conectado (gris si no). Se pega solo si cabe entero en la pantalla (pygame recorta distinto
        lo que se sale) y si el borde es más fino que la mitad de la altura: con un muelle de 3 px y
        borde de 2 (escala 0,25 a 0,33) pygame pinta un rectángulo oscuro enorme que depende de dónde esté.
        """
        if dock.w <= 0 or dock.h <= 2 * line or not screen.get_rect().contains(dock):
            return False
        key = (dock.size, connected, int(4 * s), line)
        sprite = self._docks.get(key)
        if sprite is None:
            if len(self._docks) >= 32:
                self._docks.clear()
            sprite = pygame.Surface(dock.size, pygame.SRCALPHA)
            self._draw_dock(sprite, pygame.Rect((0, 0), dock.size), connected, s, line)
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            self._docks[key] = sprite
        screen.blit(sprite, dock.topleft)
        return True

    def _blit_avatar(self, screen: pygame.Surface, center: tuple[int, int], radius: int, color_hex: str,
                     shape: str, now: float) -> bool:
        """
        Un avatar como sprite: solo cambia con el color, la forma, el tamaño y el parpadeo. Se pega
        solo si cabe entero en la pantalla (pygame recorta distinto lo que se sale) y si se dibuja igual
        en cualquier posición. False si no se pudo.
        """
        if not _avatar_translation_safe(shape, radius):
            return False
        half = _avatar_half(radius)
        topleft = (center[0] - half, center[1] - half)
        if not screen.get_rect().contains(pygame.Rect(topleft, (2 * half, 2 * half))):
            return False
        blinking = (now % 3.6) > 3.45
        key = (color_hex, shape, radius, blinking)
        sprite = self._avatars.get(key)
        if sprite is None:
            if len(self._avatars) >= 64:
                self._avatars.clear()
            sprite = pygame.Surface((2 * half, 2 * half), pygame.SRCALPHA)
            draw_cute_avatar(sprite, (half, half), radius, color_hex=color_hex, shape=shape,
                             is_pinging=False, t=3.5 if blinking else 0.0)
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            self._avatars[key] = sprite
        screen.blit(sprite, topleft)
        return True

    def _render_card(self, screen, angler: Angler, s, pt, now) -> None:
        """Marcador del jugador sobre su muelle: nombre, puntos y qué le toca hacer."""
        width = min(220.0, angler.right - angler.left - 10)
        x = (angler.left + angler.right) / 2 - width / 2
        card = pygame.Rect(pt(x, 58), (int(width * s), int(88 * s)))
        biting = angler.connected and angler.phase == BITE
        fill = CARD_WHITE
        if not angler.connected:
            fill = DOT_CREAM
        elif biting:
            fill = ACCENT_YELLOW if int(self.elapsed * 8) % 2 == 0 else ACCENT_CORAL
        color_hex = angler.player.color if angler.connected else "#8D99AE"
        name = angler.player.name[:10]
        if not (self.scene_cache_enabled
                and self._blit_card(screen, card, fill, s, color_hex, angler.player.shape, name, now)):
            self._draw_card_base(screen, card, fill, s, color_hex, angler.player.shape, name, now)
        points = self._text(int(28 * s), f"{angler.points} pts")
        screen.blit(points, points.get_rect(center=(card.centerx, card.y + int(45 * s))))

        bar = pygame.Rect(card.x + int(10 * s), card.y + int(66 * s),
                          card.width - int(20 * s), int(14 * s))
        if not angler.connected:
            self._status(screen, "SIN SEÑAL", bar, s)
        elif angler.phase == CHARGING:
            self._bar(screen, bar, angler.charge, ACCENT_MINT, s)
        elif angler.phase == BITE:
            self._status(screen, "¡PULSA A!", bar, s)
        elif angler.phase == REELING:
            # Arriba, cuánto falta; abajo, la tensión del sedal.
            top = pygame.Rect(bar.x, bar.y - int(3 * s), bar.width, int(7 * s))
            self._bar(screen, top, angler.progress, WATER_DEEP_COLOR, s)
            level = 0 if angler.tension < 0.5 else 1 if angler.tension < 0.72 else 2
            low = pygame.Rect(bar.x, top.bottom + int(2 * s), bar.width, int(11 * s))
            self._bar(screen, low, angler.tension, TENSION_COLORS[level], s)
        elif angler.phase == CAUGHT:
            caught = SPECIES[angler.catch].points
            self._status(screen, f"¡+{caught}!" if caught else "¡Una bota!", bar, s)
        elif self.elapsed - angler.note_at < NOTE_TIME:
            self._status(screen, angler.note, bar, s)
        else:
            self._status(screen, "Mantén A" if angler.phase == AIMING else "Esperando...",
                         bar, s)

    def _draw_card_base(self, surface: pygame.Surface, card: pygame.Rect, fill, s, color_hex: str,
                        shape: str, name: str, now: float) -> pygame.Rect:
        """
        Lo del marcador que no cambia a cada fotograma: tarjeta con sombra, avatar y nombre. Devuelve
        lo que ocupan (la tarjeta con su sombra, el avatar y el nombre) para calcular el lienzo.
        """
        shadow = max(2, int(3 * s))
        _draw_shadow_card(surface, card, fill=fill, radius=int(12 * s),
                          shadow_offset=shadow, border_width=max(2, int(3 * s)))
        center = (card.x + int(18 * s), card.y + int(18 * s))
        radius = int(10 * s)
        draw_cute_avatar(surface, center, radius, color_hex=color_hex, shape=shape,
                         is_pinging=False, t=now)
        room = card.right - card.x - int(38 * s)
        label = self._text(int(13 * s), name)
        at = (card.x + int(32 * s), card.y + int(10 * s))
        surface.blit(label, at, pygame.Rect(0, 0, room, label.get_height()))
        half = _avatar_half(radius)
        used = card.union(card.move(shadow, shadow))
        used = used.union(pygame.Rect(center[0] - half, center[1] - half, 2 * half, 2 * half))
        return used.union(pygame.Rect(at, (max(0, room), label.get_height())))

    def _blit_card(self, screen: pygame.Surface, card: pygame.Rect, fill, s, color_hex: str, shape: str,
                   name: str, now: float) -> bool:
        """
        La tarjeta, el avatar y el nombre como un solo sprite. Solo cambia con el tamaño, el color
        de relleno, el avatar, el nombre y el parpadeo (lo único que depende del tiempo); el lienzo
        se calcula a mano porque get_bounding_rect cuesta ~10 ms por sprite en la Pi. Se pega solo si
        cabe entero en la pantalla (pygame recorta distinto lo que se sale) y si el avatar se dibuja
        igual en cualquier posición. False si no se pudo.
        """
        if not _avatar_translation_safe(shape, int(10 * s)):
            return False
        blinking = (now % 3.6) > 3.45
        key = (s, card.size, fill, color_hex, shape, name, blinking)
        cached = self._cards.get(key)
        if cached is None:
            if len(self._cards) >= 128:
                self._cards.clear()
            here = pygame.Rect((0, 0), card.size)
            # Se dibuja en el origen para saber cuánto ocupa y se vuelve a dibujar ya centrado.
            used = self._draw_card_base(pygame.Surface((1, 1)), here, fill, s, color_hex, shape, name, 0.0)
            canvas = used.inflate(8, 8)
            sprite = pygame.Surface(canvas.size, pygame.SRCALPHA)
            self._draw_card_base(sprite, here.move(-canvas.x, -canvas.y), fill, s, color_hex, shape, name,
                                 3.5 if blinking else 0.0)
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            cached = self._cards[key] = (sprite, canvas.topleft)
        sprite, offset = cached
        topleft = (card.x + offset[0], card.y + offset[1])
        if not screen.get_rect().contains(pygame.Rect(topleft, sprite.get_size())):
            return False
        screen.blit(sprite, topleft)
        return True

    def _status(self, screen, text: str, area: pygame.Rect, s) -> None:
        surf = self._text(int(14 * s), text)
        screen.blit(surf, surf.get_rect(center=area.center))

    def _bar(self, screen, rect: pygame.Rect, value: float, color, s) -> None:
        pygame.draw.rect(screen, DOT_CREAM, rect)
        fill = rect.copy()
        fill.width = int(rect.width * min(1.0, max(0.0, value)))
        pygame.draw.rect(screen, color, fill)
        pygame.draw.rect(screen, INK_DARK, rect, max(1, int(2 * s)))

    def _draw_fish(self, screen, kind: str, center: tuple[int, int], size: float,
                   facing: int, s: float) -> None:
        """Pez (o bota) de media longitud `size` píxeles mirando hacia `facing`."""
        cx, cy = center
        line = max(1, int(2 * s))
        color = SPECIES[kind].color
        if kind == BOOT:
            shape = [(-0.6, -1.0), (0.2, -1.0), (0.2, 0.0), (1.0, 0.2), (1.0, 0.8),
                     (-0.6, 0.8)]
            points = [(cx + x * size * facing, cy + y * size) for x, y in shape]
            pygame.draw.polygon(screen, color, points)
            pygame.draw.polygon(screen, INK_DARK, points, line)
            return
        tail = [(cx - facing * size * 0.6, cy),
                (cx - facing * size * 1.35, cy - size * 0.55),
                (cx - facing * size * 1.35, cy + size * 0.55)]
        pygame.draw.polygon(screen, color, tail)
        pygame.draw.polygon(screen, INK_DARK, tail, line)
        body = pygame.Rect(0, 0, max(4, int(size * 2)), max(3, int(size * 1.15)))
        body.center = (cx, cy)
        pygame.draw.ellipse(screen, color, body)
        pygame.draw.ellipse(screen, INK_DARK, body, line)
        eye = (int(cx + facing * size * 0.52), int(cy - size * 0.15))
        pygame.draw.circle(screen, CARD_WHITE, eye, max(2, int(size * 0.17)))
        pygame.draw.circle(screen, INK_DARK, eye, max(1, int(size * 0.09)))

    @staticmethod
    def _pill_extent(surf: pygame.Surface, center: tuple[int, int], s) -> pygame.Rect:
        """Todo lo que toca una píldora (con su sombra y su borde), con un píxel de sobra."""
        box = surf.get_rect(center=center).inflate(int(16 * s), int(10 * s))
        shadow = max(2, int(3 * s))
        return box.union(box.move(shadow, shadow)).inflate(4, 4)

    def _text(self, size: int, text: str) -> pygame.Surface:
        """El texto ya dibujado: solo cambia con los puntos, el cronómetro y los avisos, así que se guarda."""
        if not self.scene_cache_enabled:
            return self._font(size).render(text, True, INK_DARK)
        key = (max(10, size), text)
        surf = self._texts.get(key)
        if surf is None:
            if len(self._texts) >= 256:
                self._texts.clear()
            surf = self._texts[key] = self._font(size).render(text, True, INK_DARK)
        return surf

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill,
              boxes: list[pygame.Rect] | None = None) -> None:
        surf = self._text(int(size * s), text)
        box = surf.get_rect(center=center).inflate(int(16 * s), int(10 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))
        if boxes is not None:
            boxes.append(self._pill_extent(surf, center, s))
