from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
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
    draw_cute_avatar,
    hex_to_rgb,
)
from src.minigames.base import BaseMinigame
from src.minigames.collisions import BumpTracker, push_apart
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
TILE: int = 64
COLS: int = 16
ROWS: int = 9
ARENA = pygame.Rect(128, 108, COLS * TILE, ROWS * TILE)

PLAYER_RADIUS: float = 22.0
MOVE_SPEED: float = 200.0
CRACK_TIME: float = 0.8
JUMP_TIME: float = 0.45
JUMP_COOLDOWN: float = 2.0
JUMP_HEIGHT: float = 34.0
# Al empezar nada se agrieta: da tiempo a encontrarse en el mapa.
GRACE_TIME: float = 1.5
COLLAPSE_START: float = 30.0
COLLAPSE_INTERVAL: float = 0.25
MATCH_DURATION: float = 60.0
# La partida espera a que se vea caer al último.
FALL_ANIMATION: float = 0.7
TILE_DROP_ANIMATION: float = 0.35

FALL_HAPTIC: list[int] = [600]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
DIRECTIONS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}

VOID_COLOR = (38, 40, 66)
TILE_COLOR = (236, 230, 214)
TILE_ALT_COLOR = (226, 219, 200)
TILE_DANGER_COLOR = (255, 150, 130)
TILE_EDGE_COLOR = (168, 158, 135)

SINKING_FLOOR_INFO = MinigameInfo(
    id="sinking_floor",
    title="¡Suelo que se Hunde!",
    subtitle="¡No te quedes quieto!",
    instructions="Las baldosas que pisas se hunden. Muévete, salta agujeros con [A] y empuja a los demás. ¡Gana el último en pie!",
    controls_hint="Cruceta: Moverse | [A]: Salto",
    duration=5.0,
)


class TileState(Enum):
    INTACT = "intact"
    CRACKED = "cracked"
    FALLEN = "fallen"


@dataclass
class Tile:
    state: TileState = TileState.INTACT
    time_left: float = CRACK_TIME
    fallen_at: float = 0.0

    def crack(self) -> None:
        if self.state is TileState.INTACT:
            self.state = TileState.CRACKED
            self.time_left = CRACK_TIME


@dataclass
class Walker:
    player: Player
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    direction: str = "none"
    airborne_until: float = 0.0
    jump_ready_at: float = 0.0
    eliminated_at: float | None = None
    fell: bool = False  # False si salió por desconexión

    @property
    def alive(self) -> bool:
        return self.eliminated_at is None


def tile_at(x: float, y: float) -> tuple[int, int]:
    col = min(max(int((x - ARENA.left) // TILE), 0), COLS - 1)
    row = min(max(int((y - ARENA.top) // TILE), 0), ROWS - 1)
    return col, row


def tile_center(cell: tuple[int, int]) -> tuple[float, float]:
    return ARENA.left + (cell[0] + 0.5) * TILE, ARENA.top + (cell[1] + 0.5) * TILE


def _ring(cell: tuple[int, int]) -> int:
    """Distancia en baldosas hasta el borde."""
    col, row = cell
    return min(col, row, COLS - 1 - col, ROWS - 1 - row)


class SinkingFloorMinigame(BaseMinigame):
    """El suelo se hunde bajo los pies: gana el último que queda en pie."""

    def __init__(
        self,
        info: MinigameInfo = SINKING_FLOOR_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Capas ya dibujadas (ver render). Se pueden apagar para compararlas píxel a píxel
        # con el dibujado completo (tests/test_sinking_floor_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._void_layer: tuple[tuple[int, int], pygame.Surface] | None = None
        # Suelo con todas las baldosas intactas, al que se le recortan las ya caídas.
        self._floor_layer: pygame.Surface | None = None
        self._floor_key: tuple | None = None
        self._carved: set[tuple[int, int]] = set()
        self._sprites: dict[tuple, tuple[pygame.Surface, tuple[int, int]]] = {}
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
            self.tiles: dict[tuple[int, int], Tile] = {
                (c, r): Tile() for c in range(COLS) for r in range(ROWS)
            }
            self._finish_at = 0.0
            self._collapse_at = COLLAPSE_START
            self._bumps = BumpTracker()
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self.walkers: dict[str, Walker] = {}
            for i, player in enumerate(self.players):
                # Repartidos en óvalo, cada uno en el centro de una baldosa.
                angle = math.pi + 2.0 * math.pi * i / len(self.players)
                cell = tile_at(ARENA.centerx + 320 * math.cos(angle),
                               ARENA.centery + 180 * math.sin(angle))
                self.walkers[player.id] = Walker(player, *tile_center(cell))

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            walker = self.walkers.get(player.id)
            if walker is None or not walker.alive or self.is_finished():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTIONS:
                    return False
                walker.direction = target
                return True
            if button == "a" and action in ("press", "button_down", "button"):
                return self._jump(walker)
            return False

    def _jump(self, walker: Walker) -> bool:
        if self.elapsed < walker.jump_ready_at:
            return False
        walker.airborne_until = self.elapsed + JUMP_TIME
        walker.jump_ready_at = self.elapsed + JUMP_COOLDOWN
        dx, dy = DIRECTIONS[walker.direction]
        walker.vx, walker.vy = dx * MOVE_SPEED, dy * MOVE_SPEED
        self.sound_engine.play("jump")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            walker = self.walkers.get(player_id)
            if walker is not None and walker.alive:
                walker.eliminated_at = self.elapsed

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    # ------------------------------------------------------------------ física

    def airborne(self, walker: Walker) -> bool:
        return self.elapsed < walker.airborne_until

    def _alive(self) -> list[Walker]:
        return [w for w in self.walkers.values() if w.alive]

    def _decided(self) -> bool:
        return len(self._alive()) <= (1 if len(self.walkers) >= 2 else 0)

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt
            if self._decided():
                return  # solo queda la animación: el ganador ya no puede caer
            self._move(dt)
            self._advance_tiles(dt)
            self._collapse()
            self._step_on_tiles()
            self._check_falls()

    def _move(self, dt: float) -> None:
        walkers = self._alive()
        for walker in walkers:
            dx, dy = DIRECTIONS[walker.direction]
            # En el aire se conserva el impulso aunque se suelte la cruceta.
            if not self.airborne(walker) or walker.direction != "none":
                walker.vx, walker.vy = dx * MOVE_SPEED, dy * MOVE_SPEED
            walker.x += walker.vx * dt
            walker.y += walker.vy * dt
            self._clamp(walker)
        # Quien está saltando pasa por encima de los demás.
        grounded = [w for w in walkers if not self.airborne(w)]
        for _ in range(4):
            for i, a in enumerate(grounded):
                for b in grounded[i + 1:]:
                    distance = push_apart(a, b, 2 * PLAYER_RADIUS, MOVE_SPEED * dt)
                    a_id, b_id = a.player.id, b.player.id
                    if self._bumps.update(a_id, b_id, distance, 2 * PLAYER_RADIUS, self.elapsed):
                        self._sounds.append((a_id, "bump"))
                        self._sounds.append((b_id, "bump"))
            for walker in grounded:
                self._clamp(walker)

    @staticmethod
    def _clamp(walker: Walker) -> None:
        r = PLAYER_RADIUS
        walker.x = min(max(walker.x, ARENA.left + r), ARENA.right - r)
        walker.y = min(max(walker.y, ARENA.top + r), ARENA.bottom - r)

    def _advance_tiles(self, dt: float) -> None:
        for tile in self.tiles.values():
            if tile.state is TileState.CRACKED:
                tile.time_left -= dt
                if tile.time_left <= 1e-9:
                    tile.state = TileState.FALLEN
                    tile.fallen_at = self.elapsed

    def _collapse(self) -> None:
        """Pasado un tiempo, el suelo se rompe solo desde los bordes hacia dentro."""
        while self.elapsed >= self._collapse_at:
            self._collapse_at += COLLAPSE_INTERVAL
            intact = [c for c, t in self.tiles.items() if t.state is TileState.INTACT]
            if not intact:
                return
            outer = min(_ring(c) for c in intact)
            self.tiles[random.choice([c for c in intact if _ring(c) == outer])].crack()

    def _step_on_tiles(self) -> None:
        if self.elapsed < GRACE_TIME:
            return
        for walker in self._alive():
            if not self.airborne(walker):
                self.tiles[tile_at(walker.x, walker.y)].crack()

    def _check_falls(self) -> None:
        for walker in self._alive():
            if self.airborne(walker):
                continue
            if self.tiles[tile_at(walker.x, walker.y)].state is TileState.FALLEN:
                walker.eliminated_at = self.elapsed
                walker.fell = True
                walker.direction = "none"
                self._finish_at = self.elapsed + FALL_ANIMATION
                self._haptics.append((walker.player.id, list(FALL_HAPTIC)))
                self._sounds.append((walker.player.id, "hit"))
                self.sound_engine.play("hit")

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            if self.elapsed >= MATCH_DURATION:
                return True
            return self._decided() and self.elapsed >= self._finish_at

    def get_scores(self) -> list[PlayerScore]:
        """Los supervivientes empatan primeros; el resto, por orden de caída."""
        with self._lock:

            def key(w: Walker) -> float:
                return math.inf if w.alive else w.eliminated_at

            ordered = sorted(self.walkers.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, walker in enumerate(ordered):
                if i > 0 and key(walker) < key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=walker.player, round_score=points,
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

            if not self.scene_cache_enabled:
                self._draw_void(screen, w, h, s, pt)
            if self.scene_cache_enabled:
                self._render_tiles_cached(screen, w, h, s, pt)
            else:
                self._render_tiles(screen, s, pt)
            # Primero los que caen, luego en el suelo y por último los que saltan.
            for walker in sorted(self.walkers.values(),
                                 key=lambda wk: (wk.alive, wk.alive and self.airborne(wk), wk.y)):
                self._render_walker(screen, walker, s, pt, now)
            self._render_hud(screen, s, now)
            self._render_sidebar(screen, s, pt)

    @staticmethod
    def _draw_void(screen: pygame.Surface, w: int, h: int, s: float, pt) -> None:
        """Fondo y marco del tablero: lo que hay debajo de las baldosas."""
        _draw_neobrutalist_background(screen, w, h)
        frame = pygame.Rect(pt(*ARENA.topleft), (int(ARENA.width * s), int(ARENA.height * s)))
        _draw_shadow_card(screen, frame.inflate(int(12 * s), int(12 * s)), fill=VOID_COLOR,
                          radius=int(10 * s), shadow_offset=int(8 * s),
                          border_width=max(3, int(5 * s)))

    def _void(self, w: int, h: int, s: float, pt) -> pygame.Surface:
        """
        El fondo de puntos (727 círculos) y el marco no cambian nunca durante la partida: se
        dibujan una vez por tamaño de pantalla. Dibujarlos cada fotograma cuesta ~20 ms en la
        Raspberry Pi 3B+ y copiarlos ya hechos, ~7 ms.
        """
        if self._void_layer is None or self._void_layer[0] != (w, h):
            layer = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                layer = layer.convert()
            self._draw_void(layer, w, h, s, pt)
            self._void_layer = ((w, h), layer)
        return self._void_layer[1]

    @staticmethod
    def _cell_rect(c: int, r: int, s: float, pt) -> pygame.Rect:
        x, y = ARENA.left + c * TILE, ARENA.top + r * TILE
        left, top = pt(x, y)
        right, bottom = pt(x + TILE, y + TILE)
        return pygame.Rect(left, top, right - left, bottom - top)

    def _drop_progress(self, tile: Tile) -> float:
        return (self.elapsed - tile.fallen_at) / TILE_DROP_ANIMATION

    def _render_tiles(self, screen, s, pt) -> None:
        for (c, r), tile in self.tiles.items():
            self._render_tile(screen, c, r, tile, s, pt)

    def _render_tile(self, screen, c: int, r: int, tile: Tile, s, pt) -> None:
        box = self._cell_rect(c, r, s, pt).inflate(-max(2, int(4 * s)), -max(2, int(4 * s)))
        color = TILE_COLOR if (c + r) % 2 == 0 else TILE_ALT_COLOR
        radius = max(2, int(8 * s))

        if tile.state is TileState.FALLEN:
            drop = self._drop_progress(tile)
            if drop < 1.0:  # la baldosa se encoge mientras cae
                small = box.inflate(-int(box.width * drop), -int(box.height * drop))
                shade = tuple(int(a + (b - a) * drop) for a, b in zip(TILE_DANGER_COLOR, VOID_COLOR))
                pygame.draw.rect(screen, shade, small, border_radius=radius)
            return

        damage = 0.0
        if tile.state is TileState.CRACKED:
            damage = min(1.0, max(0.0, 1.0 - tile.time_left / CRACK_TIME))
            color = tuple(int(a + (b - a) * damage) for a, b in zip(color, TILE_DANGER_COLOR))
            if damage > 0.6:  # tiembla justo antes de caer
                box = box.move(int(math.sin(self.elapsed * 70 + c + r) * 2 * s), 0)
        pygame.draw.rect(screen, TILE_EDGE_COLOR, box, border_radius=radius)
        face = box.copy()
        face.height -= max(2, int(6 * s))
        pygame.draw.rect(screen, color, face, border_radius=radius)
        if tile.state is TileState.CRACKED:
            self._render_cracks(screen, face, damage, s)

    def _build_floor(self, w: int, h: int, s: float, pt) -> None:
        """Fondo, marco y las 144 baldosas intactas en una sola superficie."""
        floor = self._void(w, h, s, pt).copy()
        for (c, r), tile in self.tiles.items():
            self._render_tile(floor, c, r, Tile(), s, pt)
        self._floor_layer = floor
        self._floor_key = (w, h, id(self.tiles))
        self._carved = set()

    def _render_tiles_cached(self, screen, w: int, h: int, s: float, pt) -> None:
        """
        Casi todas las baldosas están intactas y no cambian: se dibujan una vez. Cada
        fotograma se copia ese suelo y solo se dibujan las que se agrietan o se caen. Las que
        ya cayeron del todo se recortan del suelo una vez (dejando ver el fondo del marco).
        Dibujar las 288 formas redondeadas cada fotograma cuesta ~25 ms en la Raspberry Pi 3B+.
        """
        if self._floor_key != (w, h, id(self.tiles)):
            self._build_floor(w, h, s, pt)
        for _ in range(2):  # la segunda pasada solo ocurre tras reconstruir el suelo
            dynamic: list[tuple[int, int, Tile]] = []
            stale = False
            for (c, r), tile in self.tiles.items():
                if tile.state is TileState.INTACT:
                    stale = stale or (c, r) in self._carved
                    continue
                if tile.state is TileState.FALLEN and self._drop_progress(tile) >= 1.0:
                    if (c, r) not in self._carved:
                        cell = self._cell_rect(c, r, s, pt)
                        self._floor_layer.blit(self._void(w, h, s, pt), cell, cell)
                        self._carved.add((c, r))
                    continue
                dynamic.append((c, r, tile))
            if not stale:
                break
            self._build_floor(w, h, s, pt)  # una baldosa recortada volvió a estar intacta
        screen.blit(self._floor_layer, (0, 0))
        for c, r, tile in dynamic:
            # El suelo copiado trae la baldosa intacta: se borra donde la dibujada ya no coincide
            # con ella (baldosas que caen y baldosas que tiemblan, que se desplazan).
            if tile.state is TileState.FALLEN or (
                    tile.state is TileState.CRACKED
                    and 1.0 - tile.time_left / CRACK_TIME > 0.6):
                cell = self._cell_rect(c, r, s, pt)
                screen.blit(self._void(w, h, s, pt), cell, cell)
            self._render_tile(screen, c, r, tile, s, pt)

    @staticmethod
    def _render_cracks(screen, face: pygame.Rect, damage: float, s: float) -> None:
        # Tres grietas desde el centro que van apareciendo y alargándose.
        branches = (
            ((0.0, 0.0), (-0.16, -0.20), (-0.42, -0.26), (-0.50, -0.46)),
            ((0.0, 0.0), (0.22, -0.04), (0.28, -0.28), (0.48, -0.34)),
            ((0.0, 0.0), (-0.04, 0.22), (0.18, 0.34), (0.14, 0.50)),
        )
        width = max(2, int(3 * s))
        for i, branch in enumerate(branches):
            progress = min(1.0, max(0.0, damage * 1.8 - i * 0.3 + 0.35))
            segments = math.ceil(progress * (len(branch) - 1))
            if segments < 1:
                continue
            points = [(face.centerx + dx * face.width, face.centery + dy * face.height)
                      for dx, dy in branch[: segments + 1]]
            pygame.draw.lines(screen, INK_DARK, False, points, width)

    def _render_walker(self, screen, walker: Walker, s, pt, now) -> None:
        cx, cy = pt(walker.x, walker.y)
        player = walker.player
        if not walker.alive:
            if not walker.fell:
                return
            progress = (self.elapsed - walker.eliminated_at) / FALL_ANIMATION
            size = int(PLAYER_RADIUS * s * (1.0 - progress))
            if size >= 4:
                draw_cute_avatar(screen, (cx, cy), size, color_hex=player.color,
                                 shape=player.shape, is_pinging=False, t=now)
            return

        lift = 0.0
        if self.airborne(walker):
            progress = 1.0 - (walker.airborne_until - self.elapsed) / JUMP_TIME
            lift = math.sin(math.pi * min(1.0, max(0.0, progress)))
        shadow = pygame.Rect(0, 0, int(PLAYER_RADIUS * (2.0 - 0.7 * lift) * s),
                             int(PLAYER_RADIUS * (0.9 - 0.3 * lift) * s))
        shadow.center = (cx, cy + int(PLAYER_RADIUS * 0.75 * s))
        pygame.draw.ellipse(screen, (60, 62, 80), shadow)

        size = int(PLAYER_RADIUS * (1.0 + 0.25 * lift) * s)
        center = (cx, cy - int(JUMP_HEIGHT * lift * s))
        draw_cute_avatar(screen, center, size, color_hex=player.color,
                         shape=player.shape, is_pinging=False, t=now)

        name = self._font(int(12 * s)).render(player.name[:10], True, INK_DARK)
        tag = name.get_rect(midbottom=(cx, center[1] - size - int(3 * s)))
        pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)),
                         border_radius=max(2, int(6 * s)))
        screen.blit(name, tag)

    def _sprite(self, key: tuple, area: pygame.Rect, draw) -> tuple[pygame.Surface, tuple[int, int]]:
        """
        Dibujo con transparencia, guardado por `key`. `draw(canvas, dx, dy)` lo pinta en una
        superficie vacía como lo pintaría en pantalla, desplazado (dx, dy); `area` es donde se
        espera que caiga (con margen) y se recorta a lo que realmente se dibujó. Devuelve la
        superficie y su posición en pantalla.
        """
        entry = self._sprites.get(key)
        if entry is None:
            if len(self._sprites) >= 96:  # pocas combinaciones distintas: la cota es por seguridad
                self._sprites.clear()
            area = area.inflate(96, 96)
            canvas = pygame.Surface(area.size, pygame.SRCALPHA)
            draw(canvas, -area.x, -area.y)
            bounds = canvas.get_bounding_rect()
            sprite = canvas.subsurface(bounds).copy()
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            entry = self._sprites[key] = (sprite, (area.x + bounds.x, area.y + bounds.y))
        return entry

    def _render_hud(self, screen, s, now) -> None:
        w = screen.get_width()
        walkers = list(self.walkers.values())
        count = max(1, len(walkers))
        gap = int(10 * s)
        card_w = min(int(200 * s), (w - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(62 * s)
        x = (w - (card_w * count + gap * (count - 1))) // 2
        blink = (now % 3.6) > 3.45  # lo único que usa el avatar del tiempo
        for walker in walkers:
            card = pygame.Rect(x, int(16 * s), card_w, card_h)
            x += card_w + gap
            if self.scene_cache_enabled:
                # Tarjeta, avatar y nombre solo cambian al caer el jugador o al parpadear.
                player = walker.player
                key = ("card", tuple(card), s, walker.alive, player.name[:9], player.color,
                       player.shape, blink)
                sprite, pos = self._sprite(
                    key, card, lambda canvas, dx, dy: self._draw_hud_card(
                        canvas, card.move(dx, dy), walker, s, 3.5 if blink else 0.0))
                screen.blit(sprite, pos)
            else:
                self._draw_hud_card(screen, card, walker, s, now)
            if not walker.alive:
                continue
            text_x = card.x + int(46 * s)
            text_w = card.right - text_x - int(8 * s)
            # Barra de recarga del salto.
            bar = pygame.Rect(text_x, card.y + int(38 * s), text_w, max(5, int(11 * s)))
            charge = 1.0 - min(1.0, max(0.0, walker.jump_ready_at - self.elapsed) / JUMP_COOLDOWN)
            fill = bar.copy()
            fill.width = int(bar.width * charge)
            pygame.draw.rect(screen, ACCENT_MINT if charge >= 1.0 else ACCENT_YELLOW, fill)
            pygame.draw.rect(screen, hex_to_rgb(walker.player.color) if charge >= 1.0 else INK_DARK,
                             bar, max(1, int(2 * s)))

    def _draw_hud_card(self, surface, card: pygame.Rect, walker: Walker, s, now) -> None:
        _draw_shadow_card(surface, card, fill=CARD_WHITE if walker.alive else DOT_CREAM,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))
        draw_cute_avatar(surface, (card.x + int(24 * s), card.centery), int(15 * s),
                         color_hex=walker.player.color if walker.alive else "#8D99AE",
                         shape=walker.player.shape, is_pinging=False, t=now)
        text_x = card.x + int(46 * s)
        text_w = card.right - text_x - int(8 * s)
        name = self._font(int(13 * s)).render(walker.player.name[:9], True, INK_DARK)
        surface.blit(name, (text_x, card.y + int(10 * s)),
                     pygame.Rect(0, 0, text_w, name.get_height()))
        if not walker.alive:
            out = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
            surface.blit(out, (text_x, card.y + int(36 * s)))

    def _draw_pill(self, surface, text: str, center: tuple[int, int], size: int, fill, s) -> pygame.Rect:
        surf = self._font(int(size * s)).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(18 * s), int(12 * s))
        _draw_shadow_card(surface, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        surface.blit(surf, surf.get_rect(center=center))
        return box

    def _render_sidebar(self, screen, s, pt) -> None:
        """Cronómetro y avisos en los márgenes, para no tapar el suelo."""
        def pill(text: str, center: tuple[int, int], size: int, fill) -> None:
            if not self.scene_cache_enabled:
                self._draw_pill(screen, text, center, size, fill, s)
                return
            # Los textos cambian rara vez (el cronómetro, una vez por segundo).
            area = pygame.Rect(0, 0, 0, 0)
            area.size = (int(len(text) * 24 * s) + int(48 * s), int(60 * s))
            area.center = center
            sprite, pos = self._sprite(
                ("pill", text, center, size, fill, s), area,
                lambda canvas, dx, dy: self._draw_pill(canvas, text, (center[0] + dx, center[1] + dy),
                                                       size, fill, s))
            screen.blit(sprite, pos)

        remaining = max(0, math.ceil(MATCH_DURATION - self.elapsed))
        collapsing = self.elapsed >= COLLAPSE_START
        pill(f"{remaining} s", pt(62, 140), 24, ACCENT_CORAL if collapsing else CARD_WHITE)
        pill("[A] Salto", pt(1218, 140), 14, CARD_WHITE)
        if self.elapsed < GRACE_TIME:
            pill("¡PREPARADOS!", pt(*ARENA.center), 30, ACCENT_YELLOW)
        elif collapsing and self.elapsed < COLLAPSE_START + 2.5:
            pill("¡EL SUELO SE DERRUMBA!", pt(*ARENA.center), 30, ACCENT_CORAL)
