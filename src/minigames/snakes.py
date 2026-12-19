from __future__ import annotations

from dataclasses import dataclass, field
import math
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
    draw_cute_avatar,
    hex_to_rgb,
)
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
CELL: int = 16
COLS: int = 64
ROWS: int = 36
ARENA = pygame.Rect(128, 112, COLS * CELL, ROWS * CELL)

STEP_RATE: float = 12.0  # pasos de rejilla por segundo
MAX_STEP_RATE: float = 24.0
SPEEDUP_START: float = 90.0
SPEEDUP: float = 0.4  # pasos/s que se ganan cada segundo a partir de entonces
# Al empezar nadie se mueve, para que cada uno se encuentre.
START_DELAY: float = 1.0
TURBO_TIME: float = 1.0
TURBO_COOLDOWN: float = 4.0
# El salto queda preparado este tiempo y se gasta en el primer rastro que haya
# delante: acertar el paso exacto a través del Wi-Fi sería imposible.
JUMP_WINDOW: float = 0.5
JUMP_COOLDOWN: float = 6.0
# Giros guardados: el del próximo paso y uno más.
TURN_BUFFER: int = 2
# La partida espera a que se vea el último choque.
CRASH_ANIMATION: float = 0.7
NAMES_TIME: float = 3.5

CRASH_HAPTIC: list[int] = [600]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
DIRECTIONS: dict[str, tuple[int, int]] = {
    "up": (0, -1),
    "down": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
}
# Salidas (columna, fila, rumbo): en el borde, mirando hacia dentro y sin que
# dos queden enfrentadas en la misma línea. Las ocho últimas son de reserva.
SPAWNS: tuple[tuple[int, int, str], ...] = (
    (0, 9, "right"),
    (COLS - 1, 26, "left"),
    (42, 0, "down"),
    (21, ROWS - 1, "up"),
    (0, 23, "right"),
    (COLS - 1, 12, "left"),
    (18, 0, "down"),
    (45, ROWS - 1, "up"),
    (0, 4, "right"),
    (COLS - 1, 31, "left"),
    (54, 0, "down"),
    (9, ROWS - 1, "up"),
    (0, 30, "right"),
    (COLS - 1, 5, "left"),
    (7, 0, "down"),
    (56, ROWS - 1, "up"),
)

FLOOR_COLOR = (38, 40, 58)
GRID_COLOR = (50, 53, 74)
GREY = (141, 153, 174)
SPRITE_MIN_SCALE = 0.7  # por debajo, tarjetas a mano (el avatar tiene un radio mínimo)

SNAKES_INFO = MinigameInfo(
    id="snakes",
    title="¡Serpientes!",
    subtitle="¡No te estrelles!",
    instructions="Avanzas sin parar dejando un rastro. Si chocas con un rastro o con el borde, fuera. [A] es un turbo y [B] salta el próximo rastro fino que tengas delante. ¡Gana la última serpiente!",
    controls_hint="Cruceta: Girar | [A]: Turbo | [B]: Salto",
    duration=5.0,
)


@dataclass
class Snake:
    player: Player
    col: int
    row: int
    heading: str
    turns: list[str] = field(default_factory=list)
    turbo_until: float = 0.0
    turbo_ready_at: float = 0.0
    jump_until: float = 0.0
    jump_ready_at: float = 0.0
    eliminated_tick: int | None = None
    eliminated_at: float = 0.0
    crash_cell: tuple[int, int] | None = None  # None si salió por desconexión

    @property
    def alive(self) -> bool:
        return self.eliminated_tick is None


def step_rate(elapsed: float) -> float:
    return min(MAX_STEP_RATE, STEP_RATE + max(0.0, elapsed - SPEEDUP_START) * SPEEDUP)


def _inside(col: int, row: int) -> bool:
    return 0 <= col < COLS and 0 <= row < ROWS


def _opposite(a: str, b: str) -> bool:
    ax, ay = DIRECTIONS[a]
    bx, by = DIRECTIONS[b]
    return ax == -bx and ay == -by


def _trail_color(hex_color: str) -> tuple[int, int, int]:
    """El color del jugador algo apagado, para que su cabeza destaque."""
    return tuple(int(c * 0.82) for c in hex_to_rgb(hex_color))


class SnakesMinigame(BaseMinigame):
    """
    Serpientes en rejilla: gana la última que no se estrella.

    Cada paso se divide en dos medios pasos (ticks): en los pares avanzan todas
    y en los impares solo las que llevan turbo.
    """

    def __init__(
        self,
        info: MinigameInfo = SNAKES_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con las capas en caché; False redibuja todo en cada fotograma y es la referencia
        # con la que las pruebas comparan píxeles (tests/test_snakes_scene_cache.py).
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
            self.elapsed = 0.0
            self.ticks = 0
            self.paused = False
            self._pending = 0.0  # tiempo acumulado aún sin convertir en ticks
            self._finish_at = 0.0
            self.owner: list[list[str | None]] = [[None] * COLS for _ in range(ROWS)]
            self._colors = {p.id: _trail_color(p.color) for p in self.players}
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            # Caché de dibujo: fondo fijo y rastros ya pintados.
            self._backdrop: pygame.Surface | None = None
            self._trails: pygame.Surface | None = None
            self._scene: pygame.Surface | None = None
            self._sprites: dict[tuple, object] = {}
            self._dirty: set[tuple[int, int]] = set()
            self.snakes: dict[str, Snake] = {}
            for i, player in enumerate(self.players):
                col, row, heading = SPAWNS[i % len(SPAWNS)]
                self.snakes[player.id] = Snake(player, col, row, heading)
                self._set_owner(col, row, player.id)

    def _set_owner(self, col: int, row: int, player_id: str) -> None:
        self.owner[row][col] = player_id
        self._dirty.add((col, row))

    def _alive(self) -> list[Snake]:
        return [s for s in self.snakes.values() if s.alive]

    def _decided(self) -> bool:
        return len(self._alive()) <= (1 if len(self.snakes) >= 2 else 0)

    def turbo(self, snake: Snake) -> bool:
        return self.elapsed < snake.turbo_until

    def jumping(self, snake: Snake) -> bool:
        return self.elapsed < snake.jump_until

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            snake = self.snakes.get(player.id)
            if snake is None or not snake.alive or self._decided():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target == "none":  # soltar la cruceta no detiene a la serpiente
                    return True
                if target not in DIRECTIONS or self.paused:
                    return False
                return self._turn(snake, target)
            if action in ("press", "button_down", "button") and not self.paused:
                if button == "a":
                    return self._turbo(snake)
                if button == "b":
                    return self._jump(snake)
            return False

    def _turn(self, snake: Snake, target: str) -> bool:
        last = snake.turns[-1] if snake.turns else snake.heading
        if target == last:
            return True
        if not _opposite(target, last) and len(snake.turns) < TURN_BUFFER:
            snake.turns.append(target)
            return True
        # No cabe detrás del último giro: lo sustituye si vale desde el anterior.
        if snake.turns:
            previous = snake.turns[-2] if len(snake.turns) > 1 else snake.heading
            if not _opposite(target, previous):
                snake.turns[-1] = target
                if target == previous:
                    snake.turns.pop()
                return True
        return False

    def _turbo(self, snake: Snake) -> bool:
        if self.elapsed < snake.turbo_ready_at:
            return False
        snake.turbo_until = self.elapsed + TURBO_TIME
        snake.turbo_ready_at = self.elapsed + TURBO_COOLDOWN
        self.sound_engine.play("jump")
        return True

    def _jump(self, snake: Snake) -> bool:
        if self.elapsed < snake.jump_ready_at:
            return False
        snake.jump_until = self.elapsed + JUMP_WINDOW
        snake.jump_ready_at = self.elapsed + JUMP_COOLDOWN
        self.sound_engine.play("click")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            snake = self.snakes.get(player_id)
            if snake is None or not snake.alive or self._decided():
                return
            snake.eliminated_tick = self.ticks
            snake.eliminated_at = self.elapsed

    def on_pause(self) -> None:
        with self._lock:
            self.paused = True

    def on_resume(self) -> None:
        with self._lock:
            self.paused = False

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
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt
            # Decidida la partida, el ganador ya no se mueve.
            if self.elapsed <= START_DELAY or self._decided():
                return
            self._pending += dt
            interval = 0.5 / step_rate(self.elapsed)
            while self._pending >= interval and not self._decided():
                self._pending -= interval
                self._tick()

    def _tick(self) -> None:
        self.ticks += 1
        full_step = self.ticks % 2 == 0
        movers = [s for s in self._alive() if full_step or self.turbo(s)]
        # Todos deciden su destino con el tablero de antes del tick.
        moves = [(snake, self._target(snake)) for snake in movers]
        targets = [target for _, target in moves]
        for snake, (col, row) in moves:
            if (not _inside(col, row) or self.owner[row][col] is not None
                    or targets.count((col, row)) > 1):
                self._crash(snake, (col, row))
            else:
                snake.col, snake.row = col, row
                self._set_owner(col, row, snake.player.id)

    def _target(self, snake: Snake) -> tuple[int, int]:
        """Aplica el giro pendiente y gasta el salto si hay un rastro delante."""
        if snake.turns:
            snake.heading = snake.turns.pop(0)
        dx, dy = DIRECTIONS[snake.heading]
        col, row = snake.col + dx, snake.row + dy
        if self.jumping(snake) and _inside(col, row) and self.owner[row][col] is not None:
            snake.jump_until = 0.0
            self.sound_engine.play("jump")
            return col + dx, row + dy
        return col, row

    def _crash(self, snake: Snake, cell: tuple[int, int]) -> None:
        snake.eliminated_tick = self.ticks
        snake.eliminated_at = self.elapsed
        # Contra el borde, el golpe se dibuja en la última celda de dentro.
        snake.crash_cell = cell if _inside(*cell) else (snake.col, snake.row)
        self._finish_at = self.elapsed + CRASH_ANIMATION
        self._haptics.append((snake.player.id, list(CRASH_HAPTIC)))
        self._sounds.append((snake.player.id, "hit"))
        self.sound_engine.play("hit")

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self._decided() and self.elapsed >= self._finish_at

    def get_scores(self) -> list[PlayerScore]:
        """Por orden de eliminación: la superviviente primero."""
        with self._lock:
            def key(s: Snake) -> float:
                return math.inf if s.alive else s.eliminated_tick

            ordered = sorted(self.snakes.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, snake in enumerate(ordered):
                if i > 0 and key(snake) < key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=snake.player, round_score=points,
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

            left, top = pt(*ARENA.topleft)
            right, bottom = pt(*ARENA.bottomright)
            frame = pygame.Rect(left, top, right - left, bottom - top)
            if self.scene_cache_enabled:
                # Fondo y rastros en una sola capa: un solo volcado a pantalla completa.
                if self._scene is None or self._scene.get_size() != (w, h):
                    self._build_scene(screen, s, pt, frame)
                for cell in self._dirty:
                    self._draw_cell(cell, pt, (0, 0), self._scene)
                self._dirty.clear()
                screen.blit(self._scene, (0, 0))
            else:
                self._scene = None
                self._build_cache(screen, s, pt, frame)
                screen.blit(self._backdrop, (0, 0))
                screen.blit(self._trails, frame)

            for snake in self.snakes.values():
                if snake.crash_cell is not None:
                    self._render_crash(screen, snake, s, pt)
            alive = sorted(self._alive(), key=lambda o: o.row)
            for snake in alive:
                self._render_head(screen, snake, s, pt, now)
            if self.elapsed < NAMES_TIME:
                for snake in alive:
                    self._render_name(screen, snake, s, pt)
            self._render_hud(screen, s, now)
            self._render_sidebar(screen, s, pt)

    def _draw_backdrop(self, surface, w, h, s, frame: pygame.Rect) -> None:
        _draw_neobrutalist_background(surface, w, h)
        _draw_shadow_card(surface, frame.inflate(int(12 * s), int(12 * s)), fill=INK_DARK,
                          radius=int(10 * s), shadow_offset=int(6 * s),
                          border_width=max(3, int(5 * s)))

    def _build_scene(self, screen, s, pt, frame: pygame.Rect) -> None:
        w, h = screen.get_size()
        self._scene = pygame.Surface((w, h), 0, screen)
        self._draw_backdrop(self._scene, w, h, s, frame)
        for row in range(ROWS):
            for col in range(COLS):
                self._draw_cell((col, row), pt, (0, 0), self._scene)
        self._dirty.clear()

    def _build_cache(self, screen, s, pt, frame: pygame.Rect) -> None:
        w, h = screen.get_size()
        self._backdrop = pygame.Surface((w, h), 0, screen)
        self._draw_backdrop(self._backdrop, w, h, s, frame)
        self._trails = pygame.Surface(frame.size, 0, screen)
        for row in range(ROWS):
            for col in range(COLS):
                self._draw_cell((col, row), pt, frame.topleft, self._trails)
        self._dirty.clear()

    def _draw_cell(self, cell, pt, origin, target) -> None:
        col, row = cell
        x, y = ARENA.left + col * CELL, ARENA.top + row * CELL
        left, top = pt(x, y)
        right, bottom = pt(x + CELL, y + CELL)
        box = pygame.Rect(left - origin[0], top - origin[1], right - left, bottom - top)
        owner = self.owner[row][col]
        if owner is None:
            target.fill(GRID_COLOR, box)
            target.fill(FLOOR_COLOR, (box.x, box.y, box.width - 1, box.height - 1))
        else:
            target.fill(self._colors[owner], box)

    def _cell_center(self, col: int, row: int, pt) -> tuple[int, int]:
        return pt(ARENA.left + (col + 0.5) * CELL, ARENA.top + (row + 0.5) * CELL)

    def _render_head(self, screen, snake: Snake, s, pt, now) -> None:
        cx, cy = self._cell_center(snake.col, snake.row, pt)
        player = snake.player
        dx, dy = DIRECTIONS[snake.heading]
        size = int(13 * s)
        if self.turbo(snake):
            for side in (-1, 0, 1):
                start = (cx - dx * size * 1.4 + dy * side * size * 0.8,
                         cy - dy * size * 1.4 + dx * side * size * 0.8)
                end = (start[0] - dx * size, start[1] - dy * size)
                pygame.draw.line(screen, CARD_WHITE, start, end, max(2, int(3 * s)))
        if self.jumping(snake):
            # En el aire: con sombra y aro, hasta que aterriza o se pasa el salto.
            pygame.draw.circle(screen, INK_DARK, (cx + int(4 * s), cy + int(8 * s)), size)
            pygame.draw.circle(screen, ACCENT_MINT, (cx, cy), int(size * 1.7), max(2, int(3 * s)))
            size = int(size * 1.25)
        else:
            pygame.draw.circle(screen, CARD_WHITE, (cx, cy), int(size * 1.35))
        draw_cute_avatar(screen, (cx, cy), size, color_hex=player.color,
                         shape=player.shape, is_pinging=False, t=now)

    def _render_name(self, screen, snake: Snake, s, pt) -> None:
        cx, cy = self._cell_center(snake.col, snake.row, pt)
        name = self._font(int(12 * s)).render(snake.player.name[:10], True, INK_DARK)
        tag = name.get_rect(midbottom=(cx, cy - int(20 * s)))
        if tag.top < pt(0, ARENA.top)[1]:  # pegado al borde de arriba, el nombre va debajo
            tag.top = cy + int(20 * s)
        left, right = pt(ARENA.left, 0)[0], pt(ARENA.right, 0)[0]
        tag.left = max(left + int(4 * s), min(tag.left, right - int(4 * s) - tag.width))
        plate = tag.inflate(int(8 * s), int(2 * s))
        pygame.draw.rect(screen, CARD_WHITE, plate, border_radius=max(2, int(6 * s)))
        screen.blit(name, tag)

    def _render_crash(self, screen, snake: Snake, s, pt) -> None:
        cx, cy = self._cell_center(*snake.crash_cell, pt)
        progress = (self.elapsed - snake.eliminated_at) / CRASH_ANIMATION
        if progress >= 1.0:  # queda una marca donde chocó
            arm = int(7 * s)
            for side in (-1, 1):
                pygame.draw.line(screen, CARD_WHITE, (cx - arm, cy - arm * side),
                                 (cx + arm, cy + arm * side), max(2, int(3 * s)))
            return
        inner, outer = (8 + 14 * progress) * s, (16 + 30 * progress) * s
        for i in range(8):
            angle = i * math.pi / 4
            cos, sin = math.cos(angle), math.sin(angle)
            pygame.draw.line(screen, ACCENT_YELLOW if i % 2 else ACCENT_CORAL,
                             (cx + cos * inner, cy + sin * inner),
                             (cx + cos * outer, cy + sin * outer), max(3, int(5 * s)))

    def _render_hud(self, screen, s, now) -> None:
        width = screen.get_width()
        snakes = list(self.snakes.values())
        count = max(1, len(snakes))
        gap = int(10 * s)
        card_w = min(int(200 * s), (width - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(72 * s)
        x = (width - (card_w * count + gap * (count - 1))) // 2
        for snake in snakes:
            card = pygame.Rect(x, int(14 * s), card_w, card_h)
            x += card_w + gap
            self._render_card(screen, snake, card, s, now)
            if not snake.alive:
                continue
            text_x = card.x + int(46 * s)
            text_w = card.right - text_x - int(8 * s)
            # Recargas del turbo (A) y del salto (B).
            for row, (ready_at, cooldown) in enumerate((
                (snake.turbo_ready_at, TURBO_COOLDOWN),
                (snake.jump_ready_at, JUMP_COOLDOWN),
            )):
                top = card.y + int((36 + 16 * row) * s)
                bar = pygame.Rect(text_x + int(14 * s), top, text_w - int(14 * s),
                                  max(5, int(10 * s)))
                charge = 1.0 - min(1.0, max(0.0, ready_at - self.elapsed) / cooldown)
                fill = bar.copy()
                fill.width = int(bar.width * charge)
                pygame.draw.rect(screen, GREY, bar)
                pygame.draw.rect(screen, ACCENT_MINT if charge >= 1.0 else ACCENT_YELLOW, fill)
                pygame.draw.rect(screen, INK_DARK, bar, max(1, int(2 * s)))

    def _render_card(self, screen, snake: Snake, card: pygame.Rect, s, now) -> None:
        """Tarjeta de un jugador sin las barras de recarga: nombre, avatar y letras."""
        alive = snake.alive
        player = snake.player
        if not self.scene_cache_enabled or player.shape in ("star", "drop") or s < SPRITE_MIN_SCALE:
            # Estrellas y gotas truncan vértices decimales y, a escalas pequeñas, el avatar (de radio
            # mínimo 10) se sale de la tarjeta: se dibujan en su sitio.
            self._draw_card(screen, snake, card, s, now)
            return
        key = ("card", card.size, s, alive, player.name[:9], player.color, player.shape,
               (now % 3.6) > 3.45)
        sprite = self._sprites.get(key)
        if sprite is None:
            shadow = max(2, int(3 * s))
            sprite = pygame.Surface((card.w + shadow, card.h + shadow), pygame.SRCALPHA)
            self._draw_card(sprite, snake, pygame.Rect(0, 0, card.w, card.h), s, now)
            self._store_sprite(key, sprite)
        screen.blit(sprite, card.topleft)

    def _draw_card(self, screen, snake: Snake, card: pygame.Rect, s, now) -> None:
        _draw_shadow_card(screen, card, fill=CARD_WHITE if snake.alive else DOT_CREAM,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))
        draw_cute_avatar(screen, (card.x + int(24 * s), card.centery), int(15 * s),
                         color_hex=snake.player.color if snake.alive else "#8D99AE",
                         shape=snake.player.shape, is_pinging=False, t=now)
        text_x = card.x + int(46 * s)
        text_w = card.right - text_x - int(8 * s)
        name = self._font(int(13 * s)).render(snake.player.name[:9], True, INK_DARK)
        screen.blit(name, (text_x, card.y + int(9 * s)),
                    pygame.Rect(0, 0, text_w, name.get_height()))
        if not snake.alive:
            out = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
            screen.blit(out, (text_x, card.y + int(40 * s)))
            return
        for row, letter in enumerate("AB"):
            top = card.y + int((36 + 16 * row) * s)
            label = self._font(int(8 * s)).render(letter, True, INK_DARK)
            screen.blit(label, label.get_rect(midleft=(text_x, top + int(5 * s))))

    def _store_sprite(self, key: tuple, sprite: pygame.Surface) -> None:
        if len(self._sprites) >= 96:  # acotada: los carteles de segundos van cambiando
            self._sprites.clear()
        self._sprites[key] = sprite

    def _render_sidebar(self, screen, s, pt) -> None:
        """Datos y botones en los márgenes, para no tapar la rejilla."""
        def pill(text: str, center: tuple[int, int], size: int, fill) -> None:
            font = self._font(int(size * s))
            if not self.scene_cache_enabled:
                surf = font.render(text, True, INK_DARK)
                box = surf.get_rect(center=center).inflate(int(14 * s), int(12 * s))
                _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                                  shadow_offset=max(2, int(3 * s)),
                                  border_width=max(2, int(3 * s)))
                screen.blit(surf, surf.get_rect(center=center))
                return
            key = ("pill", text, int(size * s), s, fill)
            cached = self._sprites.get(key)
            if cached is None:
                surf = font.render(text, True, INK_DARK)
                shadow = max(2, int(3 * s))
                box = surf.get_rect().inflate(int(14 * s), int(12 * s))
                sprite = pygame.Surface((box.w + shadow, box.h + shadow), pygame.SRCALPHA)
                _draw_shadow_card(sprite, pygame.Rect(0, 0, box.w, box.h), fill=fill,
                                  radius=int(12 * s), shadow_offset=shadow,
                                  border_width=max(2, int(3 * s)))
                sprite.blit(surf, (int(14 * s) // 2, int(12 * s) // 2))
                cached = (sprite, surf.get_size())
                self._store_sprite(key, cached)
            sprite, size_ = cached
            text_rect = pygame.Rect((0, 0), size_)
            text_rect.center = center
            screen.blit(sprite, text_rect.inflate(int(14 * s), int(12 * s)).topleft)

        pill(f"Quedan {len(self._alive())}", pt(62, 140), 15, CARD_WHITE)
        pill(f"{int(self.elapsed)} s", pt(62, 188), 20, CARD_WHITE)
        if self.elapsed >= SPEEDUP_START:
            pill("¡Más rápido!", pt(62, 236), 13, ACCENT_CORAL)
        pill("[A] Turbo", pt(1218, 140), 14, CARD_WHITE)
        pill("[B] Salto", pt(1218, 188), 14, CARD_WHITE)
