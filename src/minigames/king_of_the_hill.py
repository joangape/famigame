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
    hex_to_rgb,
)
from src.minigames.base import BaseMinigame
from src.minigames.collisions import BumpTracker, bounce, drive
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
ARENA = pygame.Rect(160, 106, 960, 596)
SPAWN_RADII: tuple[float, float] = (380.0, 220.0)

ZONE_RADIUS: float = 95.0
ZONE_PERIOD: float = 8.0
ZONE_WARNING: float = 2.0  # con esta antelación se ve dónde saldrá la siguiente
# Separación mínima entre una zona y la siguiente, para que haya que moverse.
ZONE_MIN_JUMP: float = 280.0

MATCH_DURATION: float = 60.0
TARGET_POINTS: int = 20  # un punto por segundo a solas dentro de la zona
LAST_SECONDS: float = 10.0

PLAYER_RADIUS: float = 24.0
# El mismo movimiento con inercia y embestida que en Sumo.
PLAYER_MAX_SPEED: float = 240.0
PLAYER_ACCEL: float = 1200.0
PLAYER_BRAKE: float = 4.0  # frenado exponencial (1/s)
RESTITUTION: float = 0.8
PUSH_SPEED: float = 620.0
PUSH_COOLDOWN: float = 1.5
PUSH_TIME: float = 0.3
MAX_SUBSTEP: float = 1.0 / 240.0

SCORE_HAPTIC: list[int] = [40]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
DIRECTIONS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}

FLOOR_COLOR = (206, 232, 180)
FLOOR_LINE_COLOR = (190, 220, 162)
GHOST_COLOR = (206, 208, 214)
CONTESTED_COLOR = (90, 92, 110)

KING_OF_THE_HILL_INFO = MinigameInfo(
    id="king_of_the_hill",
    title="¡Rey de la Colina!",
    subtitle="¡La colina es tuya!",
    instructions="Quédate a solas en la zona para sumar puntos; con dos o más dentro nadie suma. Echa a los demás con [A]. La zona cambia cada 8 s. ¡Gana quien llegue a 20!",
    controls_hint="Cruceta: Moverse | [A]: Empujar",
    duration=5.0,
)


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
    """Medio lado del cuadrado que contiene el avatar y el círculo blanco de detrás (radio 1,2)."""
    return int(max(radius * 1.2, max(10, radius) * 1.25)) + 4  # la figura más ancha sobresale 1,12 radios


@dataclass
class Contender:
    player: Player
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    direction: str = "none"
    facing: str = "right"  # última dirección, para empujar estando quieto
    push_ready_at: float = 0.0
    push_until: float = 0.0
    held: float = 0.0  # segundos a solas dentro de la zona
    connected: bool = True

    @property
    def points(self) -> int:
        return int(self.held + 1e-6)


class KingOfTheHillMinigame(BaseMinigame):
    """Una zona que cambia de sitio: solo suma quien está dentro sin compañía."""

    def __init__(
        self,
        info: MinigameInfo = KING_OF_THE_HILL_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
        rng: random.Random | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con las capas y sprites en caché; False dibuja todo a mano en cada fotograma y es
        # la referencia con la que las pruebas comparan píxeles
        # (tests/test_king_of_the_hill_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._hud_cards: dict[str, tuple[tuple, pygame.Surface]] = {}
        self._avatars: dict[tuple, tuple[pygame.Surface, int]] = {}
        self._tags: dict[str, tuple[tuple, pygame.Surface, tuple[int, int]]] = {}
        self._pills: dict[tuple, tuple[pygame.Surface, tuple[int, int]]] = {}
        self._rng = rng or random.Random()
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
            self._bumps = BumpTracker()
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self.contenders: dict[str, Contender] = {}
            for i, player in enumerate(self.players):
                angle = math.pi + 2.0 * math.pi * i / len(self.players)
                cos, sin = math.cos(angle), math.sin(angle)
                # Todos empiezan mirando al centro.
                if abs(cos) >= abs(sin):
                    facing = "left" if cos > 0 else "right"
                else:
                    facing = "up" if sin > 0 else "down"
                self.contenders[player.id] = Contender(
                    player,
                    ARENA.centerx + SPAWN_RADII[0] * cos,
                    ARENA.centery + SPAWN_RADII[1] * sin,
                    facing=facing,
                )
            self.zone = self._first_zone()
            self.next_zone = self._pick_zone(self.zone)
            self.zone_moves_at = ZONE_PERIOD

    def _random_point(self) -> tuple[float, float]:
        """Centro al azar con la zona entera dentro de la arena."""
        r = ZONE_RADIUS
        return (self._rng.uniform(ARENA.left + r, ARENA.right - r),
                self._rng.uniform(ARENA.top + r, ARENA.bottom - r))

    def _first_zone(self) -> tuple[float, float]:
        """Nadie empieza dentro: no se regalan puntos."""
        for _ in range(100):
            x, y = self._random_point()
            if all(math.hypot(c.x - x, c.y - y) > ZONE_RADIUS + PLAYER_RADIUS
                   for c in self.contenders.values()):
                return x, y
        return float(ARENA.centerx), float(ARENA.centery)

    def _pick_zone(self, previous: tuple[float, float]) -> tuple[float, float]:
        for _ in range(100):
            point = self._random_point()
            if math.dist(point, previous) >= ZONE_MIN_JUMP:
                return point
        # La esquina opuesta siempre queda lejos.
        r = ZONE_RADIUS
        return (ARENA.left + r if previous[0] > ARENA.centerx else ARENA.right - r,
                ARENA.top + r if previous[1] > ARENA.centery else ARENA.bottom - r)

    @property
    def warning(self) -> bool:
        return self.zone_moves_at - self.elapsed <= ZONE_WARNING

    def pushing(self, contender: Contender) -> bool:
        return self.elapsed < contender.push_until

    def _connected(self) -> list[Contender]:
        return [c for c in self.contenders.values() if c.connected]

    def occupants(self) -> list[Contender]:
        """Quién tiene el centro dentro de la zona."""
        with self._lock:
            return [c for c in self._connected()
                    if math.hypot(c.x - self.zone[0], c.y - self.zone[1]) <= ZONE_RADIUS]

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            contender = self.contenders.get(player.id)
            if contender is None or not contender.connected or self.is_finished():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTIONS:
                    return False
                contender.direction = target
                if target != "none":
                    contender.facing = target
                return True
            if action in ("press", "button_down", "button") and button == "a":
                return self._push(contender)
            return False

    def _push(self, contender: Contender) -> bool:
        if self.elapsed < contender.push_ready_at:
            return False
        dx, dy = DIRECTIONS[contender.facing]
        contender.vx, contender.vy = dx * PUSH_SPEED, dy * PUSH_SPEED
        contender.push_until = self.elapsed + PUSH_TIME
        contender.push_ready_at = self.elapsed + PUSH_COOLDOWN
        self.sound_engine.play("jump")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            contender = self.contenders.get(player_id)
            if contender is not None and not self.is_finished():
                contender.connected = False
                contender.direction = "none"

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
            steps = math.ceil(dt / MAX_SUBSTEP - 1e-9)
            for _ in range(steps):
                if self.is_finished():
                    return
                self._step(dt / steps)

    def _step(self, h: float) -> None:
        self.elapsed += h
        if self.elapsed >= self.zone_moves_at - 1e-9:
            self.zone = self.next_zone
            self.next_zone = self._pick_zone(self.zone)
            self.zone_moves_at += ZONE_PERIOD
            self.sound_engine.play("click")
        players = self._connected()
        for c in players:
            drive(c, DIRECTIONS[c.direction], h, PLAYER_ACCEL, PLAYER_MAX_SPEED, PLAYER_BRAKE)
        # Varias pasadas para que los grupos se separen bien.
        for _ in range(3):
            for i, a in enumerate(players):
                for b in players[i + 1:]:
                    self._collide(a, b)
            for c in players:
                self._keep_inside(c)
        self._score(h)

    def _collide(self, a: Contender, b: Contender) -> None:
        a_id, b_id = a.player.id, b.player.id
        dist = math.hypot(b.x - a.x, b.y - a.y)
        bumped = self._bumps.update(a_id, b_id, dist, 2 * PLAYER_RADIUS, self.elapsed)
        approach = bounce(a, b, 2 * PLAYER_RADIUS, 1.0, 1.0, RESTITUTION)
        # Un empujón a quien ya se estaba tocando también suena.
        shoved = approach > PLAYER_MAX_SPEED and (self.pushing(a) or self.pushing(b))
        if bumped or shoved:
            self._sounds.append((a_id, "bump"))
            self._sounds.append((b_id, "bump"))

    def _keep_inside(self, c: Contender) -> None:
        r = PLAYER_RADIUS
        x = min(max(c.x, ARENA.left + r), ARENA.right - r)
        y = min(max(c.y, ARENA.top + r), ARENA.bottom - r)
        if x != c.x:
            c.x, c.vx = x, 0.0
        if y != c.y:
            c.y, c.vy = y, 0.0

    def _score(self, h: float) -> None:
        inside = self.occupants()
        if len(inside) != 1:
            return
        king = inside[0]
        before = king.points
        king.held += h
        if king.points > before:
            self._haptics.append((king.player.id, list(SCORE_HAPTIC)))
            if king.points >= TARGET_POINTS:
                self.sound_engine.play("score")

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            connected = self._connected()
            return (self.elapsed >= MATCH_DURATION - 1e-9 or not connected
                    or any(c.points >= TARGET_POINTS for c in connected))

    def get_scores(self) -> list[PlayerScore]:
        """
        Por tiempo acumulado. Sin un solo instante en la zona no hay puntos, y los
        desconectados quedan los últimos.
        """
        with self._lock:
            def key(c: Contender) -> tuple[bool, float]:
                return c.connected, round(c.held, 2) if c.connected else 0.0

            ordered = sorted(self.contenders.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, c in enumerate(ordered):
                if i > 0 and key(c) < key(ordered[i - 1]):
                    rank = i + 1
                points = 0
                if key(c)[1] > 0 and rank <= len(TIERED_BASE_SCORES):
                    points = TIERED_BASE_SCORES[rank - 1]
                scores.append(PlayerScore(player=c.player, round_score=points,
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

            if self.scene_cache_enabled:
                self._blit_scene(screen, w, h, s, pt)
            else:
                _draw_neobrutalist_background(screen, w, h)
                self._render_arena(screen, s, pt)
            inside = self.occupants()
            self._render_zone(screen, s, pt, inside)
            if self.warning:
                self._render_next_zone(screen, s, pt)
            for c in sorted(self._connected(), key=lambda o: o.y):
                self._render_contender(screen, c, s, pt, now)
                if len(inside) == 1 and inside[0] is c:
                    self._render_crown(screen, c, s, pt)
            self._render_hud(screen, s, now)
            self._render_sidebar(screen, s, pt)

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, s: float, pt) -> None:
        """
        El fondo (727 círculos) y la arena (tarjeta y 11 líneas) son lo primero que se dibuja y no
        cambian en toda la partida: se dibujan una vez en una capa y se copian de una vez. Solo la
        rehace un cambio de tamaño. Todo lo demás (zona, jugadores, marcador) va encima, en el
        mismo orden que antes.
        """
        key = (w, h)
        if self._scene is None or self._scene_key != key:
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            _draw_neobrutalist_background(scene, w, h)
            self._render_arena(scene, s, pt)
            self._scene, self._scene_key = scene, key
        screen.blit(self._scene, (0, 0))

    def _render_arena(self, screen, s, pt) -> None:
        left, top = pt(*ARENA.topleft)
        right, bottom = pt(*ARENA.bottomright)
        frame = pygame.Rect(left, top, right - left, bottom - top)
        _draw_shadow_card(screen, frame, fill=FLOOR_COLOR, radius=int(18 * s),
                          shadow_offset=max(2, int(6 * s)), border_width=max(3, int(5 * s)))
        for x in range(ARENA.left + 80, ARENA.right, 80):
            pygame.draw.line(screen, FLOOR_LINE_COLOR, pt(x, ARENA.top + 8),
                             pt(x, ARENA.bottom - 8), max(1, int(3 * s)))

    def _render_zone(self, screen, s, pt, inside: list[Contender]) -> None:
        cx, cy = pt(*self.zone)
        radius = int(ZONE_RADIUS * s)
        if len(inside) >= 2:
            # Disputada: parpadea en gris y blanco, que no son de ningún jugador.
            color = CONTESTED_COLOR if int(self.elapsed * 6) % 2 == 0 else CARD_WHITE
            label, label_fill = "¡DISPUTADA!", ACCENT_CORAL
        elif inside:
            color = hex_to_rgb(inside[0].player.color)
            label, label_fill = f"+ {inside[0].player.name[:10]}", CARD_WHITE
        else:
            color, label, label_fill = ACCENT_YELLOW, "LIBRE", ACCENT_YELLOW
        disc = pygame.Surface((radius * 2 + 2, radius * 2 + 2), pygame.SRCALPHA)
        pygame.draw.circle(disc, (*color[:3], 150), (radius + 1, radius + 1), radius)
        screen.blit(disc, disc.get_rect(center=(cx, cy)))
        pygame.draw.circle(screen, INK_DARK, (cx, cy), radius, max(3, int(7 * s)))
        pygame.draw.circle(screen, color, (cx, cy), radius - max(1, int(2 * s)), max(1, int(3 * s)))
        # El cartel va arriba de la zona, o abajo si no cabe.
        ly = self.zone[1] - ZONE_RADIUS
        if ly - 18 < ARENA.top:
            ly = self.zone[1] + ZONE_RADIUS
        self._pill(screen, label, pt(self.zone[0], ly), int(15 * s), s, label_fill)

    def _render_next_zone(self, screen, s, pt) -> None:
        """Contorno a trazos con los segundos que faltan."""
        cx, cy = pt(*self.next_zone)
        radius = ZONE_RADIUS * s
        segments = 24
        spin = self.elapsed * 1.5
        for i in range(0, segments, 2):
            points = [
                (cx + math.cos(spin + 2 * math.pi * (i + f) / segments) * radius,
                 cy + math.sin(spin + 2 * math.pi * (i + f) / segments) * radius)
                for f in (0.0, 0.5, 1.0)
            ]
            pygame.draw.lines(screen, INK_DARK, False, points, max(3, int(7 * s)))
        left = max(1, math.ceil(self.zone_moves_at - self.elapsed - 1e-9))
        self._pill(screen, f"Aquí en {left}", (cx, cy), int(18 * s), s, CARD_WHITE)

    def _render_contender(self, screen, c: Contender, s, pt, now) -> None:
        cx, cy = pt(c.x, c.y)
        player = c.player
        size = int(PLAYER_RADIUS * s)
        if self.pushing(c):
            dx, dy = DIRECTIONS[c.facing]
            for side in (-1, 0, 1):
                start = (cx - dx * size * 1.4 + dy * side * size * 0.7,
                         cy - dy * size * 1.4 + dx * side * size * 0.7)
                end = (start[0] - dx * size, start[1] - dy * size)
                pygame.draw.line(screen, INK_DARK, start, end, max(2, int(4 * s)))
        if self.scene_cache_enabled and _avatar_translation_safe(player.shape, size):
            sprite, half = self._avatar_sprite(player.color, player.shape, size, now)
            if screen.get_rect().contains(pygame.Rect(cx - half, cy - half, 2 * half, 2 * half)):
                screen.blit(sprite, (cx - half, cy - half))
            else:
                self._draw_avatar(screen, (cx, cy), size, player, now)
        else:
            self._draw_avatar(screen, (cx, cy), size, player, now)

        if self.scene_cache_enabled and self._blit_tag(screen, c, cx, cy, size, s, pt):
            return
        name = self._font(int(12 * s)).render(player.name[:10], True, INK_DARK)
        tag = name.get_rect(midtop=(cx, cy + int(size * 1.3)))
        if tag.bottom > pt(0, ARENA.bottom)[1]:  # pegado al borde de abajo, el nombre va encima
            tag.bottom = cy - int(size * 1.3)
        pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)),
                         border_radius=max(2, int(6 * s)))
        screen.blit(name, tag)

    @staticmethod
    def _draw_avatar(surface: pygame.Surface, center: tuple[int, int], size: int, player: Player,
                     now: float) -> None:
        """El círculo blanco de detrás y el avatar."""
        pygame.draw.circle(surface, CARD_WHITE, center, int(size * 1.2))
        draw_cute_avatar(surface, center, size, color_hex=player.color,
                         shape=player.shape, is_pinging=False, t=now)

    def _avatar_sprite(self, color_hex: str, shape: str, size: int, now: float) -> tuple[pygame.Surface, int]:
        """
        El avatar con su círculo blanco como sprite cuadrado (de lado 2 * half, centrado en el
        jugador). Solo cambia con el color, la forma, el tamaño y el parpadeo (la única parte que
        depende del tiempo). El margen se calcula a mano: get_bounding_rect cuesta ~10 ms por
        sprite en la Pi.
        """
        blinking = (now % 3.6) > 3.45
        key = (color_hex, shape, size, blinking)
        cached = self._avatars.get(key)
        if cached is None:
            if len(self._avatars) >= 64:
                self._avatars.clear()
            half = _avatar_half(size)
            sprite = pygame.Surface((2 * half, 2 * half), pygame.SRCALPHA)
            # El mismo dibujo que a mano, sobre un lienzo transparente.
            pygame.draw.circle(sprite, CARD_WHITE, (half, half), int(size * 1.2))
            draw_cute_avatar(sprite, (half, half), size, color_hex=color_hex, shape=shape,
                             is_pinging=False, t=3.5 if blinking else 0.0)
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            cached = self._avatars[key] = (sprite, half)
        return cached

    def _blit_tag(self, screen: pygame.Surface, c: Contender, cx: int, cy: int, size: int, s, pt) -> bool:
        """La placa del nombre como sprite (solo cambia con el nombre y el tamaño). False si no cabe."""
        font_size = int(12 * s)
        pad_x, pad_y, radius = int(8 * s), int(2 * s), max(2, int(6 * s))
        key = (c.player.name[:10], max(10, font_size), pad_x, pad_y, radius)
        memo = self._tags.get(c.player.id)
        if memo is None or memo[0] != key:
            name = self._font(font_size).render(c.player.name[:10], True, INK_DARK)
            text = name.get_rect()
            outer = text.inflate(pad_x, pad_y)
            sprite = pygame.Surface(outer.size, pygame.SRCALPHA)
            pygame.draw.rect(sprite, CARD_WHITE, (0, 0, outer.w, outer.h), border_radius=radius)
            sprite.blit(name, (text.x - outer.x, text.y - outer.y))
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            memo = self._tags[c.player.id] = (key, sprite, text.size)
        tag = pygame.Rect((0, 0), memo[2])
        tag.midtop = (cx, cy + int(size * 1.3))
        if tag.bottom > pt(0, ARENA.bottom)[1]:
            tag.bottom = cy - int(size * 1.3)
        outer = tag.inflate(pad_x, pad_y)
        if not screen.get_rect().contains(outer):
            return False
        screen.blit(memo[1], outer.topleft)
        return True

    def _render_crown(self, screen, c: Contender, s, pt) -> None:
        center = pt(c.x, c.y - PLAYER_RADIUS * 1.6)
        points = _star_points(center[0], center[1], 15 * s, 7 * s)
        pygame.draw.polygon(screen, ACCENT_YELLOW, points)
        pygame.draw.polygon(screen, INK_DARK, points, max(1, int(3 * s)))

    def _render_hud(self, screen, s, now) -> None:
        """Marcador: una tarjeta por jugador con su barra de puntos hasta la meta."""
        width = screen.get_width()
        contenders = list(self.contenders.values())
        count = max(1, len(contenders))
        gap = int(10 * s)
        card_w = min(int(200 * s), (width - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(70 * s)
        x = (width - (card_w * count + gap * (count - 1))) // 2
        for c in contenders:
            card = pygame.Rect(x, int(14 * s), card_w, card_h)
            x += card_w + gap
            sprite = self._hud_card_sprite(screen, c, card, s, now) if self.scene_cache_enabled else None
            if sprite is not None:
                screen.blit(sprite, card.topleft)
            else:
                self._draw_hud_card(screen, c, card, s, now)
            bar = pygame.Rect(card.x + int(9 * s), card.y + int(52 * s),
                              card.width - int(18 * s), max(5, int(11 * s)))
            fill = bar.copy()
            fill.width = int(bar.width * min(1.0, c.held / TARGET_POINTS))
            pygame.draw.rect(screen, GHOST_COLOR, bar)
            pygame.draw.rect(screen, c.player.color if c.connected else "#8D99AE", fill)
            pygame.draw.rect(screen, INK_DARK, bar, max(1, int(2 * s)))

    def _draw_hud_card(self, surface: pygame.Surface, c: Contender, card: pygame.Rect, s, now) -> list[pygame.Rect]:
        """
        La tarjeta del jugador sin la barra: marco, avatar, nombre y puntos. Devuelve lo que ocupan
        el avatar y los dos textos (el avatar y el valor pueden salirse de la tarjeta si es muy pequeña).
        """
        _draw_shadow_card(surface, card, fill=CARD_WHITE if c.connected else DOT_CREAM,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))
        center = (card.x + int(24 * s), card.y + int(26 * s))
        draw_cute_avatar(surface, center, int(15 * s),
                         color_hex=c.player.color if c.connected else "#8D99AE",
                         shape=c.player.shape, is_pinging=False, t=now)
        half = _avatar_half(int(15 * s))
        text_x = card.x + int(46 * s)
        text_w = card.right - text_x - int(8 * s)
        name = self._font(int(13 * s)).render(c.player.name[:9], True, INK_DARK)
        name_pos = (text_x, card.y + int(8 * s))
        surface.blit(name, name_pos, pygame.Rect(0, 0, text_w, name.get_height()))
        if c.connected:
            value = self._font(int(20 * s)).render(str(c.points), True, INK_DARK)
        else:
            value = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
        value_pos = (text_x, card.y + int(28 * s))
        surface.blit(value, value_pos)
        return [pygame.Rect(center[0] - half, center[1] - half, 2 * half, 2 * half),
                pygame.Rect(name_pos, (min(text_w, name.get_width()), name.get_height())),
                pygame.Rect(value_pos, value.get_size())]

    def _hud_card_sprite(self, screen: pygame.Surface, c: Contender, card: pygame.Rect, s,
                         now) -> pygame.Surface | None:
        """
        La tarjeta (sin la barra, que cambia en cada fotograma) como sprite. Solo cambia con los
        puntos (una vez por punto), el parpadeo del avatar (la única parte que depende del tiempo),
        quién sigue conectado y el tamaño; se guarda la última de cada jugador, que ya acota la
        caché. Se pega solo si cabe entera en la pantalla (pygame recorta distinto lo que se sale) y
        si todo lo que se dibuja cabe en el lienzo (en tarjetas muy pequeñas el avatar y el valor
        se salen de la tarjeta), y si el avatar se dibuja igual en cualquier posición.
        """
        shadow = max(2, int(3 * s))
        size = (card.w + shadow, card.h + shadow)
        if not _avatar_translation_safe(c.player.shape, int(15 * s)):
            return None
        if not screen.get_rect().contains(pygame.Rect(card.topleft, size)):
            return None
        blinking = (now % 3.6) > 3.45
        key = (s, card.size, c.connected, c.player.color, c.player.shape, c.player.name,
               c.points, blinking)
        memo = self._hud_cards.get(c.player.id)
        if memo is None or memo[0] != key:
            sprite = pygame.Surface(size, pygame.SRCALPHA)
            drawn = self._draw_hud_card(sprite, c, pygame.Rect((0, 0), card.size), s, 3.5 if blinking else 0.0)
            canvas = sprite.get_rect()
            if all(canvas.contains(rect) for rect in drawn):
                if pygame.display.get_surface() is not None:
                    sprite = sprite.convert_alpha()
            else:
                sprite = None
            memo = self._hud_cards[c.player.id] = (key, sprite)
        return memo[1]

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill) -> None:
        if self.scene_cache_enabled:
            sprite, offset = self._pill_sprite(text, size, s, fill)
            topleft = (center[0] + offset[0], center[1] + offset[1])
            if screen.get_rect().contains(pygame.Rect(topleft, sprite.get_size())):
                screen.blit(sprite, topleft)
                return
        surf = self._font(size).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(18 * s), int(12 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))

    def _pill_sprite(self, text: str, size: int, s, fill) -> tuple[pygame.Surface, tuple[int, int]]:
        """
        El cartel (sombra, tarjeta y texto) como sprite, y dónde cae su esquina respecto al centro.
        Solo cambia con el texto (el cronómetro, una vez por segundo), el tamaño y el color. Los
        puntos de la tarjeta no dependen de dónde esté el centro, así que sirve en cualquier sitio.
        """
        key = (text, size, s, fill)
        cached = self._pills.get(key)
        if cached is None:
            if len(self._pills) >= 128:
                self._pills.clear()
            surf = self._font(size).render(text, True, INK_DARK)
            text_rect = surf.get_rect(center=(0, 0))
            box = text_rect.inflate(int(18 * s), int(12 * s))
            shadow = max(2, int(3 * s))
            sprite = pygame.Surface((box.w + shadow, box.h + shadow), pygame.SRCALPHA)
            _draw_shadow_card(sprite, pygame.Rect(0, 0, box.w, box.h), fill=fill, radius=int(12 * s),
                              shadow_offset=shadow, border_width=max(2, int(3 * s)))
            sprite.blit(surf, (text_rect.x - box.x, text_rect.y - box.y))
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            cached = self._pills[key] = (sprite, box.topleft)
        return cached

    def _render_sidebar(self, screen, s, pt) -> None:
        """Cronómetro, meta y botón en los márgenes, para no tapar la arena."""
        remaining = max(0, math.ceil(MATCH_DURATION - self.elapsed - 1e-9))
        self._pill(screen, f"{remaining} s", pt(80, 140), int(24 * s), s,
                   ACCENT_CORAL if remaining <= LAST_SECONDS else CARD_WHITE)
        self._pill(screen, f"Meta: {TARGET_POINTS}", pt(80, 192), int(16 * s), s, CARD_WHITE)
        self._pill(screen, "[A] Empujar", pt(1200, 140), int(15 * s), s, ACCENT_MINT)
