"""
Bomberos: una casa arde y entre todos hay que apagarla con cubos de agua (en
cadena) y sacar a las mascotas. Minijuego cooperativo (EPIC-07).

El fuego es un autómata celular (`FireGrid`) independiente del dibujo y con su
propio generador, para que con la misma semilla se propague igual.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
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
    INK_DARK,
    _draw_shadow_card,
    draw_cute_avatar,
    hex_to_rgb,
)
from src.minigames.base import BaseMinigame
from src.minigames.collisions import push_apart
from src.minigames.coop import TeamResult, coop_scores
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720; la casa es una rejilla de celdas.
CELL: int = 42
COLS: int = 24
ROWS: int = 14
ARENA = pygame.Rect((1280 - COLS * CELL) // 2, 118, COLS * CELL, ROWS * CELL)

WALL, FLOOR, FURNITURE, DOOR, STREET, HYDRANT, AMBULANCE_BODY, AMBULANCE_REAR = "#.fd_HWV"
SOLID: frozenset[str] = frozenset((WALL, FURNITURE, HYDRANT, AMBULANCE_BODY))
FLAMMABLE: frozenset[str] = frozenset((FLOOR, FURNITURE, DOOR))

TIME_LIMIT: float = 120.0
CELEBRATION_TIME: float = 2.5

# Fuego
FIRE_STEP: float = 0.5
GROW_STEPS: int = 6  # sube un nivel cada 3 s
MAX_LEVEL: int = 3
# p0 por paso y nivel de la celda que prende, según el material de la que se prende.
SPREAD: dict[str, float] = {FLOOR: 0.022, DOOR: 0.022, FURNITURE: 0.06}
# Segundos que aguanta ardiendo cada material antes de quedar quemado.
FUEL: dict[str, float] = {FLOOR: 22.0, DOOR: 22.0, FURNITURE: 34.0}
WET_TIME: float = 6.0  # una celda recién apagada tarda en poder volver a arder
BURN_LEVEL: int = 2  # a partir de aquí no se puede pisar

# Jugadores
PLAYER_RADIUS: float = 14.0
PLAYER_SPEED: float = 210.0
PET_SPEED_FACTOR: float = 0.7
BUCKET_SPEED_FACTOR: float = 0.45
PLAYER_SPACING: float = 24.0  # se solapan un poco: así no se atascan en las puertas
FILL_TIME: float = 0.6
HYDRANT_REACH: float = PLAYER_RADIUS + 10.0
PASS_REACH: float = 1.2 * CELL
PASS_SIDE: float = 0.75 * CELL
PET_REACH: float = 1.2 * CELL
THROW_RANGE: int = 2
STUN_TIME: float = 1.0

# Puntuación
POINTS_LEVEL: float = 1.0
POINTS_PASS: float = 0.5
POINTS_FILL: float = 1.0
POINTS_RESCUE: float = 5.0
# Con menos casa intacta que esto no hay victoria, aunque el fuego se haya consumido solo.
MIN_INTACT: float = 0.5
GREAT_INTACT: float = 0.75

BURN_HAPTIC = [120, 60, 120]
FILL_HAPTIC = [30]
PASS_HAPTIC = [30]
RESCUE_HAPTIC = [40, 40, 80]

FIREFIGHTERS_INFO = MinigameInfo(
    id="firefighters",
    title="¡Bomberos!",
    subtitle="Cooperativo: cadena de cubos",
    instructions=(
        "¡La casa arde! Mantén [A] junto a la boca de riego para llenar un cubo y pulsa [A] para "
        "lanzarlo al fuego o pasarlo a quien tengas delante. Con [B] coged las mascotas y llevadlas "
        "a la ambulancia."
    ),
    controls_hint="Cruceta: Moverse y mirar | [A] Agua | [B] Mascota",
    duration=8.0,
    cooperative=True,
)

DIRECTION_VECTORS: dict[str, tuple[int, int]] = {
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
    "none": (0, 0),
}


# ------------------------------------------------------------------------ plantas

@dataclass(frozen=True)
class HouseMap:
    name: str
    rows: tuple[str, ...]
    pet_spots: tuple[tuple[int, int], ...]  # celdas (columna, fila) en habitaciones distintas

    def tile(self, col: int, row: int) -> str:
        if 0 <= col < len(self.rows[0]) and 0 <= row < len(self.rows):
            return self.rows[row][col]
        return WALL

    def solid(self, col: int, row: int) -> bool:
        return self.tile(col, row) in SOLID

    def cells(self, kind: str) -> list[tuple[int, int]]:
        return [(c, r) for r, line in enumerate(self.rows) for c, ch in enumerate(line) if ch == kind]


MAPS: tuple[HouseMap, ...] = (
    HouseMap(
        name="El chalé de las seis habitaciones",
        rows=(
            "_____###################",
            "_____#ff...#.....#...ff#",
            "_H___#.....#..ff.#.....#",
            "_____d.....d.....d.....#",
            "_____#.....#.....#.....#",
            "_____#f....#.....#....f#",
            "WWVV_###d#####d#####d###",
            "WWVV_#.....#.....#.....#",
            "_____#..ff.#f....#.ff..#",
            "_____#.....#f....#.....#",
            "_____d.....d.....d.....#",
            "_H___#.....#.....#.....#",
            "_____#f....#..ff.#....f#",
            "_____###################",
        ),
        pet_spots=((13, 1), (22, 4), (9, 12), (16, 11), (20, 12)),
    ),
    HouseMap(
        name="El piso del pasillo",
        rows=(
            "_____###################",
            "_____#.....#.....#...ff#",
            "_____#ff...#.....#.....#",
            "_____#.....#..ff.#.....#",
            "_H___#.....#.....#f....#",
            "_____###d#####d#####d###",
            "_____d.................#",
            "_____d.................#",
            "_____####d########d#####",
            "WWVV_#........#........#",
            "WWVV_#.ff.....#.....ff.#",
            "_____#........d........#",
            "_____#ff......#......ff#",
            "_____###################",
        ),
        pet_spots=((14, 1), (21, 3), (11, 12), (20, 9), (8, 2)),
    ),
    HouseMap(
        name="La casa del salón grande",
        rows=(
            "_____###################",
            "_____#ff.....#....#..ff#",
            "_H___#.......#....#....#",
            "_____d.......d....d....#",
            "_____#....ff.#ff..#....#",
            "_____#.......###d####d##",
            "WWVV_#.......d........f#",
            "WWVV_####d####.ff.....f#",
            "_____#.......#.......ff#",
            "_____#..ff...###d####d##",
            "_____d.......d....#....#",
            "_H___#.......#....d....#",
            "_____#f....ff#ff..#..ff#",
            "_____###################",
        ),
        pet_spots=((21, 2), (16, 1), (21, 7), (20, 12), (8, 12)),
    ),
)


# -------------------------------------------------------------------------- fuego

class FireGrid:
    """
    Autómata del fuego sobre la rejilla de una planta. Cada celda inflamable
    tiene un nivel (0-3) y un combustible que se gasta mientras arde; sin él
    queda quemada. Avanza en pasos fijos de `FIRE_STEP`.
    """

    def __init__(self, house: HouseMap, players: int = 2,
                 rng: random.Random | None = None) -> None:
        self.house = house
        self.rng = rng or random.Random()
        # p = p0 · (0,6 + 0,1 · N)
        self.scale = 0.6 + 0.1 * players
        self.flammable: list[tuple[int, int]] = [
            (c, r) for r, line in enumerate(house.rows)
            for c, ch in enumerate(line) if ch in FLAMMABLE
        ]
        self.level: dict[tuple[int, int], int] = {cell: 0 for cell in self.flammable}
        self.fuel: dict[tuple[int, int], float] = {
            (c, r): FUEL[house.tile(c, r)] for c, r in self.flammable
        }
        self.burnt: set[tuple[int, int]] = set()
        self.wet: dict[tuple[int, int], float] = {}
        self._age: dict[tuple[int, int], int] = {}
        self._pending = 0.0

    def level_at(self, col: int, row: int) -> int:
        return self.level.get((col, row), 0)

    def ignite(self, col: int, row: int, level: int = 1) -> bool:
        cell = (col, row)
        if cell not in self.level or cell in self.burnt:
            return False
        self.level[cell] = max(self.level[cell], min(MAX_LEVEL, level))
        self._age[cell] = 0
        self.wet.pop(cell, None)
        return True

    def douse(self, col: int, row: int, amount: int) -> int:
        """Baja el nivel de una celda que arde y devuelve cuántos niveles ha quitado."""
        cell = (col, row)
        level = self.level.get(cell, 0)
        if level == 0:
            return 0
        removed = min(level, amount)
        self.level[cell] = level - removed
        self._age[cell] = 0
        if self.level[cell] == 0:
            self.wet[cell] = WET_TIME
        return removed

    def spread_probability(self, col: int, row: int) -> float:
        """Probabilidad por paso y nivel de que se prenda esta celda."""
        return SPREAD.get(self.house.tile(col, row), 0.0) * self.scale

    def step(self) -> None:
        """Un paso de `FIRE_STEP` segundos."""
        for cell in list(self.wet):
            self.wet[cell] -= FIRE_STEP
            if self.wet[cell] <= 0.0:
                del self.wet[cell]
        # Se recorre una foto ordenada: lo que prende ahora no propaga hasta el siguiente paso.
        burning = [(cell, self.level[cell]) for cell in self.flammable if self.level[cell] > 0]
        caught: list[tuple[int, int]] = []
        for (col, row), level in burning:
            for near in ((col + 1, row), (col - 1, row), (col, row + 1), (col, row - 1)):
                if self.level.get(near) != 0 or near in self.burnt or near in self.wet:
                    continue
                if self.rng.random() < self.spread_probability(*near) * level:
                    caught.append(near)
        for cell, level in burning:
            self.fuel[cell] -= FIRE_STEP
            if self.fuel[cell] <= 0.0:
                self.level[cell] = 0
                self.burnt.add(cell)
                continue
            self._age[cell] = self._age.get(cell, 0) + 1
            if self._age[cell] >= GROW_STEPS and level < MAX_LEVEL:
                self.level[cell] = level + 1
                self._age[cell] = 0
        for cell in caught:
            self.ignite(*cell)

    def advance(self, dt: float) -> None:
        self._pending += dt
        while self._pending >= FIRE_STEP - 1e-9:
            self._pending -= FIRE_STEP
            self.step()

    def burning_cells(self) -> list[tuple[int, int]]:
        return [cell for cell in self.flammable if self.level[cell] > 0]

    def burning_fraction(self) -> float:
        return len(self.burning_cells()) / max(1, len(self.flammable))

    def intact_fraction(self) -> float:
        """Parte de la casa que ni se ha quemado ni está ardiendo."""
        lost = len(self.burnt) + len(self.burning_cells())
        return 1.0 - lost / max(1, len(self.flammable))


FOCUS_FROM_HYDRANT: float = 8.0  # distancias mínimas en celdas
FOCUS_FROM_PET: float = 3.5
FOCUS_APART: float = 4.0


def pick_foci(house: HouseMap, pets: list[tuple[int, int]], count: int,
              rng: random.Random) -> list[tuple[int, int]]:
    """Celdas donde empieza el fuego: lejos del agua, de las mascotas y entre sí."""
    hydrants = house.cells(HYDRANT)
    candidates = [
        cell for cell in house.cells(FLOOR) + house.cells(FURNITURE)
        if all(math.dist(cell, h) >= FOCUS_FROM_HYDRANT for h in hydrants)
        and all(math.dist(cell, p) >= FOCUS_FROM_PET for p in pets)
    ]
    rng.shuffle(candidates)
    chosen: list[tuple[int, int]] = []
    for cell in candidates:
        if all(math.dist(cell, other) >= FOCUS_APART for other in chosen):
            chosen.append(cell)
            if len(chosen) == count:
                break
    return chosen


# ---------------------------------------------------------------------- entidades

def cell_of(x: float, y: float) -> tuple[int, int]:
    return int((x - ARENA.left) // CELL), int((y - ARENA.top) // CELL)


def cell_center(col: int, row: int) -> tuple[float, float]:
    return ARENA.left + (col + 0.5) * CELL, ARENA.top + (row + 0.5) * CELL


@dataclass
class Fireman:
    player: Player
    x: float
    y: float
    direction: str = "none"
    facing: tuple[int, int] = (1, 0)
    bucket: bool = False
    bucket_holders: frozenset[str] = frozenset()  # quiénes han tenido este cubo
    pet: int | None = None  # índice de la mascota que lleva
    a_held: bool = False
    fill: float = 0.0
    hydrant: tuple[int, int] | None = None  # la boca que está usando
    stun: float = 0.0
    safe: tuple[int, int] | None = None  # última celda pisada sin peligro
    connected: bool = True

    @property
    def empty_handed(self) -> bool:
        return not self.bucket and self.pet is None


@dataclass
class Pet:
    kind: str  # "cat" o "dog"
    x: float
    y: float
    state: str = "home"  # home, carried, rescued o fled


@dataclass
class Particle:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    size: float
    color: tuple[int, int, int]
    age: float = 0.0


@dataclass
class _GroundLayer:
    """La casa dibujada con el suelo quemado, ardiendo o mojado, y lo que muestra cada celda."""

    background: pygame.Surface  # la casa sola, de la que sale esta copia
    fire: FireGrid
    surface: pygame.Surface
    codes: dict[tuple[int, int], int] = field(default_factory=dict)


class FirefightersMinigame(BaseMinigame):
    """
    Cooperativo. Con [A] se llenan cubos, se lanzan al fuego o se pasan al
    compañero de delante; con [B] se cogen y sueltan mascotas. Ganan todos si en
    120 s no queda fuego ni mascotas por salvar.
    """

    def __init__(
        self,
        info: MinigameInfo = FIREFIGHTERS_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
        rng: random.Random | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        self._rng = rng or random.Random()
        self._background: tuple[tuple, pygame.Surface] | None = None
        self._ground: _GroundLayer | None = None
        self._texts: dict[tuple, pygame.Surface] = {}
        self._sprites: dict[tuple, tuple[pygame.Surface, tuple[int, int]]] = {}
        # Dibujos ya hechos (ver render). Se pueden apagar para compararlos píxel a píxel con
        # el dibujado completo (tests/test_firefighters_scene_cache.py).
        self.scene_cache_enabled: bool = True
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
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self.load_map(self._rng.choice(MAPS))

    def load_map(self, house: HouseMap) -> None:
        """Empieza la partida en una casa concreta."""
        with self._lock:
            self.house = house
            self.elapsed = 0.0
            self.won = False
            self.celebration = 0.0
            self._finished = False
            self._clock = 0.0
            self.particles: list[Particle] = []
            self._fx = random.Random(7)  # humo y salpicaduras: no tocan el fuego
            self._smoke_wait = 0.0
            self.contributions = {p.id: 0.0 for p in self.players}
            count = len(self.players)
            pets = 3 if count <= 3 else (4 if count <= 5 else 5)
            spots = self._rng.sample(house.pet_spots, pets)
            kinds = [("cat", "dog")[i % 2] for i in range(pets)]
            self.pets = [Pet(kind, *cell_center(*spot)) for kind, spot in zip(kinds, spots)]
            self.fire = FireGrid(house, count, random.Random(self._rng.getrandbits(32)))
            for cell in pick_foci(house, spots, 2 if count <= 3 else 3, self._rng):
                self.fire.ignite(*cell)
            self.firemen: dict[str, Fireman] = {}
            self._spawn()

    def _spawn(self) -> None:
        """En la calle, junto a las bocas de riego."""
        hydrants = self.house.cells(HYDRANT)
        free = sorted(
            self.house.cells(STREET),
            key=lambda c: (min(math.dist(c, h) for h in hydrants), -c[0], c[1]),
        )
        for player, cell in zip(self.players, free):
            self.firemen[player.id] = Fireman(player, *cell_center(*cell), safe=cell)

    def _connected(self) -> list[Fireman]:
        return [m for m in self.firemen.values() if m.connected]

    @property
    def rescued(self) -> int:
        return sum(p.state == "rescued" for p in self.pets)

    @property
    def pets_left(self) -> int:
        return sum(p.state in ("home", "carried") for p in self.pets)

    @property
    def progress(self) -> float:
        return 0.6 * self.rescued / max(1, len(self.pets)) + 0.4 * self.fire.intact_fraction()

    @property
    def stars(self) -> int:
        with self._lock:
            if not self.won:
                return 0
            if self.rescued < len(self.pets):
                return 1
            return 3 if self.fire.intact_fraction() > GREAT_INTACT else 2

    def pet_in_danger(self, pet: Pet) -> bool:
        """Si el fuego está ya encima o al lado: parpadea con un «!»."""
        col, row = cell_of(pet.x, pet.y)
        return pet.state == "home" and (
            self.fire.level_at(col, row) > 0
            or any(self.fire.level_at(*n) >= BURN_LEVEL
                   for n in ((col + 1, row), (col - 1, row), (col, row + 1), (col, row - 1)))
        )

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            m = self.firemen.get(player.id)
            if m is None or not m.connected or self.is_finished() or self.celebration > 0.0:
                return False

            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTION_VECTORS:
                    return False
                m.direction = target
                if target != "none" and m.stun <= 0.0:
                    m.facing = DIRECTION_VECTORS[target]
                return True

            pressed = action in ("press", "button_down", "button")
            released = action in ("release", "button_up")
            if button not in ("a", "b") or not (pressed or released):
                return False
            if button == "a":
                m.a_held = pressed
                if released:
                    self._stop_filling(m)
                elif m.stun <= 0.0 and m.bucket:
                    if not self._throw(m):
                        self._pass(m)
                return True
            if pressed and m.stun <= 0.0:
                self._pet_action(m)
            return True

    def target_cells(self, m: Fireman) -> list[tuple[int, int]]:
        """Las celdas de delante a las que llega el agua; las paredes la paran."""
        col, row = cell_of(m.x, m.y)
        dx, dy = m.facing
        cells = []
        for i in range(1, THROW_RANGE + 1):
            cell = (col + dx * i, row + dy * i)
            if self.house.tile(*cell) == WALL:
                break
            cells.append(cell)
        return cells

    def _throw(self, m: Fireman) -> bool:
        target = next((c for c in self.target_cells(m) if self.fire.level_at(*c) > 0), None)
        if target is None:
            return False
        col, row = target
        dx, dy = m.facing
        removed = 0
        for c, r, amount in ((col, row, 2), (col + dy, row + dx, 1), (col - dy, row - dx, 1)):
            gone = self.fire.douse(c, r, amount)
            removed += gone
            x, y = cell_center(c, r)
            if self.house.tile(c, r) != WALL:
                self._spray(x, y, (90, 180, 245), 9 if amount == 2 else 5, 90.0, 0.45, 4.0)
            if gone:
                self._spray(x, y, (240, 246, 250), 3 * gone, 35.0, 0.9, 7.0, rise=45.0)
        self._drop_bucket(m)
        self.contributions[m.player.id] += POINTS_LEVEL * removed
        self._sounds.append((m.player.id, "hit"))
        self.sound_engine.play("jump")
        return True

    def pass_target(self, m: Fireman) -> Fireman | None:
        """El compañero con las manos vacías que está justo delante, si lo hay."""
        dx, dy = m.facing
        best: tuple[float, Fireman] | None = None
        for o in self._connected():
            if o is m or not o.empty_handed or o.stun > 0.0:
                continue
            ox, oy = o.x - m.x, o.y - m.y
            distance = math.hypot(ox, oy)
            forward, side = ox * dx + oy * dy, abs(ox * dy - oy * dx)
            if distance > PASS_REACH or forward <= 0.0 or side > PASS_SIDE:
                continue
            if self.house.tile(*cell_of(m.x + ox / 2, m.y + oy / 2)) == WALL:
                continue
            if best is None or distance < best[0]:
                best = (distance, o)
        return best[1] if best else None

    def _pass(self, m: Fireman) -> bool:
        other = self.pass_target(m)
        if other is None:
            return False
        # Cada cubo puntúa una vez por persona: pasárselo de ida y vuelta no suma.
        if other.player.id not in m.bucket_holders:
            self.contributions[m.player.id] += POINTS_PASS
        other.bucket = True
        other.bucket_holders = m.bucket_holders | {other.player.id}
        self._stop_filling(other)
        self._drop_bucket(m)
        self._haptics.append((other.player.id, list(PASS_HAPTIC)))
        self.sound_engine.play("click")
        return True

    @staticmethod
    def _drop_bucket(m: Fireman) -> None:
        m.bucket = False
        m.bucket_holders = frozenset()

    @staticmethod
    def _stop_filling(m: Fireman) -> None:
        m.fill = 0.0
        m.hydrant = None

    def _pet_action(self, m: Fireman) -> None:
        if m.pet is not None:
            self._drop_pet(m, m.x, m.y)
            self.sound_engine.play("click")
            return
        if m.bucket:
            return
        near = [
            (math.dist((m.x, m.y), (p.x, p.y)), i)
            for i, p in enumerate(self.pets) if p.state == "home"
        ]
        if not near or min(near)[0] > PET_REACH:
            return
        m.pet = min(near)[1]
        self.pets[m.pet].state = "carried"
        self._stop_filling(m)
        self._haptics.append((m.player.id, list(PASS_HAPTIC)))
        self.sound_engine.play("coin")

    def _drop_pet(self, m: Fireman, x: float, y: float) -> None:
        pet = self.pets[m.pet]
        pet.state, pet.x, pet.y = "home", x, y
        m.pet = None

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            m = self.firemen.get(player_id)
            if m is None:
                return
            if m.pet is not None:
                self._drop_pet(m, m.x, m.y)
            self._drop_bucket(m)
            self._stop_filling(m)
            m.connected = False
            m.a_held = False
            m.direction = "none"

    def on_resume(self) -> None:
        with self._lock:
            # En pausa no llega el «soltar»: se comprueba qué [A] siguen pulsados.
            for m in self._connected():
                if m.a_held and not m.player.input_state["buttons"].get("a", False):
                    m.a_held = False
                    self._stop_filling(m)

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    # ------------------------------------------------------------------ simulación

    def update(self, dt: float) -> None:
        with self._lock:
            if self._finished:
                return
            self._clock += dt
            self._update_particles(dt)
            if self.celebration > 0.0:
                self.celebration = max(0.0, self.celebration - dt)
                if self.celebration == 0.0:
                    self._finished = True
                return
            if self.elapsed >= TIME_LIMIT:
                return
            self.elapsed = min(TIME_LIMIT, self.elapsed + dt)

            active = self._connected()
            steps = max(1, math.ceil(dt / (1 / 60)))
            for _ in range(steps):
                self._move(active, dt / steps)
            self.fire.advance(dt)
            for m in active:
                m.stun = max(0.0, m.stun - dt)
                self._check_burn(m)
                self._fill(m, dt)
                self._check_rescue(m)
            self._check_pets()
            self._check_victory()

    def _move(self, active: list[Fireman], h: float) -> None:
        for m in active:
            dx, dy = DIRECTION_VECTORS[m.direction]
            if m.stun > 0.0 or not (dx or dy):
                continue
            speed = PLAYER_SPEED
            if m.bucket:
                speed *= BUCKET_SPEED_FACTOR
            elif m.pet is not None:
                speed *= PET_SPEED_FACTOR
            self._assist_corner(m, dx, dy, speed * h)
            m.x += dx * speed * h
            m.y += dy * speed * h
            self._keep_off_solids(m)
        for i, a in enumerate(active):
            for b in active[i + 1:]:
                push_apart(a, b, PLAYER_SPACING, 1.0)
        for m in active:
            self._keep_off_solids(m)

    def _assist_corner(self, m: Fireman, dx: int, dy: int, step: float) -> None:
        """Quien encara una puerta un poco descentrado se desliza hasta caber."""
        col, row = cell_of(m.x, m.y)
        if self.house.solid(col + dx, row + dy):
            return
        cx, cy = cell_center(col, row)
        offset = m.y - cy if dx else m.x - cx
        if abs(offset) <= CELL / 2 - PLAYER_RADIUS:
            return
        side = 1 if offset > 0 else -1
        diagonal = (col + dx, row + side) if dx else (col + side, row + dy)
        if not self.house.solid(*diagonal):
            return
        shift = -side * min(step, abs(offset) - (CELL / 2 - PLAYER_RADIUS))
        if dx:
            m.y += shift
        else:
            m.x += shift

    def _keep_off_solids(self, m: Fireman) -> None:
        for _ in range(2):
            col, row = cell_of(m.x, m.y)
            for r in (row - 1, row, row + 1):
                for c in (col - 1, col, col + 1):
                    if not self.house.solid(c, r):
                        continue
                    left, top = ARENA.left + c * CELL, ARENA.top + r * CELL
                    px = min(max(m.x, left), left + CELL)
                    py = min(max(m.y, top), top + CELL)
                    ox, oy = m.x - px, m.y - py
                    distance = math.hypot(ox, oy)
                    if 1e-6 < distance < PLAYER_RADIUS:
                        m.x = px + ox / distance * PLAYER_RADIUS
                        m.y = py + oy / distance * PLAYER_RADIUS
        m.x = min(max(m.x, ARENA.left + PLAYER_RADIUS), ARENA.right - PLAYER_RADIUS)
        m.y = min(max(m.y, ARENA.top + PLAYER_RADIUS), ARENA.bottom - PLAYER_RADIUS)

    def _cool(self, cell: tuple[int, int]) -> bool:
        return not self.house.solid(*cell) and self.fire.level_at(*cell) < BURN_LEVEL

    def _escape_cell(self, start: tuple[int, int]) -> tuple[int, int]:
        """La celda transitable y sin fuego fuerte más cercana andando."""
        seen, queue = {start}, deque([start])
        while queue:
            col, row = queue.popleft()
            if self._cool((col, row)):
                return col, row
            for n in ((col + 1, row), (col - 1, row), (col, row + 1), (col, row - 1)):
                if n not in seen and not self.house.solid(*n):
                    seen.add(n)
                    queue.append(n)
        return start

    def _check_burn(self, m: Fireman) -> None:
        cell = cell_of(m.x, m.y)
        if self.fire.level_at(*cell) < BURN_LEVEL:
            m.safe = cell
            return
        if m.pet is not None:
            self._drop_pet(m, *cell_center(*cell))
        self._drop_bucket(m)
        self._stop_filling(m)
        # De vuelta por donde venía; si también arde, a la celda libre más próxima.
        refuge = m.safe if m.safe is not None and self._cool(m.safe) else self._escape_cell(cell)
        m.x, m.y = cell_center(*refuge)
        m.safe = refuge
        m.stun = STUN_TIME
        self._haptics.append((m.player.id, list(BURN_HAPTIC)))
        self._sounds.append((m.player.id, "bump"))
        self.sound_engine.play("warning")

    def hydrant_near(self, m: Fireman) -> tuple[int, int] | None:
        for col, row in self.house.cells(HYDRANT):
            left, top = ARENA.left + col * CELL, ARENA.top + row * CELL
            dx = m.x - min(max(m.x, left), left + CELL)
            dy = m.y - min(max(m.y, top), top + CELL)
            if math.hypot(dx, dy) <= HYDRANT_REACH:
                return col, row
        return None

    def _fill(self, m: Fireman, dt: float) -> None:
        hydrant = self.hydrant_near(m) if m.a_held and m.empty_handed and m.stun <= 0.0 else None
        busy = {o.hydrant for o in self._connected() if o is not m and o.hydrant is not None}
        if hydrant is None or hydrant in busy:
            self._stop_filling(m)
            return
        if m.hydrant != hydrant:
            m.hydrant, m.fill = hydrant, 0.0
        m.fill += dt
        if m.fill >= FILL_TIME - 1e-9:
            self._stop_filling(m)
            m.bucket = True
            m.bucket_holders = frozenset((m.player.id,))
            self.contributions[m.player.id] += POINTS_FILL
            self._haptics.append((m.player.id, list(FILL_HAPTIC)))
            self.sound_engine.play("click")

    def _check_rescue(self, m: Fireman) -> None:
        if m.pet is None or self.house.tile(*cell_of(m.x, m.y)) != AMBULANCE_REAR:
            return
        self.pets[m.pet].state = "rescued"
        m.pet = None
        self.contributions[m.player.id] += POINTS_RESCUE
        self._haptics.append((m.player.id, list(RESCUE_HAPTIC)))
        self._sounds.append((m.player.id, "hit"))
        self._spray(m.x, m.y, ACCENT_YELLOW, 16, 80.0, 0.8, 5.0)
        self.sound_engine.play("score")

    def _check_pets(self) -> None:
        for pet in self.pets:
            if pet.state == "home" and self.fire.level_at(*cell_of(pet.x, pet.y)) >= MAX_LEVEL:
                pet.state = "fled"
                self._spray(pet.x, pet.y, (205, 205, 212), 14, 45.0, 0.9, 8.0, rise=30.0)
                self.sound_engine.play("leave")

    def _check_victory(self) -> None:
        if self.pets_left or self.fire.burning_cells():
            return
        self.won = self.fire.intact_fraction() >= MIN_INTACT
        self.celebration = CELEBRATION_TIME
        for m in self._connected():
            m.direction = "none"
        self.sound_engine.play("win" if self.won else "warning")

    def _spray(self, x: float, y: float, color: tuple[int, int, int], amount: int,
               speed: float, life: float, size: float, rise: float = 0.0) -> None:
        fx = self._fx
        for _ in range(amount):
            angle, v = fx.uniform(0, math.tau), fx.uniform(0.3, 1.0) * speed
            self.particles.append(Particle(
                x + fx.uniform(-8, 8), y + fx.uniform(-8, 8),
                math.cos(angle) * v, math.sin(angle) * v - rise,
                life * fx.uniform(0.6, 1.0), size * fx.uniform(0.6, 1.0), color,
            ))

    def _update_particles(self, dt: float) -> None:
        self._smoke_wait -= dt
        if self._smoke_wait <= 0.0:
            self._smoke_wait = 0.12
            burning = self.fire.burning_cells()
            for cell in self._fx.sample(burning, min(len(burning), 1 + len(burning) // 8)):
                x, y = cell_center(*cell)
                shade = self._fx.randint(90, 140)
                self.particles.append(Particle(
                    x + self._fx.uniform(-12, 12), y - 10,
                    self._fx.uniform(-8, 14), self._fx.uniform(-38, -18),
                    self._fx.uniform(0.9, 1.6), self._fx.uniform(5, 9), (shade, shade, shade + 6),
                ))
        for p in self.particles:
            p.age += dt
            p.x += p.vx * dt
            p.y += p.vy * dt
        self.particles = [p for p in self.particles if p.age < p.life][-400:]

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            if self._finished or (self.players and not self._connected()):
                return True
            return self.elapsed >= TIME_LIMIT and self.celebration == 0.0

    def get_team_result(self) -> TeamResult:
        with self._lock:
            if self.won:
                headline = "¡Fuego apagado!"
            elif not self.fire.burning_cells() and self.fire.intact_fraction() >= MIN_INTACT:
                headline = "¡Se acabó el tiempo!"
            else:
                headline = "¡La casa se ha quemado!"
            details = [
                f"Mascotas rescatadas: {self.rescued}/{len(self.pets)}",
                f"Casa salvada: {round(self.fire.intact_fraction() * 100)} %",
            ]
            return TeamResult(self.won, self.stars, self.progress, headline, details)

    def get_scores(self) -> list[PlayerScore]:
        with self._lock:
            gone = {pid for pid, m in self.firemen.items() if not m.connected}
            return coop_scores(self.players, self.get_team_result(), self.contributions, gone)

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

            def cell_rect(col: int, row: int) -> pygame.Rect:
                left, top = pt(ARENA.left + col * CELL, ARENA.top + row * CELL)
                right, bottom = pt(ARENA.left + (col + 1) * CELL, ARENA.top + (row + 1) * CELL)
                return pygame.Rect(left, top, right - left, bottom - top)

            key = (w, h, self.house.name)
            if self._background is None or self._background[0] != key:
                self._background = (key, self._draw_house((w, h), s, pt, cell_rect))
            if self.scene_cache_enabled:
                screen.blit(self._ground_layer(s, cell_rect), (0, 0))
            else:
                screen.blit(self._background[1], (0, 0))
                self._render_ground(screen, s, cell_rect)
            self._render_targets(screen, s, pt, cell_rect)
            self._render_flames(screen, s, pt)
            self._render_pets(screen, s, pt)
            self._render_firemen(screen, s, pt, now)
            self._render_particles(screen, s, pt)
            self._render_hud(screen, s, pt)
            if self.celebration > 0.0:
                title = "¡Fuego apagado!" if self.won else "¡La casa se ha quemado!"
                subtitle = f"Mascotas rescatadas: {self.rescued} de {len(self.pets)}"
                self._render_banner(screen, s, pt, title, subtitle)

    def _draw_house(self, size, s, pt, cell_rect) -> pygame.Surface:
        """Lo que no cambia se dibuja una sola vez."""
        surface = pygame.Surface(size)
        _draw_neobrutalist_background(surface, *size)
        thin = max(1, int(s))
        line = max(2, int(3 * s))
        house = self.house
        for row in range(ROWS):
            for col in range(COLS):
                ch = house.tile(col, row)
                r = cell_rect(col, row)
                if ch == WALL:
                    pygame.draw.rect(surface, (110, 98, 122), r)
                elif ch in FLAMMABLE:
                    pygame.draw.rect(surface, (233, 196, 140) if row % 2 else (224, 184, 128), r)
                    pygame.draw.line(surface, (190, 148, 98), r.topleft, r.topright, thin)
                    if (col + 2 * row) % 3 == 0:
                        pygame.draw.line(surface, (190, 148, 98), r.topleft, r.bottomleft, thin)
                else:
                    pygame.draw.rect(surface, (176, 184, 194), r)
                    if (col + row) % 2:
                        pygame.draw.circle(surface, (160, 168, 180), r.center, max(1, int(3 * s)))
                if ch == DOOR:
                    # Los quicios, en los lados que dan a la pared.
                    jamb = max(3, int(6 * s))
                    for (dc, dr), frame in (
                        ((-1, 0), (r.x, r.y, jamb, r.h)), ((1, 0), (r.right - jamb, r.y, jamb, r.h)),
                        ((0, -1), (r.x, r.y, r.w, jamb)), ((0, 1), (r.x, r.bottom - jamb, r.w, jamb)),
                    ):
                        if house.tile(col + dc, row + dr) == WALL:
                            pygame.draw.rect(surface, (150, 92, 58), frame)
                elif ch == FURNITURE:
                    body = r.inflate(-int(5 * s), -int(5 * s))
                    color = ((150, 108, 190), (110, 160, 120), (176, 116, 78))[(col // 6 + row // 5) % 3]
                    pygame.draw.rect(surface, color, body, border_radius=int(7 * s))
                    pygame.draw.rect(surface, INK_DARK, body, width=max(1, int(2 * s)), border_radius=int(7 * s))
                    pygame.draw.rect(surface, tuple(min(255, v + 45) for v in color),
                                     body.inflate(-int(14 * s), -int(14 * s)), border_radius=int(4 * s))
                elif ch == HYDRANT:
                    cx, cy = r.center
                    red = (226, 62, 62)
                    pygame.draw.circle(surface, ACCENT_YELLOW, r.center, int(20 * s))
                    pygame.draw.circle(surface, INK_DARK, r.center, int(20 * s), max(1, int(2 * s)))
                    for dx, dy in ((-13, 3), (13, 3)):
                        pygame.draw.circle(surface, red, (cx + int(dx * s), cy + int(dy * s)), int(6 * s))
                        pygame.draw.circle(surface, INK_DARK, (cx + int(dx * s), cy + int(dy * s)),
                                           int(6 * s), max(1, int(2 * s)))
                    body = pygame.Rect(0, 0, int(20 * s), int(28 * s))
                    body.center = r.center
                    pygame.draw.rect(surface, red, body, border_radius=int(8 * s))
                    pygame.draw.rect(surface, INK_DARK, body, width=max(1, int(2 * s)), border_radius=int(8 * s))
                    pygame.draw.circle(surface, (100, 190, 250), (cx, cy + int(2 * s)), int(5 * s))

        # Contorno de la casa: solo donde una pared da a otra cosa.
        for row in range(ROWS):
            for col in range(COLS):
                if house.tile(col, row) != WALL:
                    continue
                r = cell_rect(col, row)
                for (dc, dr), a, b in (
                    ((0, -1), r.topleft, r.topright), ((0, 1), r.bottomleft, r.bottomright),
                    ((-1, 0), r.topleft, r.bottomleft), ((1, 0), r.topright, r.bottomright),
                ):
                    inside = 0 <= col + dc < COLS and 0 <= row + dr < ROWS
                    if inside and house.tile(col + dc, row + dr) != WALL:
                        pygame.draw.line(surface, INK_DARK, a, b, line)
        self._draw_ambulance(surface, s, cell_rect)
        left, top = pt(ARENA.left, ARENA.top)
        right, bottom = pt(ARENA.right, ARENA.bottom)
        pygame.draw.rect(surface, INK_DARK, (left, top, right - left, bottom - top), width=line)
        return surface

    def _draw_ambulance(self, surface, s, cell_rect) -> None:
        body_cells, rear_cells = self.house.cells(AMBULANCE_BODY), self.house.cells(AMBULANCE_REAR)
        if not body_cells or not rear_cells:
            return
        line = max(2, int(3 * s))
        rear = cell_rect(*rear_cells[0]).unionall([cell_rect(*c) for c in rear_cells])
        pygame.draw.rect(surface, ACCENT_MINT, rear)
        pygame.draw.rect(surface, CARD_WHITE, rear.inflate(-int(10 * s), -int(10 * s)), line)
        van = cell_rect(*body_cells[0]).unionall([cell_rect(*c) for c in body_cells])
        van = van.inflate(-int(4 * s), -int(4 * s))
        _draw_shadow_card(surface, van, fill=CARD_WHITE, radius=int(14 * s),
                          shadow_offset=int(4 * s), border_width=line)
        window = pygame.Rect(van.x + int(6 * s), van.y + int(10 * s), int(14 * s), van.h - int(20 * s))
        pygame.draw.rect(surface, (120, 190, 235), window, border_radius=int(5 * s))
        pygame.draw.rect(surface, INK_DARK, window, width=max(1, int(2 * s)), border_radius=int(5 * s))
        # Una huella: es la ambulancia veterinaria.
        cx, cy = van.centerx + int(10 * s), van.centery
        pygame.draw.circle(surface, ACCENT_CORAL, (cx, cy + int(8 * s)), int(11 * s))
        for dx, dy in ((-15, -5), (-6, -14), (6, -14), (15, -5)):
            pygame.draw.circle(surface, ACCENT_CORAL, (cx + int(dx * s), cy + int(dy * s)), int(5 * s))
        label = self._font(int(14 * s)).render("MASCOTAS AQUÍ", True, INK_DARK)
        tag = label.get_rect(center=(rear.union(van).centerx, rear.bottom + int(12 * s)))
        pygame.draw.rect(surface, CARD_WHITE, tag.inflate(int(10 * s), int(2 * s)), border_radius=int(6 * s))
        surface.blit(label, tag)

    def _render_ground(self, screen, s, cell_rect) -> None:
        """Celdas quemadas, chamuscadas y mojadas."""
        for cell in self.fire.flammable:
            self._draw_ground_cell(screen, cell, s, cell_rect(*cell))

    def _draw_ground_cell(self, screen, cell, s, r: pygame.Rect) -> None:
        fire = self.fire
        if cell in fire.burnt:
            pygame.draw.rect(screen, (62, 56, 62), r)
            pygame.draw.line(screen, (38, 34, 40), (r.x + r.w // 5, r.y + r.h // 4),
                             (r.centerx, r.centery + r.h // 4), max(2, int(3 * s)))
            pygame.draw.circle(screen, (96, 88, 94), (r.right - r.w // 4, r.y + r.h // 3),
                               max(2, int(4 * s)))
        elif fire.level[cell]:
            glow = ((255, 214, 120), (255, 176, 100), (246, 128, 96))[fire.level[cell] - 1]
            pygame.draw.rect(screen, glow, r)
        elif cell in fire.wet:
            pygame.draw.rect(screen, (150, 196, 224), r.inflate(-int(6 * s), -int(6 * s)),
                             border_radius=int(12 * s))

    def _ground_layer(self, s, cell_rect) -> pygame.Surface:
        """
        La casa con las celdas quemadas, ardiendo o mojadas ya pintadas. Esas celdas cambian
        solo en los pasos del fuego (cada 0,5 s) o al apagar, así que se guardan: cada
        fotograma se copia una superficie y, si alguna celda cambió, se rehace solo su entorno.
        Pintar las ~160 celdas cada fotograma cuesta ~5 ms en la Raspberry Pi 3B+.
        """
        fire, bg = self.fire, self._background[1]
        layer = self._ground
        if layer is None or layer.background is not bg or layer.fire is not fire:
            layer = self._ground = _GroundLayer(bg, fire, bg.copy())
        codes = layer.codes
        changed = []
        for cell in fire.flammable:
            # Lo mismo que decide _draw_ground_cell: quemada, nivel de fuego o mojada.
            if cell in fire.burnt:
                code = -1
            else:
                code = fire.level[cell] or (-2 if cell in fire.wet else 0)
            if code != codes.get(cell, 0):
                codes[cell] = code
                changed.append(cell)
        if changed:
            # Una celda dibuja algo más allá de sí misma (el grosor de una línea): se borra y se
            # repinta, en el orden original, todo lo que pueda tocar la zona.
            margin = max(2, int(3 * s)) + 2
            dirty = [cell_rect(*cell).inflate(2 * margin, 2 * margin).clip(bg.get_rect())
                     for cell in changed]
            for area in dirty:
                layer.surface.blit(bg, area, area)
            for cell in fire.flammable:
                if not codes.get(cell, 0):
                    continue
                r = cell_rect(*cell)
                if r.inflate(2 * margin, 2 * margin).collidelist(dirty) >= 0:
                    self._draw_ground_cell(layer.surface, cell, s, r)
        return layer.surface

    def _render_targets(self, screen, s, pt, cell_rect) -> None:
        """Dónde caería el agua o a quién iría el cubo."""
        for m in self._connected():
            if not m.bucket:
                continue
            color = hex_to_rgb(m.player.color)
            cells = self.target_cells(m)
            if any(self.fire.level_at(*c) for c in cells):
                for c in cells:
                    pygame.draw.rect(screen, (40, 130, 220), cell_rect(*c).inflate(-int(4 * s), -int(4 * s)),
                                     width=max(2, int(4 * s)), border_radius=int(8 * s))
                continue
            other = self.pass_target(m)
            if other is not None:
                pygame.draw.line(screen, INK_DARK, pt(m.x, m.y), pt(other.x, other.y), max(4, int(9 * s)))
                pygame.draw.line(screen, color, pt(m.x, m.y), pt(other.x, other.y), max(2, int(5 * s)))

    def _render_flames(self, screen, s, pt) -> None:
        for col, row in self.fire.burning_cells():
            level = self.fire.level[(col, row)]
            x, y = cell_center(col, row)
            outer, inner = (((255, 196, 40), (255, 240, 150)), ((250, 134, 32), (255, 210, 70)),
                            ((226, 56, 46), (255, 150, 40)))[level - 1]
            tongues = ((0.0, 1.0),) if level == 1 else ((-9.0, 0.75), (9.0, 0.75), (0.0, 1.0))
            for i, (dx, scale) in enumerate(tongues):
                flicker = math.sin(self._clock * 11 + col * 1.7 + row * 2.3 + i * 2.1)
                height = (14 + 8 * level) * scale * (1 + 0.14 * flicker)
                width = (6 + 3 * level) * scale
                base = y + 15
                for color, k in ((outer, 1.0), (inner, 0.55)):
                    points = [
                        pt(x + dx - width * k, base - height * k * 0.35),
                        pt(x + dx - width * k * 0.4, base - height * k * 0.6),
                        pt(x + dx + flicker * 3, base - height * k),
                        pt(x + dx + width * k * 0.5, base - height * k * 0.55),
                        pt(x + dx + width * k, base - height * k * 0.3),
                        pt(x + dx + width * k * 0.5, base),
                        pt(x + dx - width * k * 0.5, base),
                    ]
                    pygame.draw.polygon(screen, color, points)
                    if k == 1.0:
                        pygame.draw.polygon(screen, (150, 40, 30), points, max(1, int(2 * s)))

    def _draw_pet(self, screen, s, center, kind: str, size: float = 1.0) -> None:
        cx, cy = center
        u = s * size
        edge = max(1, int(2 * u))

        def p(dx: float, dy: float) -> tuple[int, int]:
            return int(cx + dx * u), int(cy + dy * u)

        color = (250, 160, 70) if kind == "cat" else (176, 122, 84)
        tail = ((8, 6), (17, 1), (15, -10)) if kind == "cat" else ((8, 6), (18, -2))
        pygame.draw.lines(screen, INK_DARK, False, [p(*t) for t in tail], max(3, int(6 * u)))
        pygame.draw.lines(screen, color, False, [p(*t) for t in tail], max(1, int(3 * u)))
        pygame.draw.circle(screen, color, p(0, 1), int(11 * u))
        pygame.draw.circle(screen, INK_DARK, p(0, 1), int(11 * u), edge)
        for side in (-1, 1):
            if kind == "cat":
                ear = [p(side * 11, -4), p(side * 10, -16), p(side * 2, -9)]
                pygame.draw.polygon(screen, color, ear)
                pygame.draw.polygon(screen, INK_DARK, ear, edge)
            else:
                ear = pygame.Rect(0, 0, int(8 * u), int(15 * u))
                ear.center = p(side * 11, -1)
                pygame.draw.ellipse(screen, (120, 80, 58), ear)
                pygame.draw.ellipse(screen, INK_DARK, ear, edge)
            pygame.draw.circle(screen, INK_DARK, p(side * 4, -1), max(1, int(2 * u)))
        pygame.draw.circle(screen, ACCENT_CORAL, p(0, 5), max(1, int(2.5 * u)))

    def _draw_waiting_pet(self, surface, s, center, kind: str) -> None:
        pygame.draw.circle(surface, CARD_WHITE, center, int(18 * s))
        pygame.draw.circle(surface, INK_DARK, center, int(18 * s), max(1, int(2 * s)))
        self._draw_pet(surface, s, center, kind)

    def _render_pets(self, screen, s, pt) -> None:
        for pet in self.pets:
            if pet.state != "home":
                continue
            center = pt(pet.x, pet.y)
            if self.scene_cache_enabled:
                # Mientras esperan en su sitio no se mueven: se dibujan una vez.
                area = pygame.Rect(0, 0, int(80 * s), int(80 * s))
                area.center = center
                sprite, pos = self._sprite(
                    ("pet", center, pet.kind, s), area,
                    lambda canvas, dx, dy: self._draw_waiting_pet(
                        canvas, s, (center[0] + dx, center[1] + dy), pet.kind),
                    margin=int(8 * max(1.0, s)))
                screen.blit(sprite, pos)
            else:
                self._draw_waiting_pet(screen, s, center, pet.kind)
            if self.pet_in_danger(pet) and int(self._clock * 5) % 2 == 0:
                bubble = pt(pet.x, pet.y - 30)
                pygame.draw.circle(screen, ACCENT_YELLOW, bubble, int(11 * s))
                pygame.draw.circle(screen, INK_DARK, bubble, int(11 * s), max(1, int(2 * s)))
                mark = self._text(int(18 * s), "!")
                screen.blit(mark, mark.get_rect(center=bubble))

    def _render_bucket(self, screen, s, center) -> None:
        cx, cy = center
        edge = max(1, int(2 * s))

        def p(dx: float, dy: float) -> tuple[int, int]:
            return int(cx + dx * s), int(cy + dy * s)

        pygame.draw.arc(screen, INK_DARK, pygame.Rect(p(-8, -13), (int(16 * s), int(14 * s))),
                        0.0, math.pi, edge)
        body = [p(-9, -6), p(9, -6), p(6, 9), p(-6, 9)]
        pygame.draw.polygon(screen, (190, 200, 214), body)
        pygame.draw.polygon(screen, INK_DARK, body, edge)
        water = pygame.Rect(p(-9, -9), (int(18 * s), int(6 * s)))
        pygame.draw.ellipse(screen, (70, 160, 240), water)
        pygame.draw.ellipse(screen, INK_DARK, water, edge)

    def _render_firemen(self, screen, s, pt, now) -> None:
        active = self._connected()
        for m in active:
            center = pt(m.x, m.y)
            color = hex_to_rgb(m.player.color)
            dx, dy = m.facing
            # Punta de flecha hacia donde mira.
            tip = [pt(m.x + dx * 24, m.y + dy * 24),
                   pt(m.x + dx * 15 - dy * 8, m.y + dy * 15 + dx * 8),
                   pt(m.x + dx * 15 + dy * 8, m.y + dy * 15 - dx * 8)]
            pygame.draw.polygon(screen, color, tip)
            pygame.draw.polygon(screen, INK_DARK, tip, max(1, int(2 * s)))
            draw_cute_avatar(screen, center, int(PLAYER_RADIUS * s), m.player.color, m.player.shape,
                             is_pinging=m.stun > 0.0, t=now)
            helmet = pygame.Rect(0, 0, int(22 * s), int(18 * s))
            helmet.midtop = pt(m.x, m.y - 22)
            dome = [(helmet.centerx - math.cos(a * math.pi / 8) * helmet.w / 2,
                     helmet.centery + 2 - math.sin(a * math.pi / 8) * helmet.h / 2) for a in range(9)]
            pygame.draw.polygon(screen, (226, 62, 62), dome)
            pygame.draw.polygon(screen, INK_DARK, dome, max(1, int(2 * s)))
            pygame.draw.line(screen, INK_DARK, (helmet.x - int(3 * s), helmet.centery + 2),
                             (helmet.right + int(3 * s), helmet.centery + 2), max(2, int(3 * s)))
            pygame.draw.circle(screen, ACCENT_YELLOW, (helmet.centerx, helmet.y + int(6 * s)), max(2, int(3 * s)))
        # Lo que llevan, los nombres y las barras van por encima de todos.
        for m in active:
            dx, dy = m.facing
            hold = pt(m.x + dx * 15, m.y + dy * 11 + 4)
            if m.bucket:
                self._render_bucket(screen, s, hold)
            elif m.pet is not None:
                self._draw_pet(screen, s, hold, self.pets[m.pet].kind, 0.85)
            name = self._text(int(10 * s), m.player.name[:10])
            tag = name.get_rect(centerx=pt(m.x, m.y)[0], top=pt(m.x, m.y + 14)[1])
            pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(6 * s), 0), border_radius=5)
            screen.blit(name, tag)
            if m.fill > 0.0:
                bar = pygame.Rect(0, 0, int(38 * s), int(9 * s))
                bar.midbottom = pt(m.x, m.y - 26)
                pygame.draw.rect(screen, CARD_WHITE, bar, border_radius=4)
                done = bar.copy()
                done.width = int(bar.width * min(1.0, m.fill / FILL_TIME))
                pygame.draw.rect(screen, (70, 160, 240), done, border_radius=4)
                pygame.draw.rect(screen, INK_DARK, bar, width=max(1, int(2 * s)), border_radius=4)
            if m.stun > 0.0:
                for i in range(3):
                    a = self._clock * 7 + i * math.tau / 3
                    star = pt(m.x + math.cos(a) * 16, m.y - 24 + math.sin(a) * 5)
                    pygame.draw.circle(screen, ACCENT_YELLOW, star, max(2, int(4 * s)))
                    pygame.draw.circle(screen, INK_DARK, star, max(2, int(4 * s)), 1)

    def _render_particles(self, screen, s, pt) -> None:
        if not self.particles:
            return
        if not self.scene_cache_enabled:
            self._render_particles_full(screen, s, pt)
            return
        self._render_particles_grouped(screen, s, pt)

    def _particle_circle(self, p: Particle, s, pt) -> tuple[tuple[int, int, int, int], tuple[int, int], int]:
        fade = 1.0 - p.age / p.life
        return (*p.color, int(190 * fade)), pt(p.x, p.y), max(1, int(p.size * s * (1.4 - 0.4 * fade)))

    def _render_particles_full(self, screen, s, pt) -> None:
        """Dibujado original: una capa transparente del tamaño de la pantalla con todas."""
        layer = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        for p in self.particles:
            color, center, radius = self._particle_circle(p, s, pt)
            pygame.draw.circle(layer, color, center, radius)
        screen.blit(layer, (0, 0))

    def _render_particles_grouped(self, screen, s, pt) -> None:
        """
        Igual que `_render_particles_full`, pero con una capa pequeña por cada grupo de
        partículas que se tocan, no una del tamaño de la pantalla (crearla y mezclarla cuesta
        ~20 ms en la Raspberry Pi 3B+). Dentro de la capa cada círculo sobrescribe al anterior
        y la capa se mezcla de una vez con la pantalla: las partículas que se solapan (y solo
        esas) deben compartir capa y orden; las demás no se afectan entre sí.
        """
        bounds = screen.get_rect()
        circles = [self._particle_circle(p, s, pt) for p in self.particles]
        boxes: list[pygame.Rect] = []
        for _, (cx, cy), radius in circles:
            box = pygame.Rect(cx - radius - 1, cy - radius - 1, 2 * radius + 3, 2 * radius + 3)
            boxes.append(box.clip(bounds))
        # Grupos de cajas que se solapan, con una rejilla para no comparar todas con todas.
        parent = list(range(len(boxes)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        grid: dict[tuple[int, int], list[int]] = {}
        for i, box in enumerate(boxes):
            if box.w == 0 or box.h == 0:
                continue  # fuera de la pantalla: no pinta nada
            for gx in range(box.left // 32, box.right // 32 + 1):
                for gy in range(box.top // 32, box.bottom // 32 + 1):
                    cell = grid.setdefault((gx, gy), [])
                    for j in cell:
                        if boxes[j].colliderect(box):
                            parent[find(i)] = find(j)
                    cell.append(i)
        groups: dict[int, list[int]] = {}
        for i, box in enumerate(boxes):
            if box.w and box.h:
                groups.setdefault(find(i), []).append(i)
        for members in groups.values():
            area = boxes[members[0]].unionall([boxes[i] for i in members[1:]])
            layer = pygame.Surface(area.size, pygame.SRCALPHA)
            for i in members:  # en el orden original
                color, (cx, cy), radius = circles[i]
                pygame.draw.circle(layer, color, (cx - area.x, cy - area.y), radius)
            screen.blit(layer, area.topleft)

    def _text(self, size: int, value: str, color=INK_DARK) -> pygame.Surface:
        """Texto ya renderizado: casi todos los de la partida se repiten fotograma tras fotograma."""
        if not self.scene_cache_enabled:
            return self._font(size).render(value, True, color)
        key = (size, value, color)
        surf = self._texts.get(key)
        if surf is None:
            if len(self._texts) >= 128:  # los nombres y los marcadores son pocos: cota de seguridad
                self._texts.clear()
            surf = self._texts[key] = self._font(size).render(value, True, color)
        return surf

    def _sprite(self, key: tuple, area: pygame.Rect, draw,
                margin: int = 96) -> tuple[pygame.Surface, tuple[int, int]]:
        """
        Dibujo con transparencia guardado por `key`. `draw(canvas, dx, dy)` lo pinta en una
        superficie vacía como lo pintaría en pantalla, desplazado (dx, dy); `area` es donde se
        espera que caiga (con margen) y se recorta a lo que realmente se dibujó. Devuelve la
        superficie y su posición en pantalla.
        """
        entry = self._sprites.get(key)
        if entry is None:
            if len(self._sprites) >= 96:  # el marcador de fuego cambia cada 0,5 s: cota
                self._sprites.clear()
            area = area.inflate(2 * margin, 2 * margin)
            canvas = pygame.Surface(area.size, pygame.SRCALPHA)
            draw(canvas, -area.x, -area.y)
            bounds = canvas.get_bounding_rect()
            sprite = canvas.subsurface(bounds).copy()
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            entry = self._sprites[key] = (sprite, (area.x + bounds.x, area.y + bounds.y))
        return entry

    def _render_hud(self, screen, s, pt) -> None:
        def panel(x, width) -> pygame.Rect:
            return pygame.Rect(pt(x, 16), (int(width * s), int(66 * s)))

        def draw_panel(surface, r, fill, dx, dy) -> None:
            _draw_shadow_card(surface, r.move(dx, dy), fill=fill, radius=int(16 * s),
                              shadow_offset=int(5 * s), border_width=max(2, int(4 * s)))

        def text(surface, value, size, center) -> None:
            surf = self._text(int(size * s), value)
            surface.blit(surf, surf.get_rect(center=center))

        def card(key, r, draw) -> None:
            """Cada tarjeta del marcador cambia rara vez: se dibuja entera una vez."""
            if self.scene_cache_enabled:
                sprite, pos = self._sprite(("hud", *key, tuple(r), s), r, draw,
                                           margin=int(16 * max(1.0, s)))
                screen.blit(sprite, pos)
            else:
                draw(screen, 0, 0)

        title = panel(136, 380)

        def draw_title(surface, dx, dy) -> None:
            draw_panel(surface, title, CARD_WHITE, dx, dy)
            text(surface, "BOMBEROS", 26, (title.centerx + dx, title.y + int(23 * s) + dy))
            text(surface, self.house.name, 15, (title.centerx + dx, title.y + int(49 * s) + dy))

        card(("title", self.house.name), title, draw_title)

        left = TIME_LIMIT - self.elapsed
        clock = panel(532, 130)
        seconds = max(0, math.ceil(left))
        clock_fill = ACCENT_CORAL if left <= 20 else CARD_WHITE

        def draw_clock(surface, dx, dy) -> None:
            draw_panel(surface, clock, clock_fill, dx, dy)
            text(surface, f"{seconds // 60}:{seconds % 60:02d}", 38,
                 (clock.centerx + dx, clock.centery + dy))

        card(("clock", seconds, clock_fill), clock, draw_clock)

        pets = panel(678, 220)

        def draw_pets(surface, dx, dy) -> None:
            draw_panel(surface, pets, CARD_WHITE, dx, dy)
            text(surface, f"Rescatadas {self.rescued}/{len(self.pets)}", 17,
                 (pets.centerx + dx, pets.y + int(19 * s) + dy))
            for i, pet in enumerate(self.pets):
                center = (pets.centerx + int((i - (len(self.pets) - 1) / 2) * 38 * s) + dx,
                          pets.y + int(46 * s) + dy)
                fill = {"rescued": ACCENT_MINT, "fled": (170, 170, 178)}.get(pet.state, CARD_WHITE)
                pygame.draw.circle(surface, fill, center, int(15 * s))
                self._draw_pet(surface, s, center, pet.kind, 0.7)
                if pet.state == "fled":
                    d = int(10 * s)
                    pygame.draw.line(surface, INK_DARK, (center[0] - d, center[1] + d),
                                     (center[0] + d, center[1] - d), max(2, int(3 * s)))

        card(("pets", tuple((pet.kind, pet.state) for pet in self.pets)), pets, draw_pets)

        burning = self.fire.burning_fraction()
        heat = panel(914, 230)
        bar = pygame.Rect(heat.x + int(18 * s), heat.y + int(40 * s), heat.width - int(36 * s), int(15 * s))
        burnt = len(self.fire.burnt) / max(1, len(self.fire.flammable))
        # En rojo lo que arde y, a continuación, en gris lo ya perdido.
        fire_w = int(bar.width * burning)
        lost = bar.copy()
        lost.width = min(bar.width, fire_w + int(bar.width * burnt))
        percent = math.ceil(burning * 100)

        def draw_heat(surface, dx, dy) -> None:
            draw_panel(surface, heat, CARD_WHITE, dx, dy)
            text(surface, f"Casa ardiendo: {percent} %", 18,
                 (heat.centerx + dx, heat.y + int(21 * s) + dy))
            bar_r, lost_r = bar.move(dx, dy), lost.move(dx, dy)
            pygame.draw.rect(surface, (240, 232, 220), bar_r, border_radius=bar.height // 2)
            if lost.width > 0:
                pygame.draw.rect(surface, (90, 82, 90), lost_r, border_radius=bar.height // 2)
            if fire_w > 0:
                pygame.draw.rect(surface, ACCENT_CORAL,
                                 (bar_r.x, bar_r.y, max(bar.height, fire_w), bar.height),
                                 border_radius=bar.height // 2)
            pygame.draw.rect(surface, INK_DARK, bar_r, width=max(1, int(2 * s)),
                             border_radius=bar.height // 2)

        card(("heat", percent, fire_w, lost.width), heat, draw_heat)

        text(screen, "Mantén [A] en la boca de riego · [A] con cubo: lanzar o pasar · "
             "[B] coger o soltar mascota", 16, pt(640, 101))

    def _render_banner(self, screen, s, pt, title: str, subtitle: str) -> None:
        card = pygame.Rect(0, 0, int(620 * s), int(120 * s))
        card.center = pt(*ARENA.center)
        _draw_shadow_card(screen, card, fill=ACCENT_YELLOW if self.won else ACCENT_CORAL,
                          radius=int(24 * s), shadow_offset=int(10 * s), border_width=max(3, int(6 * s)))
        big = self._font(int(40 * s)).render(title, True, INK_DARK)
        screen.blit(big, big.get_rect(center=(card.centerx, card.centery - int(18 * s))))
        small = self._font(int(20 * s)).render(subtitle, True, INK_DARK)
        screen.blit(small, small.get_rect(center=(card.centerx, card.centery + int(32 * s))))
