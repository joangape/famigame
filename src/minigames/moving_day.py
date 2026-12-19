"""
La Mudanza: entre todos llevan un sofá por los pasillos de una casa hasta el
camión. Primer minijuego cooperativo (EPIC-07).

El sofá es un cuerpo rígido (posición y ángulo) que mueven las fuerzas de quienes
lo tienen agarrado, con rozamiento proporcional al número de jugadores, y que
choca con las paredes de la rejilla por SAT.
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
from src.minigames.collisions import drive, push_apart
from src.minigames.coop import TeamResult, coop_scores
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720; la casa es una rejilla de celdas.
CELL: int = 40
COLS: int = 30
ROWS: int = 14
ARENA = pygame.Rect(40, 140, COLS * CELL, ROWS * CELL)

PLAYER_RADIUS: float = 20.0
PLAYER_MAX_SPEED: float = 240.0
PLAYER_ACCEL: float = 1600.0
PLAYER_BRAKE: float = 9.0  # frenado exponencial al soltar la cruceta (1/s)

# El sofá mide unos 3 x 1 diámetros de jugador y no cabe de lado por una puerta
# de tres celdas (120).
SOFA_LENGTH: float = 132.0
SOFA_WIDTH: float = 44.0
SHELF_LENGTH: float = 88.0
SHELF_WIDTH: float = 44.0
GRIP_OFFSET: float = 16.0  # del borde del mueble al centro de quien lo agarra
# Quien va agarrado se encoge un poco: así caben los dos lados por una puerta.
HOLD_RADIUS: float = 15.0
GRAB_REACH: float = 34.0  # distancia máxima al puesto de un asa para agarrarla

FORCE: float = 1000.0  # la F de la especificación
STATIC_RATIO: float = 0.4  # F_s = 0,4 · N · F
MIN_STATIC: float = 1.2  # con 2 o más conectados, uno solo no basta
KINETIC_RATIO: float = 0.5  # rozamiento en movimiento respecto al estático
# La masa crece con el grupo: la velocidad no depende de cuántos sean.
MASS_PER_PLAYER: float = 1.2
SHELF_WEIGHT: float = 0.5  # la estantería pesa la mitad que el sofá
LINEAR_DAMPING: float = 6.0
ANGULAR_DAMPING: float = 14.0
MAX_SPEED: float = 200.0
MAX_OMEGA: float = 1.6
REST_SPEED: float = 2.0
REST_OMEGA: float = 0.02

MAX_DT: float = 0.05
SUBSTEPS: int = 4
BUMP_SPEED: float = 60.0  # por debajo, tocar la pared no es un golpe
BUMP_COOLDOWN: float = 0.6
MAX_MARKS: int = 12

TIME_LIMIT: float = 120.0
CELEBRATION_TIME: float = 2.0
BONUS_TIME_LEFT: float = 40.0  # con más tiempo por delante aparece la estantería
NOTICE_TIME: float = 1.6
BANNER_TIME: float = 2.5

BUMP_HAPTIC: list[int] = [90]
SLIP_HAPTIC: list[int] = [40, 40, 40]
GRAB_HAPTIC: list[int] = [20]
DELIVERY_HAPTIC: list[int] = [60, 40, 60]

MOVING_DAY_INFO = MinigameInfo(
    id="moving_day",
    title="¡La Mudanza!",
    subtitle="Cooperativo: todos a una",
    instructions=(
        "Llevad el sofá al camión. Acércate a un asa, mantén [A] y empuja con la cruceta. "
        "Solo se mueve si empujáis varios hacia el mismo lado; en sentidos opuestos desde los extremos, gira."
    ),
    controls_hint="Cruceta: Moverse / Empujar | [A] mantenido: Agarrar",
    duration=7.0,
    cooperative=True,
)

DIRECTION_VECTORS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}


# ---------------------------------------------------------------------- mapas

@dataclass(frozen=True)
class HouseMap:
    """
    Planta de una casa. «#» es pared, «.» parqué, «,» baldosa y «T» el camión.
    `start` es el centro del sofá en celdas y su ángulo en grados.
    """

    name: str
    rows: tuple[str, ...]
    start: tuple[float, float, float]

    def is_wall(self, col: int, row: int) -> bool:
        if not (0 <= col < COLS and 0 <= row < ROWS):
            return True
        return self.rows[row][col] == "#"

    @property
    def truck(self) -> pygame.Rect:
        """Zona de carga del camión, en unidades lógicas."""
        cells = [(c, r) for r, line in enumerate(self.rows) for c, ch in enumerate(line) if ch == "T"]
        cols, rows = [c for c, _ in cells], [r for _, r in cells]
        return pygame.Rect(
            ARENA.left + min(cols) * CELL, ARENA.top + min(rows) * CELL,
            (max(cols) - min(cols) + 1) * CELL, (max(rows) - min(rows) + 1) * CELL,
        )


MAPS: tuple[HouseMap, ...] = (
    HouseMap(
        name="El piso del pasillo",
        rows=(
            "##############################",
            "#,,,,,,,,#TTTTTT.............#",
            "#,,,,,,,,#TTTTTT.............#",
            "#,,,,,,,,#TTTTTT.............#",
            "#,,,,,,,,#TTTTTT.............#",
            "#,,,,,,,,#TTTTTT.............#",
            "#,,,,,,,,##############......#",
            "#,,,,,,,,#...................#",
            "#,,,,,,,,....................#",
            "#,,,,,,,,....................#",
            "#,,,,,,,,....................#",
            "#,,,,,,,,#...................#",
            "#,,,,,,,,#...................#",
            "##############################",
        ),
        start=(5.0, 4.0, 90.0),
    ),
    HouseMap(
        name="El salón de la columna",
        rows=(
            "##############################",
            "#,,,,,,,#..........#,,TTTTTTT#",
            "#,,,,,,,...........#,,TTTTTTT#",
            "#,,,,,,,...........#,,TTTTTTT#",
            "#,,,,,,,...........#,,TTTTTTT#",
            "#,,,,,,,#....##....#,,TTTTTTT#",
            "#,,,,,,,#....##....#,,,,,,,,,#",
            "#,,,,,,,#....##....#,,,,,,,,,#",
            "#,,,,,,,#....##....#,,,,,,,,,#",
            "#,,,,,,,#...........,,,,,,,,,#",
            "#,,,,,,,#...........,,,,,,,,,#",
            "#,,,,,,,#...........,,,,,,,,,#",
            "#,,,,,,,#..........#,,,,,,,,,#",
            "##############################",
        ),
        start=(4.5, 8.0, 90.0),
    ),
    HouseMap(
        name="La casa de la puerta",
        rows=(
            "##############################",
            "#,,,,,,,,,##.................#",
            "#,,,,,,,,,##.................#",
            "#,,,,,,,,,,,.................#",
            "#,,,,,,,,,,,.................#",
            "#,,,,,,,,,,,.................#",
            "####################...#######",
            "####################...#######",
            "#TTTTTT......................#",
            "#TTTTTT......................#",
            "#TTTTTT......................#",
            "#TTTTTT.....##...............#",
            "#TTTTTT.....##...............#",
            "##############################",
        ),
        start=(4.0, 3.0, 0.0),
    ),
)


def to_logical(col: float, row: float) -> tuple[float, float]:
    return ARENA.left + col * CELL, ARENA.top + row * CELL


def distance_field(house: HouseMap, col: int, row: int) -> dict[tuple[int, int], int]:
    """Distancia en celdas, andando por el suelo, desde una celda a todas las demás."""
    distances = {(col, row): 0}
    queue = deque([(col, row)])
    while queue:
        c, r = queue.popleft()
        for n in ((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)):
            if n not in distances and not house.is_wall(*n):
                distances[n] = distances[(c, r)] + 1
                queue.append(n)
    return distances


# ---------------------------------------------------------------------- choques

def rect_hits_wall(house: HouseMap, x: float, y: float, angle: float,
                   length: float, width: float) -> bool:
    """
    Si un rectángulo girado pisa alguna celda de pared. Teorema del eje separador
    con los dos ejes del mundo y los dos del rectángulo.
    """
    hl, hw = length / 2, width / 2
    ux, uy = math.cos(angle), math.sin(angle)
    ex = abs(ux) * hl + abs(uy) * hw  # semiancho de la caja que lo envuelve
    ey = abs(uy) * hl + abs(ux) * hw
    half = CELL / 2
    reach = half * (abs(ux) + abs(uy))  # proyección de una celda sobre los ejes propios
    eps = 1e-6
    for row in range(int((y - ey - ARENA.top + eps) // CELL), int((y + ey - ARENA.top - eps) // CELL) + 1):
        for col in range(int((x - ex - ARENA.left + eps) // CELL), int((x + ex - ARENA.left - eps) // CELL) + 1):
            if not house.is_wall(col, row):
                continue
            # La caja ya los solapa en los ejes del mundo: faltan los propios.
            dx = ARENA.left + col * CELL + half - x
            dy = ARENA.top + row * CELL + half - y
            if abs(dx * ux + dy * uy) < hl + reach - eps and abs(dy * ux - dx * uy) < hw + reach - eps:
                return True
    return False


def _walls_near(house: HouseMap, x: float, y: float, radius: float):
    """Rectángulos (izq, arriba) de las celdas de pared que pueden tocar un círculo."""
    for row in range(int((y - radius - ARENA.top) // CELL), int((y + radius - ARENA.top) // CELL) + 1):
        for col in range(int((x - radius - ARENA.left) // CELL), int((x + radius - ARENA.left) // CELL) + 1):
            if house.is_wall(col, row):
                yield ARENA.left + col * CELL, ARENA.top + row * CELL


def circle_hits_wall(house: HouseMap, x: float, y: float, radius: float) -> bool:
    for left, top in _walls_near(house, x, y, radius):
        dx = x - min(max(x, left), left + CELL)
        dy = y - min(max(y, top), top + CELL)
        if math.hypot(dx, dy) < radius - 1e-6:
            return True
    return False


def _push_out(x: float, y: float, radius: float,
              left: float, top: float, right: float, bottom: float) -> tuple[float, float]:
    """Cuánto hay que mover un círculo para sacarlo de un rectángulo alineado."""
    px, py = min(max(x, left), right), min(max(y, top), bottom)
    dx, dy = x - px, y - py
    distance = math.hypot(dx, dy)
    if distance >= radius:
        return 0.0, 0.0
    if distance > 1e-6:
        push = radius - distance
        return dx / distance * push, dy / distance * push
    # El centro está dentro: se sale por el lado más cercano.
    exits = (
        (left - x - radius, 0.0), (right - x + radius, 0.0),
        (0.0, top - y - radius), (0.0, bottom - y + radius),
    )
    return min(exits, key=lambda e: abs(e[0]) + abs(e[1]))


# ---------------------------------------------------------------------- entidades

@dataclass(frozen=True)
class Handle:
    """Un asa en coordenadas del mueble: el punto del borde y el sitio de quien la agarra."""

    edge: tuple[float, float]
    spot: tuple[float, float]


def _side_handle(x: float, side: int, width: float) -> Handle:
    return Handle((x, side * width / 2), (x, side * (width / 2 + GRIP_OFFSET)))


def _end_handle(side: int, length: float) -> Handle:
    return Handle((side * length / 2, 0.0), (side * (length / 2 + GRIP_OFFSET), 0.0))


SOFA_HANDLES: tuple[Handle, ...] = (
    *(_side_handle(x, side, SOFA_WIDTH) for side in (-1, 1) for x in (-44.0, 0.0, 44.0)),
    _end_handle(-1, SOFA_LENGTH),
    _end_handle(1, SOFA_LENGTH),
)
SHELF_HANDLES: tuple[Handle, ...] = tuple(
    _side_handle(x, side, SHELF_WIDTH) for side in (-1, 1) for x in (-40.0, 40.0)
)


@dataclass
class Furniture:
    kind: str  # "sofa" o "shelf"
    x: float
    y: float
    angle: float
    length: float
    width: float
    handles: tuple[Handle, ...]
    weight: float = 1.0
    vx: float = 0.0
    vy: float = 0.0
    omega: float = 0.0
    marks: list[tuple[float, float]] = field(default_factory=list)  # golpes, en local

    def world(self, local: tuple[float, float], x: float | None = None,
              y: float | None = None, angle: float | None = None) -> tuple[float, float]:
        a = self.angle if angle is None else angle
        cos, sin = math.cos(a), math.sin(a)
        lx, ly = local
        return (
            (self.x if x is None else x) + lx * cos - ly * sin,
            (self.y if y is None else y) + lx * sin + ly * cos,
        )

    def local(self, x: float, y: float) -> tuple[float, float]:
        cos, sin = math.cos(self.angle), math.sin(self.angle)
        dx, dy = x - self.x, y - self.y
        return dx * cos + dy * sin, dy * cos - dx * sin

    def corners(self) -> list[tuple[float, float]]:
        hl, hw = self.length / 2, self.width / 2
        return [self.world(c) for c in ((-hl, -hw), (hl, -hw), (hl, hw), (-hl, hw))]


@dataclass
class Mover:
    player: Player
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    direction: str = "none"
    holding: int | None = None  # índice del asa del mueble en juego
    a_held: bool = False
    connected: bool = True
    notice: float = 0.0  # «¡Se te escapa!»


def _make_sofa(house: HouseMap) -> Furniture:
    col, row, degrees = house.start
    x, y = to_logical(col, row)
    return Furniture("sofa", x, y, math.radians(degrees), SOFA_LENGTH, SOFA_WIDTH, SOFA_HANDLES)


def _make_shelf(house: HouseMap) -> Furniture:
    col, row, degrees = house.start
    x, y = to_logical(col, row)
    return Furniture("shelf", x, y, math.radians(degrees), SHELF_LENGTH, SHELF_WIDTH,
                     SHELF_HANDLES, weight=SHELF_WEIGHT)


class MovingDayMinigame(BaseMinigame):
    """
    Cooperativo. Con [A] mantenido se agarra un asa y la cruceta empuja el mueble
    desde ella. Ganan todos si el sofá entra entero en el camión en 120 s; si les
    sobra tiempo, pueden llevar además una estantería.
    """

    def __init__(
        self,
        info: MinigameInfo = MOVING_DAY_INFO,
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
        # False dibuja como antes de optimizar (referencia de las pruebas de píxeles).
        self.scene_cache_enabled: bool = True
        self._hud_cards: dict[tuple, pygame.Surface | None] = {}
        self._texts: dict[tuple, pygame.Surface] = {}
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
            self._open_cells = {
                (c, r): not any(house.is_wall(c + dc, r + dr) for dc in (-1, 0, 1) for dr in (-1, 0, 1))
                for r in range(ROWS) for c in range(COLS)
            }
            self.truck = house.truck
            self.elapsed = 0.0
            self.piece = _make_sofa(house)
            self.loaded: list[Furniture] = []
            self.bumps = 0
            self.celebration = 0.0
            self.banner = 0.0
            self.delivery_time: float | None = None
            self.net_force = (0.0, 0.0)
            self.heavy = False
            self.contributions = {p.id: 0.0 for p in self.players}
            self._bump_ready = 0.0
            self._finished = False
            self._clock = 0.0
            self._distances = distance_field(
                house,
                int((self.truck.centerx - ARENA.left) // CELL),
                int((self.truck.centery - ARENA.top) // CELL),
            )
            self._initial_distance = max(1.0, self.remaining_distance(self.piece.x, self.piece.y))
            self.movers: dict[str, Mover] = {}
            self._spawn()

    def _spawn(self) -> None:
        """Coloca a todos en el suelo, lo más cerca posible del sofá y sin pisarlo."""
        start = (int((self.piece.x - ARENA.left) // CELL), int((self.piece.y - ARENA.top) // CELL))
        walk = distance_field(self.house, *start)
        cells = sorted(
            walk,
            key=lambda c: (math.dist(to_logical(c[0] + 0.5, c[1] + 0.5), (self.piece.x, self.piece.y))
                           + walk[c] * CELL, c),
        )
        for player in self.players:
            for col, row in cells:
                x, y = to_logical(col + 0.5, row + 0.5)
                lx, ly = self.piece.local(x, y)
                outside = math.hypot(max(0.0, abs(lx) - self.piece.length / 2),
                                     max(0.0, abs(ly) - self.piece.width / 2))
                if outside < PLAYER_RADIUS + GRIP_OFFSET:
                    continue
                if any(math.dist((x, y), (m.x, m.y)) < 2 * PLAYER_RADIUS + 4 for m in self.movers.values()):
                    continue
                break
            self.movers[player.id] = Mover(player, x, y)

    def _connected(self) -> list[Mover]:
        return [m for m in self.movers.values() if m.connected]

    def holders(self) -> list[Mover]:
        with self._lock:
            return [m for m in self._connected() if m.holding is not None]

    def thresholds(self) -> tuple[float, float]:
        """Rozamiento estático (fuerza, par) del mueble con los conectados de ahora."""
        with self._lock:
            players = len(self._connected())
            ratio = STATIC_RATIO * players * self.piece.weight
            # Quien se queda solo tiene que poder moverlo.
            if players >= 2:
                ratio = max(ratio, MIN_STATIC)
            force = ratio * FORCE
            return force, force * self.piece.length / 2

    def remaining_distance(self, x: float, y: float) -> float:
        """Lo que falta hasta el camión andando por los pasillos."""
        if self.truck.collidepoint(x, y):
            return 0.0
        col, row = int((x - ARENA.left) // CELL), int((y - ARENA.top) // CELL)
        options = []
        for c, r in ((col, row), (col + 1, row), (col - 1, row), (col, row + 1), (col, row - 1)):
            if (c, r) in self._distances:
                options.append(self._distances[(c, r)] * CELL
                               + math.dist((x, y), to_logical(c + 0.5, r + 0.5)))
        return min(options, default=getattr(self, "_initial_distance", 0.0))

    @property
    def progress(self) -> float:
        with self._lock:
            if self.delivered:
                return 1.0
            remaining = self.remaining_distance(self.piece.x, self.piece.y)
            return max(0.0, min(1.0, 1.0 - remaining / self._initial_distance))

    @property
    def delivered(self) -> bool:
        """Si el sofá ya está en el camión."""
        return self.delivery_time is not None

    @property
    def stars(self) -> int:
        with self._lock:
            if not self.delivered:
                return 0
            stars = 3 if self.bumps <= 1 else (2 if self.bumps <= 4 else 1)
            extras = sum(p.kind != "sofa" for p in self.loaded)
            return min(3, stars + extras)

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            m = self.movers.get(player.id)
            if m is None or not m.connected or self.is_finished():
                return False

            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTION_VECTORS:
                    return False
                m.direction = target
                return True

            if button != "a":
                return False
            if action in ("press", "button_down", "button"):
                m.a_held = True
                if m.holding is None:
                    self._try_grab(m)
                return True
            if action in ("release", "button_up"):
                m.a_held = False
                m.holding = None
                return True
            return False

    def _try_grab(self, m: Mover) -> bool:
        if self.celebration > 0.0:
            return False
        taken = {o.holding for o in self.holders()}
        best: tuple[float, int, tuple[float, float]] | None = None
        for i, handle in enumerate(self.piece.handles):
            if i in taken:
                continue
            x, y = self.piece.world(handle.spot)
            distance = math.dist((m.x, m.y), (x, y))
            if distance > GRAB_REACH or circle_hits_wall(self.house, x, y, HOLD_RADIUS):
                continue
            if best is None or distance < best[0]:
                best = (distance, i, (x, y))
        if best is None:
            return False
        _, m.holding, (m.x, m.y) = best
        m.vx = m.vy = 0.0
        m.notice = 0.0
        self._haptics.append((m.player.id, list(GRAB_HAPTIC)))
        self.sound_engine.play("click")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            m = self.movers.get(player_id)
            if m is not None:
                m.connected = False
                m.holding = None
                m.a_held = False
                m.direction = "none"
                m.vx = m.vy = 0.0

    def on_resume(self) -> None:
        with self._lock:
            # En pausa no llega el «soltar»: se comprueba qué [A] siguen pulsados.
            for m in self._connected():
                if m.a_held and not m.player.input_state["buttons"].get("a", False):
                    m.a_held = False
                    m.holding = None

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
        dt = min(MAX_DT, max(0.0, dt))
        with self._lock:
            if self.is_finished() or dt <= 0.0:
                return
            self._clock += dt
            self.banner = max(0.0, self.banner - dt)
            for m in self.movers.values():
                m.notice = max(0.0, m.notice - dt)
            if self.celebration > 0.0:
                self.celebration = max(0.0, self.celebration - dt)
                if self.celebration == 0.0:
                    self._finished = True
                return

            self.elapsed += dt
            # Con [A] mantenido se agarra en cuanto se llega a un asa.
            for m in self._connected():
                if m.a_held and m.holding is None:
                    self._try_grab(m)
            h = dt / SUBSTEPS
            for _ in range(SUBSTEPS):
                self._step(h)
                if self.piece_in_truck():
                    self._deliver()
                    break
            if self.elapsed >= TIME_LIMIT and self.celebration == 0.0:
                self._finished = True

    def _forces(self) -> tuple[float, float, float]:
        """Fuerza total y par de todos los que empujan."""
        fx = fy = torque = 0.0
        for m in self.holders():
            dx, dy = DIRECTION_VECTORS[m.direction]
            rx, ry = self.piece.world(self.piece.handles[m.holding].edge, x=0.0, y=0.0)
            fx += dx * FORCE
            fy += dy * FORCE
            torque += (rx * dy - ry * dx) * FORCE
        return fx, fy, torque

    def _accelerate(self, h: float) -> None:
        piece = self.piece
        fx, fy, torque = self._forces()
        self.net_force = (fx, fy)
        static_force, static_torque = self.thresholds()
        mass = MASS_PER_PLAYER * max(2, len(self._connected())) * piece.weight
        inertia = mass * (piece.length ** 2 + piece.width ** 2) / 12

        moving = math.hypot(piece.vx, piece.vy) > REST_SPEED
        turning = abs(piece.omega) > REST_OMEGA
        pushing = any(m.direction != "none" for m in self.holders())
        starts = math.hypot(fx, fy) > static_force + 1e-6
        rotates = abs(torque) > static_torque + 1e-6
        self.heavy = pushing and not (moving or turning or starts or rotates)

        if moving or starts:
            piece.vx += fx / mass * h
            piece.vy += fy / mass * h
            speed = math.hypot(piece.vx, piece.vy)
            if speed > 0.0:
                slowed = max(0.0, speed - KINETIC_RATIO * static_force / mass * h)
                slowed = min(MAX_SPEED, slowed * math.exp(-LINEAR_DAMPING * h))
                piece.vx *= slowed / speed
                piece.vy *= slowed / speed
        else:
            piece.vx = piece.vy = 0.0

        if turning or rotates:
            piece.omega += torque / inertia * h
            omega = max(0.0, abs(piece.omega) - KINETIC_RATIO * static_torque / inertia * h)
            omega = min(MAX_OMEGA, omega * math.exp(-ANGULAR_DAMPING * h))
            piece.omega = math.copysign(omega, piece.omega)
        else:
            piece.omega = 0.0

    def _blocked(self, x: float, y: float, angle: float) -> bool:
        return rect_hits_wall(self.house, x, y, angle, self.piece.length, self.piece.width)

    def _move_piece(self, h: float) -> None:
        piece = self.piece
        x, y, angle = piece.x + piece.vx * h, piece.y + piece.vy * h, piece.angle + piece.omega * h
        if not self._blocked(x, y, angle):
            piece.x, piece.y, piece.angle = x, y, angle
            return
        # Choca: se prueba cada movimiento por separado para que resbale por la pared.
        impact, side = 0.0, (0.0, 0.0)
        if piece.vx:
            if not self._blocked(x, piece.y, piece.angle):
                piece.x = x
            else:
                impact, side = abs(piece.vx), (math.copysign(1.0, piece.vx), 0.0)
                piece.vx = 0.0
        if piece.vy:
            if not self._blocked(piece.x, y, piece.angle):
                piece.y = y
            else:
                if abs(piece.vy) > impact:
                    impact, side = abs(piece.vy), (0.0, math.copysign(1.0, piece.vy))
                piece.vy = 0.0
        if piece.omega:
            if not self._blocked(piece.x, piece.y, angle):
                piece.angle = angle
            else:
                tip = abs(piece.omega) * math.hypot(piece.length, piece.width) / 2
                if tip > impact:
                    impact, side = tip, (0.0, 0.0)
                piece.omega = 0.0
        if impact > BUMP_SPEED:
            self._bump(side)

    def _bump(self, side: tuple[float, float]) -> None:
        if self._clock < self._bump_ready:
            return
        self._bump_ready = self._clock + BUMP_COOLDOWN
        self.bumps += 1
        piece = self.piece
        # La marca sale en el lado que ha dado contra la pared.
        if side == (0.0, 0.0):
            lx, ly = self._rng.choice((-1, 1)) * piece.length / 2, self._rng.choice((-1, 1)) * piece.width / 2
        else:
            cx, cy = piece.local(piece.x + side[0], piece.y + side[1])
            lx = math.copysign(piece.length / 2, cx) if abs(cx) > 0.5 else self._rng.uniform(-0.4, 0.4) * piece.length
            ly = math.copysign(piece.width / 2, cy) if abs(cy) > 0.5 else self._rng.uniform(-0.3, 0.3) * piece.width
        piece.marks = (piece.marks + [(lx * 0.85, ly * 0.7)])[-MAX_MARKS:]
        for m in self.holders():
            self._haptics.append((m.player.id, list(BUMP_HAPTIC)))
            self._sounds.append((m.player.id, "bump"))
        self.sound_engine.play("hit")

    def _carry(self, h: float) -> None:
        """Lleva a los agarrados con su asa; quien no quepa, se suelta."""
        piece = self.piece
        slipped = False
        for m in self.holders():
            handle = piece.handles[m.holding]
            x, y = piece.world(handle.spot)
            if circle_hits_wall(self.house, x, y, HOLD_RADIUS):
                m.holding = None
                m.a_held = False  # hay que volver a pulsar [A]
                m.notice = NOTICE_TIME
                self._haptics.append((m.player.id, list(SLIP_HAPTIC)))
                self._sounds.append((m.player.id, "hit"))
                slipped = True
                continue
            m.x, m.y = x, y
            # Trabajo útil: empujar a favor de como se mueve su asa.
            rx, ry = piece.world(handle.edge, x=0.0, y=0.0)
            dx, dy = DIRECTION_VECTORS[m.direction]
            work = dx * (piece.vx - piece.omega * ry) + dy * (piece.vy + piece.omega * rx)
            self.contributions[m.player.id] += max(0.0, work) * h
        if slipped:
            self.sound_engine.play("warning")

    def _step(self, h: float) -> None:
        self._accelerate(h)
        self._move_piece(h)
        self._carry(h)
        self._move_free_players(h)

    def _move_free_players(self, h: float) -> None:
        active = self._connected()
        free = [m for m in active if m.holding is None]
        for m in free:
            drive(m, DIRECTION_VECTORS[m.direction], h, PLAYER_ACCEL, PLAYER_MAX_SPEED, PLAYER_BRAKE)
        for i, a in enumerate(free):
            for b in free[i + 1:]:
                push_apart(a, b, 2 * PLAYER_RADIUS, PLAYER_RADIUS)
        holders = [m for m in active if m.holding is not None]
        for m in free:
            for o in holders:  # quien va agarrado no se mueve: se aparta el libre
                dx, dy = m.x - o.x, m.y - o.y
                distance = math.hypot(dx, dy)
                if 1e-6 < distance < 2 * HOLD_RADIUS:
                    push = 2 * HOLD_RADIUS - distance
                    m.x += dx / distance * push
                    m.y += dy / distance * push
            self._keep_off_furniture(m)
            self._keep_off_walls(m)  # la pared manda sobre todo lo demás

    def _keep_off_furniture(self, m: Mover) -> None:
        piece = self.piece
        # Lejos del mueble `_push_out` no empuja: se evita pasar a coordenadas locales.
        reach = math.hypot(piece.length, piece.width) / 2 + PLAYER_RADIUS + 1.0
        ddx, ddy = m.x - piece.x, m.y - piece.y
        if ddx * ddx + ddy * ddy > reach * reach:
            return
        lx, ly = piece.local(m.x, m.y)
        dx, dy = _push_out(lx, ly, PLAYER_RADIUS, -piece.length / 2, -piece.width / 2,
                           piece.length / 2, piece.width / 2)
        if dx or dy:
            wx, wy = piece.world((dx, dy), x=0.0, y=0.0)
            m.x += wx
            m.y += wy

    def _keep_off_walls(self, m: Mover) -> None:
        # Sin paredes en las 9 celdas de alrededor no hay nada que empujar (el radio es menor
        # que una celda).
        col, row = int((m.x - ARENA.left) // CELL), int((m.y - ARENA.top) // CELL)
        if self._open_cells.get((col, row)):
            return
        for _ in range(2):
            x0, y0 = m.x, m.y
            for left, top in list(_walls_near(self.house, m.x, m.y, PLAYER_RADIUS)):
                dx, dy = _push_out(m.x, m.y, PLAYER_RADIUS, left, top, left + CELL, top + CELL)
                m.x += dx
                m.y += dy
                if dx * m.vx < 0:
                    m.vx = 0.0
                if dy * m.vy < 0:
                    m.vy = 0.0
            if m.x == x0 and m.y == y0:
                break  # nada le ha empujado: la segunda vuelta repetiría lo mismo

    # ------------------------------------------------------------------ entrega

    def piece_in_truck(self) -> bool:
        """Si el mueble en juego está entero dentro del camión."""
        t = self.truck
        return all(
            t.left - 0.5 <= x <= t.right + 0.5 and t.top - 0.5 <= y <= t.bottom + 0.5
            for x, y in self.piece.corners()
        )

    def _deliver(self) -> None:
        piece = self.piece
        piece.vx = piece.vy = piece.omega = 0.0
        self.loaded.append(piece)
        first = not self.delivered
        if first:
            self.delivery_time = self.elapsed
        for m in self._connected():
            if m.holding is not None:
                m.holding = None
                m.a_held = False
            self._haptics.append((m.player.id, list(DELIVERY_HAPTIC)))
        self.net_force = (0.0, 0.0)
        self.heavy = False
        self.sound_engine.play("score")
        if first and TIME_LIMIT - self.elapsed > BONUS_TIME_LEFT:
            self.piece = _make_shelf(self.house)
            self.banner = BANNER_TIME
        else:
            self.celebration = CELEBRATION_TIME

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            if self._finished or (self.players and not self._connected()):
                return True
            return self.elapsed >= TIME_LIMIT and self.celebration == 0.0

    def get_team_result(self) -> TeamResult:
        with self._lock:
            details = [f"Golpes: {self.bumps}"]
            if self.delivered:
                headline = "¡Mudanza completada!"
                details.append(f"Sofá cargado en {math.ceil(self.delivery_time)} s")
                if any(p.kind == "shelf" for p in self.loaded):
                    details.append("¡Estantería también!")
            else:
                headline = "¡El camión se ha ido sin el sofá!"
                details.append(f"Recorrido: {round(self.progress * 100)} %")
            return TeamResult(self.delivered, self.stars, self.progress, headline, details)

    def get_scores(self) -> list[PlayerScore]:
        with self._lock:
            gone = {pid for pid, m in self.movers.items() if not m.connected}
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

            key = (w, h, self.house.name)
            if self._background is None or self._background[0] != key:
                self._background = (key, self._draw_house((w, h), s, pt))
            screen.blit(self._background[1], (0, 0))

            for piece in self.loaded:
                self._render_furniture(screen, s, pt, piece)
            if self.piece not in self.loaded:
                self._render_furniture(screen, s, pt, self.piece)
                self._render_handles(screen, s, pt)
            if self.piece not in self.loaded:
                self._render_force(screen, s, pt)  # por debajo de los avatares
            self._render_players(screen, s, pt, now)
            if self.heavy:
                self._render_heavy(screen, s, pt)
            self._render_hud(screen, s, pt)
            if self.celebration > 0.0:
                self._render_banner(screen, s, pt, "¡Mudanza completada!", "¡Todo al camión!")
            elif self.banner > 0.0:
                self._render_banner(screen, s, pt, "¡Sofá cargado!", "Os sobra tiempo: ¡a por la estantería!")

    def _draw_house(self, size, s, pt) -> pygame.Surface:
        """Suelo, paredes y camión: no cambian, se dibujan una sola vez."""
        surface = pygame.Surface(size)
        _draw_neobrutalist_background(surface, *size)

        def cell_rect(col, row) -> pygame.Rect:
            left, top = pt(*to_logical(col, row))
            right, bottom = pt(*to_logical(col + 1, row + 1))
            return pygame.Rect(left, top, right - left, bottom - top)

        thin = max(1, int(s))
        for row, line in enumerate(self.house.rows):
            for col, ch in enumerate(line):
                r = cell_rect(col, row)
                if ch == "#":
                    pygame.draw.rect(surface, (110, 98, 122), r)
                elif ch == ",":
                    pygame.draw.rect(surface, (232, 240, 242) if (row + col) % 2 else (214, 228, 232), r)
                elif ch == ".":
                    pygame.draw.rect(surface, (233, 196, 140) if row % 2 else (224, 184, 128), r)
                    pygame.draw.line(surface, (190, 148, 98), r.topleft, r.topright, thin)
                    if (col + 2 * row) % 3 == 0:
                        pygame.draw.line(surface, (190, 148, 98), r.topleft, r.bottomleft, thin)

        self._draw_truck(surface, s, pt)

        # Contorno solo donde una pared da al suelo.
        edge = max(2, int(4 * s))
        for row in range(ROWS):
            for col in range(COLS):
                if not self.house.is_wall(col, row):
                    continue
                r = cell_rect(col, row)
                for (dc, dr), a, b in (
                    ((0, -1), r.topleft, r.topright), ((0, 1), r.bottomleft, r.bottomright),
                    ((-1, 0), r.topleft, r.bottomleft), ((1, 0), r.topright, r.bottomright),
                ):
                    if not self.house.is_wall(col + dc, row + dr):
                        pygame.draw.line(surface, INK_DARK, a, b, edge)
        left, top = pt(ARENA.left, ARENA.top)
        right, bottom = pt(ARENA.right, ARENA.bottom)
        pygame.draw.rect(surface, INK_DARK, (left, top, right - left, bottom - top), width=edge)
        return surface

    def _draw_truck(self, surface, s, pt) -> None:
        t = self.truck
        left, top = pt(t.left, t.top)
        right, bottom = pt(t.right, t.bottom)
        bed = pygame.Rect(left, top, right - left, bottom - top)
        pygame.draw.rect(surface, (158, 172, 190), bed)
        for x in range(bed.left + int(20 * s), bed.right, max(4, int(24 * s))):
            pygame.draw.line(surface, (132, 146, 166), (x, bed.top), (x, bed.bottom), max(1, int(3 * s)))
        # Franjas de la rampa de carga y las dos puertas traseras abiertas.
        stripe = max(3, int(8 * s))
        for i, x in enumerate(range(bed.left, bed.right, stripe * 2)):
            for y in (bed.top, bed.bottom - stripe):
                pygame.draw.rect(surface, ACCENT_YELLOW if i % 2 == 0 else INK_DARK,
                                 (x, y, min(stripe * 2, bed.right - x), stripe))
        pygame.draw.rect(surface, INK_DARK, bed, width=max(2, int(4 * s)))
        for door_top in (bed.top, bed.bottom - int(36 * s)):
            door = pygame.Rect(bed.right - int(12 * s), door_top, int(12 * s), int(36 * s))
            pygame.draw.rect(surface, ACCENT_CORAL, door)
            pygame.draw.rect(surface, INK_DARK, door, width=max(1, int(2 * s)))
        label = self._font(int(26 * s)).render("CAMIÓN", True, CARD_WHITE)
        shadow = self._font(int(26 * s)).render("CAMIÓN", True, INK_DARK)
        offset = max(1, int(2 * s))
        surface.blit(shadow, shadow.get_rect(center=(bed.centerx + offset, bed.centery + offset)))
        surface.blit(label, label.get_rect(center=bed.center))

    def _render_furniture(self, screen, s, pt, piece: Furniture) -> None:
        line = max(2, int(3 * s))

        def poly(x0, y0, x1, y1, color) -> None:
            points = [pt(*piece.world(c)) for c in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            pygame.draw.polygon(screen, color, points)
            pygame.draw.polygon(screen, INK_DARK, points, line)

        hl, hw = piece.length / 2, piece.width / 2
        shadow = [(x + int(5 * s), y + int(6 * s)) for x, y in (pt(*c) for c in piece.corners())]
        pygame.draw.polygon(screen, (90, 74, 80), shadow)
        if piece.kind == "sofa":
            dark, light = (86, 104, 196), (138, 160, 240)
            poly(-hl, -hw, hl, hw, dark)
            arm = 16
            seat = (piece.length - 2 * arm) / 3
            for i in range(3):  # cojines
                x0 = -hl + arm + i * seat
                poly(x0 + 1, -hw + 14, x0 + seat - 1, hw - 2, light)
            poly(-hl, -hw + 10, -hl + arm, hw, dark)
            poly(hl - arm, -hw + 10, hl, hw, dark)
        else:
            poly(-hl, -hw, hl, hw, (150, 100, 60))
            books = (ACCENT_CORAL, ACCENT_MINT, ACCENT_YELLOW, CARD_WHITE, (138, 160, 240))
            step = (piece.length - 12) / 10
            for i in range(10):
                x0 = -hl + 6 + i * step
                poly(x0, -hw + 7, x0 + step, hw - 7, books[i % len(books)])
        for mx, my in piece.marks:
            for dx, dy in ((6, 5), (6, -5)):
                pygame.draw.line(screen, CARD_WHITE, pt(*piece.world((mx - dx, my - dy))),
                                 pt(*piece.world((mx + dx, my + dy))), line)

    def _render_handles(self, screen, s, pt) -> None:
        taken = {m.holding for m in self.holders()}
        for i, handle in enumerate(self.piece.handles):
            if i not in taken:
                center = pt(*self.piece.world(handle.edge))
                pygame.draw.circle(screen, CARD_WHITE, center, max(3, int(7 * s)))
                pygame.draw.circle(screen, INK_DARK, center, max(3, int(7 * s)), max(1, int(2 * s)))

    def _render_players(self, screen, s, pt, now) -> None:
        holders = self.holders()
        hands = []
        for m in holders:
            # Dos brazos hasta el borde del mueble, a los lados del asa.
            handle = self.piece.handles[m.holding]
            (ex, ey), (sx, sy) = handle.edge, handle.spot
            nx, ny = (sx - ex) / GRIP_OFFSET, (sy - ey) / GRIP_OFFSET
            for side in (-1, 1):
                hand = pt(*self.piece.world((ex - ny * side * 10, ey + nx * side * 10)))
                pygame.draw.line(screen, INK_DARK, pt(m.x, m.y), hand, max(4, int(9 * s)))
                pygame.draw.line(screen, hex_to_rgb(m.player.color), pt(m.x, m.y), hand, max(2, int(5 * s)))
                hands.append((hand, m.player.color))
        for m in self._connected():
            radius = PLAYER_RADIUS if m.holding is None else HOLD_RADIUS
            draw_cute_avatar(screen, pt(m.x, m.y), int(radius * s), m.player.color, m.player.shape,
                             is_pinging=False, t=now)
        for hand, color in hands:
            pygame.draw.circle(screen, hex_to_rgb(color), hand, max(3, int(5 * s)))
            pygame.draw.circle(screen, INK_DARK, hand, max(3, int(5 * s)), max(1, int(2 * s)))
        # Hacia dónde empuja cada uno, los nombres de quien anda suelto y los avisos.
        for m in holders:
            if m.direction != "none":
                dx, dy = DIRECTION_VECTORS[m.direction]
                # Sale del borde del avatar para no taparle la cara.
                start = pt(m.x + dx * HOLD_RADIUS, m.y + dy * HOLD_RADIUS)
                self._arrow(screen, start, (dx, dy), 8 * s, INK_DARK, max(2, int(4 * s)))
        for m in self._connected():
            center = pt(m.x, m.y)
            if m.holding is None:
                name = self._text(m.player.name[:10], int(11 * s))
                tag = name.get_rect(centerx=center[0], top=center[1] + int(12 * s))
                pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(6 * s), 0), border_radius=5)
                screen.blit(name, tag)
            if m.notice > 0.0:
                text = self._text("¡Se te escapa!", int(15 * s))
                bubble = text.get_rect(center=(center[0], center[1] - int(34 * s)))
                bubble = bubble.inflate(int(14 * s), int(6 * s))
                _draw_shadow_card(screen, bubble, fill=ACCENT_CORAL, radius=int(8 * s),
                                  shadow_offset=2, border_width=max(1, int(2 * s)))
                screen.blit(text, text.get_rect(center=bubble.center))

    @staticmethod
    def _arrow(screen, start, direction, length, color, width) -> None:
        dx, dy = direction
        end = (start[0] + dx * length, start[1] + dy * length)
        head = max(6.0, width * 2.5)
        pygame.draw.line(screen, color, start, end, width)
        pygame.draw.polygon(screen, color, [
            (end[0] + dx * head, end[1] + dy * head),
            (end[0] - dy * head * 0.8, end[1] + dx * head * 0.8),
            (end[0] + dy * head * 0.8, end[1] - dx * head * 0.8),
        ])

    def _render_force(self, screen, s, pt) -> None:
        """Flecha tenue con la fuerza total."""
        fx, fy = self.net_force
        total = math.hypot(fx, fy)
        center = pt(self.piece.x, self.piece.y)
        if total > 0.0:
            static_force, _ = self.thresholds()
            length = (20 + 50 * min(1.5, total / static_force)) * s
            color = (*(ACCENT_MINT if total > static_force else CARD_WHITE), 170)
            if self.scene_cache_enabled and self._arrow_on_small_layer(
                    screen, center, (fx / total, fy / total), length, color, max(4, int(10 * s))):
                return
            layer = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
            self._arrow(layer, center, (fx / total, fy / total), length, color, max(4, int(10 * s)))
            screen.blit(layer, (0, 0))

    def _arrow_on_small_layer(self, screen, start, direction, length, color, width) -> bool:
        """
        La flecha tenue en una capa del tamaño de la flecha, no de la pantalla (una capa
        SRCALPHA de 1280x720 cuesta ~20 ms en la Pi). Los puntos se calculan igual que en
        `_arrow` y solo se desplazan en enteros, así que los píxeles son los mismos.
        """
        dx, dy = direction
        end = (start[0] + dx * length, start[1] + dy * length)
        head = max(6.0, width * 2.5)
        tip = (end[0] + dx * head, end[1] + dy * head)
        wing_a = (end[0] - dy * head * 0.8, end[1] + dx * head * 0.8)
        wing_b = (end[0] + dy * head * 0.8, end[1] - dx * head * 0.8)
        xs = (start[0], end[0], tip[0], wing_a[0], wing_b[0])
        ys = (start[1], end[1], tip[1], wing_a[1], wing_b[1])
        margin = int(width) + 3
        left, top = int(min(xs)) - margin, int(min(ys)) - margin
        right, bottom = int(max(xs)) + margin + 1, int(max(ys)) + margin + 1
        sw, sh = screen.get_size()
        if left < 0 or top < 0 or right > sw or bottom > sh:
            return False  # la flecha se sale: pygame recorta distinto, se dibuja a mano
        layer = pygame.Surface((right - left, bottom - top), pygame.SRCALPHA)

        def shift(p):
            return (p[0] - left, p[1] - top)

        pygame.draw.line(layer, color, shift(start), shift(end), width)
        pygame.draw.polygon(layer, color, [shift(tip), shift(wing_a), shift(wing_b)])
        screen.blit(layer, (left, top))
        return True

    def _render_heavy(self, screen, s, pt) -> None:
        center = pt(self.piece.x, self.piece.y - 104)
        text = self._text("¡Pesa mucho!", int(20 * s))
        bubble = text.get_rect(center=center).inflate(int(22 * s), int(10 * s))
        _draw_shadow_card(screen, bubble, fill=ACCENT_YELLOW, radius=int(10 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(text, text.get_rect(center=bubble.center))

    def _render_hud(self, screen, s, pt) -> None:
        cached = self.scene_cache_enabled

        def card(x, y, width, height, fill, texts, bar=None) -> None:
            """
            Una tarjeta del marcador con sus textos y, si lleva, la barra de progreso.
            `texts`: (texto, tamaño, centro como (fracción en x, desplazamiento en y)); el
            centro en y es `y + desplazamiento` y el de x el centro de la tarjeta.
            """
            r = pygame.Rect(pt(x, y), (int(width * s), int(height * s)))
            placed = [(value, size, (r.centerx, r.y + dy) if dy is not None else r.center)
                      for value, size, dy in texts]
            if not (cached and self._hud_sprite(screen, s, r, fill, placed, bar)):
                self._draw_hud_card(screen, s, r, fill, placed, bar, 0, 0)

        left = TIME_LIMIT - self.elapsed
        seconds = max(0, math.ceil(left))
        card(510, 22, 150, 70, ACCENT_CORAL if left <= 15 else CARD_WHITE,
             [(f"{seconds // 60}:{seconds % 60:02d}", 38, None)])
        card(680, 22, 150, 70, CARD_WHITE, [(f"Golpes: {self.bumps}", 22, None)])
        card(40, 22, 440, 70, CARD_WHITE,
             [("LA MUDANZA", 26, int(24 * s)), (self.house.name, 16, int(52 * s))])

        goal = "Sofá al camión" if not self.delivered else "Ahora, la estantería"
        value = self.progress
        if self.piece.kind == "shelf":
            value = max(0.0, min(1.0, 1.0 - self.remaining_distance(self.piece.x, self.piece.y)
                                 / self._initial_distance))
        card(850, 22, 390, 70, CARD_WHITE, [(goal, 18, int(22 * s))], bar=value)

        hint = "Mantén [A] junto a un asa y empujad todos hacia el mismo lado"
        center = pt(640, 118)
        surf = self._text(hint, int(17 * s))
        screen.blit(surf, surf.get_rect(center=center))

    def _text(self, value: str, size: int) -> pygame.Surface:
        """Texto de la interfaz (INK_DARK): se vuelve a dibujar tal cual casi todos los fotogramas."""
        if not self.scene_cache_enabled:
            return self._font(size).render(value, True, INK_DARK)
        key = (value, max(10, size))
        surf = self._texts.get(key)
        if surf is None:
            if len(self._texts) >= 256:
                self._texts.clear()
            surf = self._texts[key] = self._font(size).render(value, True, INK_DARK)
        return surf

    def _draw_hud_card(self, surface, s, r, fill, placed, bar, ox, oy) -> None:
        """La tarjeta de la interfaz tal como se dibuja a mano; (ox, oy) la desplaza en un lienzo."""
        r = r.move(-ox, -oy)
        _draw_shadow_card(surface, r, fill=fill, radius=int(16 * s),
                          shadow_offset=int(5 * s), border_width=max(2, int(4 * s)))
        for value, size, center in placed:
            surf = self._font(int(size * s)).render(value, True, INK_DARK)
            surface.blit(surf, surf.get_rect(center=(center[0] - ox, center[1] - oy)))
        if bar is not None:
            track = pygame.Rect(r.x + int(24 * s), r.y + int(40 * s), r.width - int(48 * s), int(18 * s))
            pygame.draw.rect(surface, (240, 232, 220), track, border_radius=track.height // 2)
            if bar > 0.0:
                fill_rect = pygame.Rect(track.x, track.y, max(track.height, int(track.width * bar)), track.height)
                pygame.draw.rect(surface, ACCENT_MINT, fill_rect, border_radius=track.height // 2)
            pygame.draw.rect(surface, INK_DARK, track, width=max(1, int(2 * s)),
                             border_radius=track.height // 2)

    def _hud_sprite(self, screen, s, r, fill, placed, bar) -> bool:
        """
        Pega la tarjeta como un sprite (tarjeta, sombra, textos y barra en un lienzo con alfa)
        en vez de dibujarla con cuatro primitivas y varios textos. Solo cambia con lo que
        muestra; la barra, con los píxeles que mide el relleno. Devuelve False si hay que
        dibujarla a mano: si no cabe entera en la pantalla (pygame recorta distinto) o si
        algún texto no cae dentro de la parte opaca de la tarjeta (el suavizado del texto sobre
        un fondo transparente saldría distinto).
        """
        shadow = int(5 * s)
        sw, sh = screen.get_size()
        if r.left < 0 or r.top < 0 or r.right + shadow > sw or r.bottom + shadow > sh:
            return False
        fill_width = None
        if bar is not None:
            track_width = r.width - int(48 * s)
            fill_width = max(int(18 * s), int(track_width * bar)) if bar > 0.0 else 0
        key = (s, r.size, fill, tuple((v, z, (c[0] - r.x, c[1] - r.y)) for v, z, c in placed), fill_width)
        if key in self._hud_cards:
            sprite = self._hud_cards[key]
        else:
            if len(self._hud_cards) >= 256:
                self._hud_cards.clear()
            sprite = None
            if self._texts_inside(s, r, placed):
                sprite = pygame.Surface((r.width + shadow, r.height + shadow), pygame.SRCALPHA)
                self._draw_hud_card(sprite, s, r, fill, placed, bar, r.x, r.y)
            self._hud_cards[key] = sprite
        if sprite is None:
            return False
        screen.blit(sprite, r.topleft)
        return True

    def _texts_inside(self, s, r, placed) -> bool:
        """Si cada texto cae por completo dentro de la tarjeta redondeada (con 2 píxeles de margen)."""
        radius = int(16 * s)
        for value, size, center in placed:
            width, height = self._font(int(size * s)).size(value)
            box = pygame.Rect(0, 0, width, height)
            box.center = center
            if not r.contains(box):
                return False
            for cx, cy in ((box.left, box.top), (box.right, box.top), (box.left, box.bottom), (box.right, box.bottom)):
                # Esquina redondeada más cercana: el punto debe quedar dentro del círculo.
                ex = min(max(cx, r.left + radius), r.right - radius)
                ey = min(max(cy, r.top + radius), r.bottom - radius)
                if math.hypot(cx - ex, cy - ey) > radius - 2:
                    return False
        return True

    def _render_banner(self, screen, s, pt, title: str, subtitle: str) -> None:
        card = pygame.Rect(0, 0, int(620 * s), int(120 * s))
        card.center = pt(*ARENA.center)
        _draw_shadow_card(screen, card, fill=ACCENT_YELLOW, radius=int(24 * s),
                          shadow_offset=int(10 * s), border_width=max(3, int(6 * s)))
        big = self._font(int(40 * s)).render(title, True, INK_DARK)
        screen.blit(big, big.get_rect(center=(card.centerx, card.centery - int(18 * s))))
        small = self._font(int(20 * s)).render(subtitle, True, INK_DARK)
        screen.blit(small, small.get_rect(center=(card.centerx, card.centery + int(32 * s))))
