from __future__ import annotations

from dataclasses import dataclass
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
from src.minigames.disk_shooter import _avatar_half, _avatar_translation_safe
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
CELL: int = 32
COLS: int = 32
ROWS: int = 18
ARENA = pygame.Rect(128, 108, COLS * CELL, ROWS * CELL)

PLAYER_RADIUS: float = 22.0
MOVE_SPEED: float = 220.0
SPRINT_FACTOR: float = 2.0
SPRINT_TIME: float = 1.5
SPRINT_COOLDOWN: float = 5.0
BOMB_RADIUS: float = 3.0 * CELL
BOMB_COOLDOWN: float = 6.0
BOMB_ANIMATION: float = 0.35
MATCH_DURATION: float = 60.0
LAST_SECONDS: float = 10.0

BOMB_HAPTIC: list[int] = [80]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
DIRECTIONS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}

FLOOR_COLOR = (236, 230, 214)
FLOOR_EDGE_COLOR = (214, 206, 186)

PAINT_FLOOR_INFO = MinigameInfo(
    id="paint_floor",
    title="¡Pintar el Suelo!",
    subtitle="¡Que se vea tu color!",
    instructions="Pinta con tu color las celdas que pisas, aunque sean de otro. [A] lanza una bomba de pintura y [B] hace un sprint. ¡Gana quien más pinte!",
    controls_hint="Cruceta: Moverse | [A]: Bomba | [B]: Sprint",
    duration=5.0,
)


@dataclass
class Painter:
    player: Player
    x: float
    y: float
    direction: str = "none"
    bomb_ready_at: float = 0.0
    bomb_at: tuple[float, float, float] | None = None  # x, y, instante (para la onda)
    sprint_until: float = 0.0
    sprint_ready_at: float = 0.0
    connected: bool = True


def cell_center(cell: tuple[int, int]) -> tuple[float, float]:
    return ARENA.left + (cell[0] + 0.5) * CELL, ARENA.top + (cell[1] + 0.5) * CELL


def _cell_range(low: float, high: float, origin: int, count: int) -> range:
    first = max(int((low - origin) // CELL), 0)
    last = min(int((high - origin) // CELL), count - 1)
    return range(first, last + 1)


def touched_cells(x: float, y: float, radius: float) -> list[tuple[int, int]]:
    """Celdas que pisa un círculo, no solo la de su centro."""
    cells = []
    for row in _cell_range(y - radius, y + radius, ARENA.top, ROWS):
        top = ARENA.top + row * CELL
        dy = y - min(max(y, top), top + CELL)
        for col in _cell_range(x - radius, x + radius, ARENA.left, COLS):
            left = ARENA.left + col * CELL
            dx = x - min(max(x, left), left + CELL)
            if dx * dx + dy * dy < radius * radius:
                cells.append((col, row))
    return cells


def _paint_color(hex_color: str) -> tuple[int, int, int]:
    """El color del jugador algo aclarado, para que su avatar destaque encima."""
    return tuple(int(c + (255 - c) * 0.2) for c in hex_to_rgb(hex_color))


class PaintFloorMinigame(BaseMinigame):
    """Carrera de áreas: gana quien tiene más suelo de su color al acabar el tiempo."""

    def __init__(
        self,
        info: MinigameInfo = PAINT_FLOOR_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        # False: dibujo original (fondo y suelo por separado en cada fotograma); sirve de
        # referencia en las pruebas de equivalencia píxel a píxel.
        self.scene_cache_enabled = True
        self._fonts: dict[int, pygame.font.Font] = {}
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
            self.owner: list[list[str | None]] = [[None] * COLS for _ in range(ROWS)]
            self.counts: dict[str, int] = {p.id: 0 for p in self.players}
            self._colors = {p.id: _paint_color(p.color) for p in self.players}
            self._haptics: list[tuple[str, list[int]]] = []
            # Caché de dibujo: fondo fijo, suelo pintado y textos ya renderizados.
            self._backdrop: pygame.Surface | None = None
            self._floor: pygame.Surface | None = None
            self._dirty: set[tuple[int, int]] = set()
            self._cards_state: tuple | None = None
            self._texts: dict[tuple, pygame.Surface] = {}
            self._avatars: dict[tuple, pygame.Surface | None] = {}
            self.painters: dict[str, Painter] = {}
            for i, player in enumerate(self.players):
                angle = math.pi + 2.0 * math.pi * i / len(self.players)
                self.painters[player.id] = Painter(
                    player,
                    ARENA.centerx + 340 * math.cos(angle),
                    ARENA.centery + 200 * math.sin(angle),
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
            painter = self.painters.get(player.id)
            if painter is None or not painter.connected or self.is_finished():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTIONS:
                    return False
                painter.direction = target
                return True
            if action in ("press", "button_down", "button"):
                if button == "a":
                    return self._bomb(painter)
                if button == "b":
                    return self._sprint(painter)
            return False

    def _bomb(self, painter: Painter) -> bool:
        if self.elapsed < painter.bomb_ready_at:
            return False
        painter.bomb_ready_at = self.elapsed + BOMB_COOLDOWN
        painter.bomb_at = (painter.x, painter.y, self.elapsed)
        for row in _cell_range(painter.y - BOMB_RADIUS, painter.y + BOMB_RADIUS, ARENA.top, ROWS):
            for col in _cell_range(painter.x - BOMB_RADIUS, painter.x + BOMB_RADIUS,
                                   ARENA.left, COLS):
                cx, cy = cell_center((col, row))
                if math.hypot(cx - painter.x, cy - painter.y) <= BOMB_RADIUS:
                    self._set_owner(col, row, painter.player.id)
        self._haptics.append((painter.player.id, list(BOMB_HAPTIC)))
        self.sound_engine.play("explosion", 0.4)
        return True

    def _sprint(self, painter: Painter) -> bool:
        if self.elapsed < painter.sprint_ready_at:
            return False
        painter.sprint_until = self.elapsed + SPRINT_TIME
        painter.sprint_ready_at = self.elapsed + SPRINT_COOLDOWN
        self.sound_engine.play("jump")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            painter = self.painters.get(player_id)
            if painter is not None:
                painter.connected = False

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    # ------------------------------------------------------------------ simulación

    def sprinting(self, painter: Painter) -> bool:
        return self.elapsed < painter.sprint_until

    def _connected(self) -> list[Painter]:
        return [p for p in self.painters.values() if p.connected]

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt
            self._move(dt)
            self._paint()

    def _move(self, dt: float) -> None:
        r = PLAYER_RADIUS
        for painter in self._connected():
            dx, dy = DIRECTIONS[painter.direction]
            speed = MOVE_SPEED * (SPRINT_FACTOR if self.sprinting(painter) else 1.0)
            painter.x = min(max(painter.x + dx * speed * dt, ARENA.left + r), ARENA.right - r)
            painter.y = min(max(painter.y + dy * speed * dt, ARENA.top + r), ARENA.bottom - r)

    def _paint(self) -> None:
        """
        Sin colisiones, dos pueden pisar la misma celda: es del más cercano a su
        centro (y si empatan, de quien ya la tenía), no del último en la lista.
        """
        claims: dict[tuple[int, int], tuple[tuple[float, bool], str]] = {}
        for painter in self._connected():
            player_id = painter.player.id
            for col, row in touched_cells(painter.x, painter.y, PLAYER_RADIUS):
                cx, cy = cell_center((col, row))
                key = (math.hypot(cx - painter.x, cy - painter.y),
                       self.owner[row][col] != player_id)
                if (col, row) not in claims or key < claims[(col, row)][0]:
                    claims[(col, row)] = (key, player_id)
        for (col, row), (_, player_id) in claims.items():
            self._set_owner(col, row, player_id)

    def _set_owner(self, col: int, row: int, player_id: str) -> None:
        previous = self.owner[row][col]
        if previous == player_id:
            return
        if previous is not None:
            self.counts[previous] -= 1
        self.owner[row][col] = player_id
        self.counts[player_id] += 1
        self._dirty.add((col, row))

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self.elapsed >= MATCH_DURATION or not self._connected()

    def get_scores(self) -> list[PlayerScore]:
        """Por celdas pintadas; los desconectados quedan los últimos y sin puntos."""
        with self._lock:
            def key(p: Painter) -> tuple[bool, int]:
                return p.connected, self.counts[p.player.id] if p.connected else 0

            ordered = sorted(self.painters.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, painter in enumerate(ordered):
                if i > 0 and key(painter) < key(ordered[i - 1]):
                    rank = i + 1
                points = 0
                if painter.connected and rank <= len(TIERED_BASE_SCORES):
                    points = TIERED_BASE_SCORES[rank - 1]
                scores.append(PlayerScore(player=painter.player, round_score=points,
                                          total_score=points, rank=rank))
            return scores

    def percentage(self, player_id: str) -> float:
        return 100.0 * self.counts[player_id] / (COLS * ROWS)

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

    def _text(self, text: str, size: int, color=INK_DARK) -> pygame.Surface:
        key = (text, size, color)
        if key not in self._texts:
            self._texts[key] = self._font(size).render(text, True, color)
        return self._texts[key]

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
            if self._backdrop is None or self._backdrop.get_size() != (w, h):
                self._build_cache(screen, s, pt, frame)
            for cell in self._dirty:
                self._draw_cell(cell, s, pt, frame.topleft)
            self._dirty.clear()

            if self.scene_cache_enabled:
                self._refresh_cards(s)
            screen.blit(self._backdrop, (0, 0))
            if self._floor is not self._backdrop:
                screen.blit(self._floor, frame)

            screen.set_clip(frame)
            for painter in self._connected():
                self._render_blast(screen, painter, s, pt)
                self._render_sprint(screen, painter, s, pt)
            screen.set_clip(None)
            for painter in sorted(self._connected(), key=lambda p: p.y):
                self._render_painter(screen, painter, s, pt, now)
            self._render_hud(screen, s, now)
            self._render_sidebar(screen, s, pt)

    def _build_cache(self, screen, s, pt, frame: pygame.Rect) -> None:
        w, h = screen.get_size()
        self._texts.clear()
        self._avatars.clear()
        self._backdrop = pygame.Surface((w, h), 0, screen)
        _draw_neobrutalist_background(self._backdrop, w, h)
        _draw_shadow_card(self._backdrop, frame.inflate(int(12 * s), int(12 * s)), fill=INK_DARK,
                          radius=int(10 * s), shadow_offset=int(8 * s),
                          border_width=max(3, int(5 * s)))
        if self.scene_cache_enabled:
            # Una sola capa: el suelo se pinta directamente sobre el fondo (nada se dibuja
            # entre los dos), así que cada fotograma solo copia una superficie.
            self._floor = self._backdrop
            self._floor_origin = frame.topleft
        else:
            self._floor = pygame.Surface(frame.size, 0, screen)
            self._floor_origin = (0, 0)
        for row in range(ROWS):
            for col in range(COLS):
                self._draw_cell((col, row), s, pt, frame.topleft)
        self._dirty.clear()
        self._cards_state = None

    def _draw_cell(self, cell, s, pt, origin) -> None:
        col, row = cell
        x, y = ARENA.left + col * CELL, ARENA.top + row * CELL
        left, top = pt(x, y)
        right, bottom = pt(x + CELL, y + CELL)
        ox, oy = self._floor_origin
        box = pygame.Rect(left - origin[0] + ox, top - origin[1] + oy, right - left, bottom - top)
        owner = self.owner[row][col]
        if owner is None:
            self._floor.fill(FLOOR_EDGE_COLOR, box)
            gap = max(1, int(s))
            self._floor.fill(FLOOR_COLOR, box.inflate(-2 * gap, -2 * gap))
        else:
            self._floor.fill(self._colors[owner], box)

    def _render_blast(self, screen, painter: Painter, s, pt) -> None:
        if painter.bomb_at is None:
            return
        x, y, at = painter.bomb_at
        progress = (self.elapsed - at) / BOMB_ANIMATION
        if progress >= 1.0:
            return
        radius = max(1, int(BOMB_RADIUS * (0.4 + 0.6 * progress) * s))
        pygame.draw.circle(screen, CARD_WHITE, pt(x, y), radius,
                           max(1, int(12 * (1.0 - progress) * s)))

    def _render_sprint(self, screen, painter: Painter, s, pt) -> None:
        cx, cy = pt(painter.x, painter.y)
        size = int(PLAYER_RADIUS * s)
        if self.sprinting(painter) and painter.direction != "none":
            dx, dy = DIRECTIONS[painter.direction]
            for side in (-1, 0, 1):
                start = (cx - dx * size * 1.5 + dy * side * size * 0.7,
                         cy - dy * size * 1.5 + dx * side * size * 0.7)
                end = (start[0] - dx * size, start[1] - dy * size)
                pygame.draw.line(screen, INK_DARK, start, end, max(2, int(4 * s)))

    def _avatar(self, screen, center, radius: int, color_hex: str, shape: str, now: float,
                ring: int = 0, ring_width: int = 0) -> None:
        """
        El avatar (con su aro blanco si ring > 0) como sprite: solo cambia con el color, la forma,
        el tamaño y el parpadeo. Se pega solo si cabe entero en la pantalla (pygame recorta
        distinto lo que se sale) y si el avatar se dibuja igual en cualquier posición; si no, a mano.
        """
        cx, cy = center
        blinking = (now % 3.6) > 3.45
        sprite = None
        if self.scene_cache_enabled and _avatar_translation_safe(shape, radius):
            key = (color_hex, shape, radius, blinking, ring, ring_width)
            if key not in self._avatars:
                if len(self._avatars) >= 96:
                    self._avatars.clear()
                half = max(_avatar_half(radius), ring + 2)
                canvas = pygame.Surface((2 * half + 1, 2 * half + 1), pygame.SRCALPHA)
                self._draw_avatar(canvas, (half, half), radius, color_hex, shape,
                                  3.5 if blinking else 0.0, ring, ring_width)
                if pygame.display.get_surface() is not None:
                    canvas = canvas.convert_alpha()
                self._avatars[key] = canvas
            sprite = self._avatars[key]
        if sprite is not None:
            half = sprite.get_width() // 2
            at = pygame.Rect(cx - half, cy - half, *sprite.get_size())
            if screen.get_rect().contains(at):
                screen.blit(sprite, at)
                return
        self._draw_avatar(screen, center, radius, color_hex, shape, now, ring, ring_width)

    @staticmethod
    def _draw_avatar(surface, center, radius, color_hex, shape, now, ring, ring_width) -> None:
        if ring:
            pygame.draw.circle(surface, CARD_WHITE, center, ring)
            pygame.draw.circle(surface, INK_DARK, center, ring, ring_width)
        draw_cute_avatar(surface, center, radius, color_hex=color_hex, shape=shape,
                         is_pinging=False, t=now)

    def _render_painter(self, screen, painter: Painter, s, pt, now) -> None:
        cx, cy = pt(painter.x, painter.y)
        player = painter.player
        size = int(PLAYER_RADIUS * s)
        # Aro blanco: el avatar no se pierde sobre su propia pintura.
        self._avatar(screen, (cx, cy), size, player.color, player.shape, now,
                     int(size * 1.3), max(1, int(2 * s)))

        name = self._text(player.name[:10], int(12 * s))
        tag = name.get_rect(midbottom=(cx, cy - int(size * 1.3) - int(2 * s)))
        if tag.top < pt(0, ARENA.top)[1]:  # pegado al borde de arriba, el nombre va debajo
            tag.top = cy + int(size * 1.3) + int(2 * s)
        pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)),
                         border_radius=max(2, int(6 * s)))
        screen.blit(name, tag)

    def _hud_cards(self, w: int, s: float):
        """Cada jugador con el rectángulo de su tarjeta del marcador."""
        painters = list(self.painters.values())
        count = max(1, len(painters))
        gap = int(10 * s)
        card_w = min(int(200 * s), (w - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(72 * s)
        x = (w - (card_w * count + gap * (count - 1))) // 2
        for painter in painters:
            yield painter, pygame.Rect(x, int(14 * s), card_w, card_h)
            x += card_w + gap

    def _draw_card(self, surface, painter: Painter, card: pygame.Rect, s) -> None:
        _draw_shadow_card(surface, card, fill=CARD_WHITE if painter.connected else DOT_CREAM,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))

    def _refresh_cards(self, s) -> None:
        """Las tarjetas (nunca las tocan jugadores ni efectos) viven en la capa de escena."""
        state = tuple(p.connected for p in self.painters.values())
        if state != self._cards_state:
            for painter, card in self._hud_cards(self._backdrop.get_width(), s):
                self._draw_card(self._backdrop, painter, card, s)
            self._cards_state = state

    def _render_hud(self, screen, s, now) -> None:
        baked = self.scene_cache_enabled
        for painter, card in self._hud_cards(screen.get_width(), s):
            player = painter.player
            if not baked:
                self._draw_card(screen, painter, card, s)
            self._avatar(screen, (card.x + int(24 * s), card.y + int(28 * s)), int(15 * s),
                         player.color if painter.connected else "#8D99AE", player.shape, now)
            text_x = card.x + int(46 * s)
            text_w = card.right - text_x - int(8 * s)
            name = self._text(player.name[:9], int(13 * s))
            screen.blit(name, (text_x, card.y + int(8 * s)),
                        pygame.Rect(0, 0, text_w, name.get_height()))
            percent = self._text(f"{self.percentage(player.id):.1f}%", int(22 * s))
            screen.blit(percent, (text_x, card.y + int(27 * s)))
            if not painter.connected:
                screen.blit(self._text("FUERA", int(12 * s), ACCENT_CORAL),
                            (text_x, card.y + int(52 * s)))
                continue
            # Recargas de la bomba [A] y del sprint [B].
            half = (card.width - int(22 * s)) // 2
            for i, (label, ready_at, cooldown) in enumerate((
                ("A", painter.bomb_ready_at, BOMB_COOLDOWN),
                ("B", painter.sprint_ready_at, SPRINT_COOLDOWN),
            )):
                left = card.x + int(8 * s) + i * (half + int(6 * s))
                letter = self._text(label, int(10 * s))
                screen.blit(letter, (left, card.y + int(55 * s)))
                bar = pygame.Rect(left + int(12 * s), card.y + int(55 * s),
                                  half - int(12 * s), max(5, int(10 * s)))
                charge = 1.0 - min(1.0, max(0.0, ready_at - self.elapsed) / cooldown)
                fill = bar.copy()
                fill.width = int(bar.width * charge)
                pygame.draw.rect(screen, ACCENT_MINT if charge >= 1.0 else ACCENT_YELLOW, fill)
                pygame.draw.rect(screen, INK_DARK, bar, max(1, int(2 * s)))

    def _render_sidebar(self, screen, s, pt) -> None:
        """Cronómetro y botones en los márgenes, para no tapar el suelo."""
        def pill(text: str, center: tuple[int, int], size: int, fill) -> None:
            surf = self._text(text, int(size * s))
            box = surf.get_rect(center=center).inflate(int(18 * s), int(12 * s))
            _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                              shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
            screen.blit(surf, surf.get_rect(center=center))

        remaining = max(0, math.ceil(MATCH_DURATION - self.elapsed))
        pill(f"{remaining} s", pt(62, 140), 24,
             ACCENT_CORAL if remaining <= LAST_SECONDS else CARD_WHITE)
        pill("[A] Bomba", pt(1218, 140), 14, CARD_WHITE)
        pill("[B] Sprint", pt(1218, 184), 14, CARD_WHITE)
