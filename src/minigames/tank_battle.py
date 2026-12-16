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
    ACCENT_YELLOW,
    CARD_WHITE,
    DOT_CREAM,
    INK_DARK,
    _draw_shadow_card,
    draw_cute_avatar,
    hex_to_rgb,
)
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720. El mapa es una rejilla de celdas
# del tamaño de un tanque: así las paredes tienen el grosor de un jugador.
CELL: int = 40
COLS: int = 30
ROWS: int = 14
ARENA = pygame.Rect(40, 140, COLS * CELL, ROWS * CELL)

WALL_COVERAGE_MIN: float = 0.05
WALL_COVERAGE_MAX: float = 0.15
WALL_LENGTH_MIN: int = 2
WALL_LENGTH_MAX: int = 7
# Huecos de al menos dos celdas entre paredes y con el borde: ningún tanque queda encerrado.
WALL_GAP: int = 2

TANK_RADIUS: float = CELL / 2 - 1
FORWARD_SPEED: float = 170.0
REVERSE_SPEED: float = 110.0
TURN_SPEED: float = math.radians(200)
MAX_HEALTH: int = 10


@dataclass(frozen=True)
class Weapon:
    name: str
    speed: float
    damage: int
    cooldown: float
    radius: float


BULLET = Weapon("bullet", speed=650.0, damage=1, cooldown=0.2, radius=4.0)
MISSILE = Weapon("missile", speed=260.0, damage=4, cooldown=2.0, radius=7.0)
WEAPONS = {"a": BULLET, "b": MISSILE}

MAX_SUBSTEP: float = 1.0 / 240.0
HIT_HAPTIC: list[int] = [60]
DESTROYED_HAPTIC: list[int] = [200, 80, 200]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

TANK_BATTLE_INFO = MinigameInfo(
    id="tank_battle",
    title="¡Pelea de Tanques!",
    subtitle="¡Todos contra todos!",
    instructions="Conduce como un tanque: arriba/abajo avanza, izquierda/derecha gira. [A] ráfaga, [B] misil. ¡Gana el último en pie!",
    controls_hint="Cruceta: Conducir | [A]: Disparo | [B]: Misil",
    duration=5.0,
)


@dataclass
class Tank:
    player: Player
    x: float
    y: float
    angle: float
    health: int = MAX_HEALTH
    direction: str = "none"
    held: dict[str, bool] = field(default_factory=lambda: {"a": False, "b": False})
    cooldowns: dict[str, float] = field(default_factory=lambda: {"a": 0.0, "b": 0.0})
    hit_flash: float = 0.0
    destroyed_at: float | None = None

    @property
    def alive(self) -> bool:
        return self.destroyed_at is None


@dataclass
class Shot:
    weapon: Weapon
    owner_id: str
    x: float
    y: float
    vx: float
    vy: float


@dataclass
class Blast:
    x: float
    y: float
    radius: float
    age: float = 0.0


def generate_walls(rng: random.Random | None = None) -> set[tuple[int, int]]:
    """
    Paredes rectas en la rejilla que cubren entre el 5 % y el 15 % del mapa.
    Entre dos paredes, o entre una pared y el borde, quedan siempre al menos
    dos celdas libres, así que todo el espacio libre queda conectado.
    """
    rng = rng or random.Random()
    target = round(COLS * ROWS * rng.uniform(WALL_COVERAGE_MIN, WALL_COVERAGE_MAX))
    target = max(target, math.ceil(COLS * ROWS * WALL_COVERAGE_MIN))
    walls: set[tuple[int, int]] = set()
    for _ in range(5000):
        if len(walls) >= target:
            break
        length = min(rng.randint(WALL_LENGTH_MIN, WALL_LENGTH_MAX), target - len(walls))
        length = max(length, 1)
        horizontal = rng.random() < 0.5
        dc, dr = (1, 0) if horizontal else (0, 1)
        c = rng.randint(WALL_GAP, COLS - WALL_GAP - 1 - dc * (length - 1))
        r = rng.randint(WALL_GAP, ROWS - WALL_GAP - 1 - dr * (length - 1))
        cells = [(c + dc * i, r + dr * i) for i in range(length)]
        if c + dc * (length - 1) > COLS - WALL_GAP - 1 or r + dr * (length - 1) > ROWS - WALL_GAP - 1:
            continue
        if any(
            (cc + oc, rr + orr) in walls
            for cc, rr in cells
            for oc in range(-WALL_GAP, WALL_GAP + 1)
            for orr in range(-WALL_GAP, WALL_GAP + 1)
        ):
            continue
        walls.update(cells)
    return walls


def free_cells_connected(walls: set[tuple[int, int]]) -> bool:
    free = [(c, r) for c in range(COLS) for r in range(ROWS) if (c, r) not in walls]
    seen = {free[0]}
    queue = deque([free[0]])
    while queue:
        c, r = queue.popleft()
        for nc, nr in ((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)):
            if 0 <= nc < COLS and 0 <= nr < ROWS and (nc, nr) not in walls and (nc, nr) not in seen:
                seen.add((nc, nr))
                queue.append((nc, nr))
    return len(seen) == len(free)


def _cell_rect(cell: tuple[int, int]) -> pygame.Rect:
    return pygame.Rect(ARENA.left + cell[0] * CELL, ARENA.top + cell[1] * CELL, CELL, CELL)


class TankBattleMinigame(BaseMinigame):
    """Todos contra todos en un mapa con paredes generadas al azar."""

    def __init__(
        self,
        info: MinigameInfo = TANK_BATTLE_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Capa ya dibujada con el fondo, la arena y las paredes (ver render). Se puede apagar
        # para compararla píxel a píxel con el dibujado completo
        # (tests/test_tank_battle_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene_layer: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        # Tarjetas del marcador ya dibujadas, por (tamaño, jugador, vida, estado de los ojos).
        self._hud_cards: dict[tuple, pygame.Surface] = {}
        # Avatares de los tanques (su tamaño no cambia), por (color, forma, radio, ojos).
        self._avatars: dict[tuple, tuple[pygame.Surface, int]] = {}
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
            self.set_map(generate_walls())

    def set_map(self, walls: set[tuple[int, int]]) -> None:
        """Usa un mapa concreto y reparte los tanques lejos unos de otros."""
        with self._lock:
            self.walls = set(walls)
            self.elapsed = 0.0
            self.shots: list[Shot] = []
            self.blasts: list[Blast] = []
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self.tanks: dict[str, Tank] = {}
            for player, (x, y) in zip(self.players, self._spawn_points(len(self.players))):
                angle = math.atan2(ARENA.centery - y, ARENA.centerx - x)
                self.tanks[player.id] = Tank(player, x, y, angle)

    def _spawn_points(self, count: int) -> list[tuple[float, float]]:
        # Celdas con todo su alrededor libre, elegidas para quedar lo más separadas posible.
        candidates = [
            (c, r)
            for c in range(1, COLS - 1)
            for r in range(1, ROWS - 1)
            if all((c + dc, r + dr) not in self.walls for dc in (-1, 0, 1) for dr in (-1, 0, 1))
        ]
        corners = [(1, 1), (COLS - 2, ROWS - 2), (COLS - 2, 1), (1, ROWS - 2)]
        chosen: list[tuple[int, int]] = []
        for corner in corners[: min(count, len(corners))]:
            # Con paredes junto a dos esquinas, ambas podían caer en la misma celda.
            apart = [c for c in candidates if all(math.dist(c, o) > 4 for o in chosen)]
            chosen.append(min(apart or candidates, key=lambda cell: math.dist(cell, corner)))
        while len(chosen) < count:
            chosen.append(max(candidates, key=lambda cell: min(math.dist(cell, o) for o in chosen)))
        return [_cell_rect(cell).center for cell in chosen]

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            tank = self.tanks.get(player.id)
            if tank is None or not tank.alive or self.is_finished():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in ("up", "down", "left", "right", "none"):
                    return False
                tank.direction = target
                return True
            if button in WEAPONS and action in ("press", "button_down", "button"):
                tank.held[button] = True
                self._try_fire(tank, button)
                return True
            if button in WEAPONS and action in ("release", "button_up"):
                tank.held[button] = False
                return True
            return False

    def _try_fire(self, tank: Tank, button: str) -> None:
        if tank.cooldowns[button] > 0.0:
            return
        weapon = WEAPONS[button]
        tank.cooldowns[button] = weapon.cooldown
        dx, dy = math.cos(tank.angle), math.sin(tank.angle)
        muzzle = TANK_RADIUS + weapon.radius + 2
        self.shots.append(
            Shot(weapon, tank.player.id, tank.x + dx * muzzle, tank.y + dy * muzzle,
                 dx * weapon.speed, dy * weapon.speed)
        )
        self.sound_engine.play("shoot", volume=0.35 if weapon is BULLET else 1.0)

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            tank = self.tanks.get(player_id)
            if tank is not None and tank.alive:
                tank.health = 0
                tank.destroyed_at = self.elapsed

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    # ------------------------------------------------------------------ física

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt
            for blast in self.blasts:
                blast.age += dt
            self.blasts = [b for b in self.blasts if b.age < 0.35]

            steps = max(1, math.ceil(dt / MAX_SUBSTEP))
            h = dt / steps
            for _ in range(steps):
                self._step(h)

    def _alive(self) -> list[Tank]:
        return [t for t in self.tanks.values() if t.alive]

    def _step(self, h: float) -> None:
        tanks = self._alive()
        for tank in tanks:
            tank.hit_flash = max(0.0, tank.hit_flash - h)
            for button in WEAPONS:
                tank.cooldowns[button] = max(0.0, tank.cooldowns[button] - h)
                if tank.held[button]:
                    self._try_fire(tank, button)
            if tank.direction == "left":
                tank.angle -= TURN_SPEED * h
            elif tank.direction == "right":
                tank.angle += TURN_SPEED * h
            elif tank.direction in ("up", "down"):
                speed = FORWARD_SPEED if tank.direction == "up" else -REVERSE_SPEED
                tank.x += math.cos(tank.angle) * speed * h
                tank.y += math.sin(tank.angle) * speed * h
        for _ in range(2):
            for i, a in enumerate(tanks):
                for b in tanks[i + 1:]:
                    self._separate(a, b)
            for tank in tanks:
                self._push_out_of_walls(tank)
        self._move_shots(h)

    @staticmethod
    def _separate(a: Tank, b: Tank) -> None:
        dx, dy = b.x - a.x, b.y - a.y
        dist = math.hypot(dx, dy)
        overlap = 2 * TANK_RADIUS - dist
        if overlap > 0.0:
            nx, ny = (dx / dist, dy / dist) if dist > 1e-6 else (1.0, 0.0)
            a.x -= nx * overlap / 2
            a.y -= ny * overlap / 2
            b.x += nx * overlap / 2
            b.y += ny * overlap / 2

    def _push_out_of_walls(self, tank: Tank) -> None:
        r = TANK_RADIUS
        tank.x = min(max(tank.x, ARENA.left + r), ARENA.right - r)
        tank.y = min(max(tank.y, ARENA.top + r), ARENA.bottom - r)
        col = int((tank.x - ARENA.left) // CELL)
        row = int((tank.y - ARENA.top) // CELL)
        for c in range(col - 1, col + 2):
            for rr in range(row - 1, row + 2):
                if (c, rr) not in self.walls:
                    continue
                cell = _cell_rect((c, rr))
                nearest_x = min(max(tank.x, cell.left), cell.right)
                nearest_y = min(max(tank.y, cell.top), cell.bottom)
                dx, dy = tank.x - nearest_x, tank.y - nearest_y
                dist = math.hypot(dx, dy)
                if dist >= r:
                    continue
                if dist > 1e-6:
                    tank.x += dx / dist * (r - dist)
                    tank.y += dy / dist * (r - dist)
                else:  # centro dentro de la celda: sale por el lado más cercano
                    exits = [
                        (tank.x - cell.left + r, -1, 0), (cell.right - tank.x + r, 1, 0),
                        (tank.y - cell.top + r, 0, -1), (cell.bottom - tank.y + r, 0, 1),
                    ]
                    push, ex, ey = min(exits)
                    tank.x += ex * push
                    tank.y += ey * push

    def _wall_at(self, x: float, y: float) -> bool:
        if not ARENA.collidepoint(x, y):
            return True
        return (int((x - ARENA.left) // CELL), int((y - ARENA.top) // CELL)) in self.walls

    def _move_shots(self, h: float) -> None:
        remaining: list[Shot] = []
        for shot in self.shots:
            shot.x += shot.vx * h
            shot.y += shot.vy * h
            if self._wall_at(shot.x, shot.y):
                self.blasts.append(Blast(shot.x, shot.y, shot.weapon.radius * 2.5))
                continue
            target = next(
                (
                    t for t in self._alive()
                    if t.player.id != shot.owner_id
                    and math.hypot(t.x - shot.x, t.y - shot.y) <= TANK_RADIUS + shot.weapon.radius
                ),
                None,
            )
            if target is None:
                remaining.append(shot)
                continue
            self._damage(target, shot.weapon)
            self.blasts.append(Blast(shot.x, shot.y, shot.weapon.radius * 4))
        self.shots = remaining

    def _damage(self, tank: Tank, weapon: Weapon) -> None:
        tank.health = max(0, tank.health - weapon.damage)
        tank.hit_flash = 0.15
        pid = tank.player.id
        if tank.health == 0:
            tank.destroyed_at = self.elapsed
            tank.held = {"a": False, "b": False}
            self._haptics.append((pid, list(DESTROYED_HAPTIC)))
            self.sound_engine.play("explosion")
        else:
            self._haptics.append((pid, list(HIT_HAPTIC)))
            self.sound_engine.play("explosion" if weapon is MISSILE else "hit", volume=0.6)
        self._sounds.append((pid, "hit"))

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            alive = len(self._alive())
            return alive <= (1 if len(self.tanks) >= 2 else 0)

    def get_scores(self) -> list[PlayerScore]:
        """Por orden de eliminación: el último en pie es primero; caer a la vez empata."""
        with self._lock:

            def key(t: Tank) -> float:
                return math.inf if t.alive else t.destroyed_at

            ordered = sorted(self.tanks.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, tank in enumerate(ordered):
                if i > 0 and key(tank) < key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=tank.player, round_score=points, total_score=points, rank=rank))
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

            def rect(r: pygame.Rect) -> pygame.Rect:
                left, top = pt(r.left, r.top)
                return pygame.Rect(left, top, math.ceil(r.width * s), math.ceil(r.height * s))

            if self.scene_cache_enabled:
                screen.blit(self._scene(w, h, s, rect), (0, 0))
            else:
                self._draw_scene(screen, w, h, s, rect)
            for tank in self.tanks.values():
                if not tank.alive:
                    self._render_tank(screen, tank, s, pt, now)
            for tank in self.tanks.values():
                if tank.alive:
                    self._render_tank(screen, tank, s, pt, now)
            self._render_shots(screen, s, pt)
            self._render_hud(screen, s, now)

    def _draw_scene(self, screen: pygame.Surface, w: int, h: int, s: float, rect) -> None:
        """Lo que no cambia durante la partida: fondo, arena y paredes."""
        _draw_neobrutalist_background(screen, w, h)
        _draw_shadow_card(screen, rect(ARENA), fill=(236, 230, 214), radius=int(10 * s),
                          shadow_offset=int(8 * s), border_width=max(3, int(5 * s)))
        self._render_walls(screen, s, rect)

    def _scene(self, w: int, h: int, s: float, rect) -> pygame.Surface:
        """
        El fondo de puntos (727 círculos), la arena y las paredes solo cambian con el tamaño de
        pantalla o el mapa: se dibujan una vez. Dibujarlos cada fotograma cuesta ~20 ms en la
        Raspberry Pi 3B+ y copiarlos ya hechos, ~7 ms.
        """
        key = (w, h, frozenset(self.walls))
        if self._scene_layer is None or self._scene_key != key:
            layer = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                layer = layer.convert()
            self._draw_scene(layer, w, h, s, rect)
            self._scene_layer, self._scene_key = layer, key
        return self._scene_layer

    def _render_walls(self, screen, s, rect) -> None:
        line = max(2, int(3 * s))
        for cell in self.walls:
            box = rect(_cell_rect(cell))
            pygame.draw.rect(screen, (92, 96, 120), box)
            pygame.draw.line(screen, (120, 124, 150), box.topleft, (box.right - 1, box.top), line)
        # Contorno de cada pared completa, no de cada bloque.
        for (c, r) in self.walls:
            box = rect(_cell_rect((c, r)))
            for (nc, nr), a, b in (
                ((c - 1, r), box.topleft, box.bottomleft),
                ((c + 1, r), box.topright, box.bottomright),
                ((c, r - 1), box.topleft, box.topright),
                ((c, r + 1), box.bottomleft, box.bottomright),
            ):
                if (nc, nr) not in self.walls:
                    pygame.draw.line(screen, INK_DARK, a, b, line)

    def _render_tank(self, screen, tank: Tank, s, pt, now) -> None:
        color = hex_to_rgb(tank.player.color) if tank.alive else (141, 153, 174)
        if tank.hit_flash > 0.0:
            color = CARD_WHITE
        cx, cy = pt(tank.x, tank.y)
        fx, fy = math.cos(tank.angle), math.sin(tank.angle)
        sx, sy = -fy, fx

        def body(length: float, width: float, shift: float = 0.0) -> list[tuple[int, int]]:
            hl, hw = length * s / 2, width * s / 2
            ox, oy = sx * shift * s, sy * shift * s
            return [
                (int(cx + ox + fx * a * hl + sx * b * hw), int(cy + oy + fy * a * hl + sy * b * hw))
                for a, b in ((1, 1), (1, -1), (-1, -1), (-1, 1))
            ]

        outline = max(1, int(2 * s))
        for side in (-1, 1):  # orugas
            tread = body(CELL - 2, 9, side * 13)
            pygame.draw.polygon(screen, INK_DARK, tread)
        hull = body(CELL - 8, 26)
        pygame.draw.polygon(screen, color, hull)
        pygame.draw.polygon(screen, INK_DARK, hull, outline)

        barrel_end = (int(cx + fx * (TANK_RADIUS + 8) * s), int(cy + fy * (TANK_RADIUS + 8) * s))
        pygame.draw.line(screen, INK_DARK, (cx, cy), barrel_end, max(4, int(8 * s)))
        pygame.draw.line(screen, color, (cx, cy), barrel_end, max(2, int(4 * s)))

        if tank.alive:
            if self.scene_cache_enabled:
                self._blit_avatar(screen, cx, cy, int(10 * s), tank.player, now)
            else:
                draw_cute_avatar(screen, (cx, cy), int(10 * s), color_hex=tank.player.color,
                                 shape=tank.player.shape, is_pinging=False, t=now)
            self._render_health(screen, tank, s, cx, cy)
        else:
            x = int(9 * s)
            pygame.draw.line(screen, ACCENT_CORAL, (cx - x, cy - x), (cx + x, cy + x), max(2, int(4 * s)))
            pygame.draw.line(screen, ACCENT_CORAL, (cx - x, cy + x), (cx + x, cy - x), max(2, int(4 * s)))

    def _blit_avatar(self, screen, cx: int, cy: int, radius: int, player: Player, now: float) -> None:
        """
        El avatar del tanque se dibuja con una decena de primitivas y su aspecto solo cambia al
        parpadear: se dibuja una vez en un sprite y se copia (unos 1,5 ms menos con cuatro
        tanques en la Raspberry Pi 3B+).
        """
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = (player.color, player.shape, radius, blinking)
        cached = self._avatars.get(key)
        if cached is None:
            half = 2 * max(10, radius)
            sprite = pygame.Surface((2 * half, 2 * half), pygame.SRCALPHA)
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            draw_cute_avatar(sprite, (half, half), radius, color_hex=player.color,
                             shape=player.shape, is_pinging=False, t=now)
            cached = self._avatars[key] = (sprite, half)
        sprite, half = cached
        screen.blit(sprite, (cx - half, cy - half))

    def _render_health(self, screen, tank: Tank, s, cx, cy) -> None:
        bar = pygame.Rect(0, 0, int(44 * s), max(4, int(7 * s)))
        bar.midbottom = (cx, cy - int((TANK_RADIUS + 10) * s))
        pygame.draw.rect(screen, CARD_WHITE, bar)
        fill = bar.copy()
        fill.width = int(bar.width * tank.health / MAX_HEALTH)
        hp_color = (6, 214, 160) if tank.health > 6 else (ACCENT_YELLOW if tank.health > 3 else ACCENT_CORAL)
        pygame.draw.rect(screen, hp_color, fill)
        pygame.draw.rect(screen, INK_DARK, bar, max(1, int(2 * s)))
        name = self._font(int(11 * s)).render(tank.player.name[:10], True, INK_DARK)
        screen.blit(name, name.get_rect(midbottom=(cx, bar.top - int(2 * s))))

    def _render_shots(self, screen, s, pt) -> None:
        for shot in self.shots:
            center = pt(shot.x, shot.y)
            r = max(2, int(shot.weapon.radius * s))
            if shot.weapon is MISSILE:
                speed = math.hypot(shot.vx, shot.vy) or 1.0
                tail = pt(shot.x - shot.vx / speed * 22, shot.y - shot.vy / speed * 22)
                pygame.draw.line(screen, ACCENT_YELLOW, tail, center, max(3, int(6 * s)))
                pygame.draw.circle(screen, ACCENT_CORAL, center, r)
            else:
                pygame.draw.circle(screen, ACCENT_YELLOW, center, r)
            pygame.draw.circle(screen, INK_DARK, center, r, max(1, int(2 * s)))
        for blast in self.blasts:
            radius = max(2, int(blast.radius * s * (0.5 + blast.age / 0.35)))
            pygame.draw.circle(screen, ACCENT_YELLOW, pt(blast.x, blast.y), radius, max(2, int(3 * s)))

    def _render_hud(self, screen, s, now) -> None:
        w = screen.get_width()
        tanks = list(self.tanks.values())
        count = max(1, len(tanks))
        gap = int(10 * s)
        card_w = min(int(200 * s), (w - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(58 * s)
        x = (w - (card_w * count + gap * (count - 1))) // 2
        for tank in tanks:
            card = pygame.Rect(x, int(18 * s), card_w, card_h)
            x += card_w + gap
            if self.scene_cache_enabled:
                screen.blit(self._hud_card(tank, s, card_w, card_h, now), card.topleft)
            else:
                self._draw_hud_card(screen, card, tank, s, now)

    def _hud_card(self, tank: Tank, s: float, card_w: int, card_h: int, now: float) -> pygame.Surface:
        """
        La tarjeta (marco, sombra, avatar, nombre y vida) solo cambia cuando cambia la vida del
        tanque o parpadea el avatar: se dibuja una vez por estado en un sprite con transparencia.
        Dibujarlas cada fotograma cuesta ~4 ms con cuatro jugadores en la Raspberry Pi 3B+.
        """
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = (s, card_w, card_h, tank.player.name, tank.player.color, tank.player.shape,
               tank.alive, tank.health, blinking)
        sprite = self._hud_cards.get(key)
        if sprite is None:
            if len(self._hud_cards) >= 200:
                self._hud_cards.clear()
            shadow = max(2, int(3 * s))
            sprite = pygame.Surface((card_w + shadow, card_h + shadow), pygame.SRCALPHA)
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            self._draw_hud_card(sprite, pygame.Rect(0, 0, card_w, card_h), tank, s, now)
            self._hud_cards[key] = sprite
        return sprite

    def _draw_hud_card(self, screen, card: pygame.Rect, tank: Tank, s: float, now: float) -> None:
        _draw_shadow_card(screen, card, fill=CARD_WHITE if tank.alive else DOT_CREAM,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))
        draw_cute_avatar(screen, (card.x + int(24 * s), card.centery), int(15 * s),
                         color_hex=tank.player.color if tank.alive else "#8D99AE",
                         shape=tank.player.shape, is_pinging=False, t=now)
        name = self._font(int(13 * s)).render(tank.player.name[:9], True, INK_DARK)
        screen.blit(name, (card.x + int(46 * s), card.y + int(8 * s)),
                    pygame.Rect(0, 0, card.right - card.x - int(54 * s), name.get_height()))
        pips = pygame.Rect(card.x + int(46 * s), card.bottom - int(20 * s),
                           card.right - card.x - int(56 * s), int(10 * s))
        pip_w = pips.width / MAX_HEALTH
        for i in range(MAX_HEALTH):
            pip = pygame.Rect(int(pips.x + i * pip_w), pips.y, max(1, int(pip_w) - 1), pips.height)
            pygame.draw.rect(screen, ACCENT_CORAL if i < tank.health else (220, 220, 226), pip)
        if not tank.alive:
            out = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
            screen.blit(out, out.get_rect(midright=(card.right - int(8 * s), card.y + int(16 * s))))
