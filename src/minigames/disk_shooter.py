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
    get_scale_factor,
    hex_to_rgb,
)
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

MATCH_DURATION: float = 45.0
MAX_DISCS: int = 35
SPAWN_INTERVAL_MIN: float = 0.8
SPAWN_INTERVAL_MAX: float = 1.5
FIRST_SPAWN_DELAY: float = 0.5
DISC_RADIUS: float = 40.0
DISC_LIFETIME_MIN: float = 3.0
DISC_LIFETIME_MAX: float = 5.0
DISC_SPEED_MIN: float = 60.0
DISC_SPEED_MAX: float = 140.0
CROSSHAIR_SPEED: float = 420.0
CROSSHAIR_START_SPEED_RATIO: float = 0.55
CROSSHAIR_RAMP_TIME: float = 0.25
CROSSHAIR_RADIUS: float = 26.0
SHOT_COOLDOWN: float = 0.25
RECOIL_DURATION: float = 0.15
POP_DURATION: float = 0.45
HIT_HAPTIC_PATTERN: list[int] = [30, 40, 50]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

DIRECTION_VECTORS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}

DISC_COLORS = [ACCENT_CORAL, ACCENT_MINT, ACCENT_YELLOW]

DISK_SHOOTER_INFO = MinigameInfo(
    id="disk_shooter",
    title="¡Caza los Discos!",
    subtitle="¡El primero que acierta se lleva el punto!",
    instructions="Apunta con la cruceta y pulsa [A] para disparar antes de que los discos desaparezcan.",
    controls_hint="Cruceta: Apuntar | [A]: Disparar",
    duration=MATCH_DURATION,
)


@functools.lru_cache(maxsize=512)
def _avatar_translation_safe(shape: str, radius: int) -> bool:
    """
    Si el avatar se dibuja igual en un lienzo que en la pantalla, estén donde estén. La estrella y
    la gota calculan los vértices con decimales y pygame los trunca: si un vértice cae a una
    milmillonésima de un entero (radio múltiplo de 25: radio por 1,12 sale 28,000000000000004), el
    truncado depende del error de redondeo de la suma con la posición del centro y el sprite pinta
    distinto que a mano. Esos tamaños se dibujan a mano.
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


@dataclass
class Crosshair:
    player: Player
    x: float
    y: float
    hits: int = 0
    direction: str = "none"
    held_time: float = 0.0
    cooldown: float = 0.0
    recoil: float = 0.0
    connected: bool = True


@dataclass
class Disc:
    x: float
    y: float
    vx: float
    vy: float
    initial_radius: float
    lifetime: float
    color: tuple[int, int, int]
    age: float = 0.0

    @property
    def radius(self) -> float:
        return self.initial_radius * max(0.0, 1.0 - self.age / self.lifetime)


@dataclass
class Pop:
    x: float
    y: float
    radius: float
    color: tuple[int, int, int]
    age: float = 0.0


class DiskShooterMinigame(BaseMinigame):
    """
    Cada jugador mueve una retícula y dispara a discos móviles que encogen.
    El primer disparo que alcanza un disco se lleva el punto y lo destruye.
    """

    def __init__(
        self,
        info: MinigameInfo = DISK_SHOOTER_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con la capa y los sprites en caché; False dibuja todo a mano en cada fotograma y es
        # la referencia con la que las pruebas comparan píxeles (tests/test_disk_shooter_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._hud_cards: dict[tuple, pygame.Surface | None] = {}
        self._tags: dict[tuple, tuple[pygame.Surface, tuple[int, int]] | None] = {}
        self._pills: dict[tuple, pygame.Surface | None] = {}
        super().__init__(
            info=info,
            players=players or [],
            screen_size=screen_size,
            sound_engine=sound_engine,
        )

    @property
    def _scale(self) -> float:
        return get_scale_factor(*self.screen_size)

    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        with self._lock:
            self.players = list(players)
            self.screen_size = screen_size
            w, h = screen_size
            scale = self._scale

            margin = int(24 * scale)
            top = int(150 * scale)
            self.arena_rect = pygame.Rect(margin, top, w - 2 * margin, h - top - margin)

            self.elapsed = 0.0
            self.spawn_timer = FIRST_SPAWN_DELAY
            self.spawned = 0
            self.discs: list[Disc] = []
            self.pops: list[Pop] = []
            self._haptics: list[tuple[str, list[int]]] = []

            self.crosshairs: dict[str, Crosshair] = {}
            for i, player in enumerate(self.players):
                self.crosshairs[player.id] = Crosshair(
                    player=player,
                    x=self.arena_rect.left
                    + self.arena_rect.width * (i + 1) / (len(self.players) + 1),
                    y=float(self.arena_rect.centery),
                )

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            crosshair = self.crosshairs.get(player.id)
            if crosshair is None or not crosshair.connected or self.is_finished():
                return False

            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTION_VECTORS:
                    return False
                if target != crosshair.direction:
                    crosshair.direction = target
                    crosshair.held_time = 0.0
                return True

            if action in ("press", "button_down", "button") and button == "a":
                return self._shoot(crosshair)

            return False

    def _shoot(self, crosshair: Crosshair) -> bool:
        if crosshair.cooldown > 0.0:
            return False
        crosshair.cooldown = SHOT_COOLDOWN
        crosshair.recoil = RECOIL_DURATION
        self.sound_engine.play("shoot")

        # Los últimos discos se dibujan encima, así que tienen prioridad.
        for disc in reversed(self.discs):
            radius = disc.radius
            if radius > 0.0 and math.hypot(crosshair.x - disc.x, crosshair.y - disc.y) <= radius:
                self.discs.remove(disc)
                crosshair.hits += 1
                self.pops.append(Pop(x=disc.x, y=disc.y, radius=radius, color=disc.color))
                self._haptics.append((crosshair.player.id, list(HIT_HAPTIC_PATTERN)))
                self.sound_engine.play("hit")
                break
        return True

    def spawn_disc(
        self,
        x: float | None = None,
        y: float | None = None,
        vx: float | None = None,
        vy: float | None = None,
        lifetime: float | None = None,
    ) -> Disc:
        scale = self._scale
        radius = DISC_RADIUS * scale
        angle = random.uniform(0.0, 2.0 * math.pi)
        speed = random.uniform(DISC_SPEED_MIN, DISC_SPEED_MAX) * scale
        with self._lock:
            disc = Disc(
                x=x if x is not None else random.uniform(
                    self.arena_rect.left + radius, self.arena_rect.right - radius
                ),
                y=y if y is not None else random.uniform(
                    self.arena_rect.top + radius, self.arena_rect.bottom - radius
                ),
                vx=vx if vx is not None else math.cos(angle) * speed,
                vy=vy if vy is not None else math.sin(angle) * speed,
                initial_radius=radius,
                lifetime=lifetime
                if lifetime is not None
                else random.uniform(DISC_LIFETIME_MIN, DISC_LIFETIME_MAX),
                color=DISC_COLORS[self.spawned % len(DISC_COLORS)],
            )
            self.discs.append(disc)
            self.spawned += 1
            return disc

    def disconnect_player(self, player_id: str) -> None:
        """Retira la retícula del jugador; conserva los aciertos que ya tenía."""
        with self._lock:
            crosshair = self.crosshairs.get(player_id)
            if crosshair is not None:
                crosshair.connected = False
                crosshair.direction = "none"

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt
            scale = self._scale
            arena = self.arena_rect

            for c in self.crosshairs.values():
                c.cooldown = max(0.0, c.cooldown - dt)
                c.recoil = max(0.0, c.recoil - dt)
                if not c.connected or c.direction == "none":
                    continue
                c.held_time += dt
                ramp = min(1.0, c.held_time / CROSSHAIR_RAMP_TIME)
                ratio = CROSSHAIR_START_SPEED_RATIO + (1.0 - CROSSHAIR_START_SPEED_RATIO) * ramp
                vx, vy = DIRECTION_VECTORS[c.direction]
                step = CROSSHAIR_SPEED * scale * ratio * dt
                c.x = max(arena.left, min(arena.right, c.x + vx * step))
                c.y = max(arena.top, min(arena.bottom, c.y + vy * step))

            for disc in self.discs:
                disc.age += dt
                disc.x += disc.vx * dt
                disc.y += disc.vy * dt
                r = disc.radius
                if disc.x - r < arena.left:
                    disc.x, disc.vx = arena.left + r, abs(disc.vx)
                elif disc.x + r > arena.right:
                    disc.x, disc.vx = arena.right - r, -abs(disc.vx)
                if disc.y - r < arena.top:
                    disc.y, disc.vy = arena.top + r, abs(disc.vy)
                elif disc.y + r > arena.bottom:
                    disc.y, disc.vy = arena.bottom - r, -abs(disc.vy)
            self.discs = [d for d in self.discs if d.age < d.lifetime]

            for pop in self.pops:
                pop.age += dt
            self.pops = [p for p in self.pops if p.age < POP_DURATION]

            self.spawn_timer -= dt
            if self.spawn_timer <= 0.0 and self.spawned < MAX_DISCS:
                self.spawn_disc()
                self.spawn_timer += random.uniform(SPAWN_INTERVAL_MIN, SPAWN_INTERVAL_MAX)

    def is_finished(self) -> bool:
        with self._lock:
            if self.elapsed >= MATCH_DURATION:
                return True
            if not any(c.connected for c in self.crosshairs.values()):
                return True
            return self.spawned >= MAX_DISCS and not self.discs

    def get_scores(self) -> list[PlayerScore]:
        """Puntos de torneo según el puesto, en la misma escala que Bomb Dodge."""
        with self._lock:
            ordered = sorted(
                self.crosshairs.values(), key=lambda c: (-c.hits, c.player.number)
            )
            scores: list[PlayerScore] = []
            rank = 1
            for i, c in enumerate(ordered):
                if i > 0 and c.hits < ordered[i - 1].hits:
                    rank = i + 1
                points = 0
                if c.hits > 0 and rank <= len(TIERED_BASE_SCORES):
                    points = TIERED_BASE_SCORES[rank - 1]
                scores.append(
                    PlayerScore(player=c.player, round_score=points, total_score=points, rank=rank)
                )
            return scores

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
            scale = get_scale_factor(w, h)
            if self.scene_cache_enabled:
                self._blit_scene(screen, w, h, scale)
            else:
                _draw_neobrutalist_background(screen, w, h)
                self._draw_arena(screen, scale)
            self._render_discs(screen, scale)
            self._render_pops(screen, scale)
            self._render_crosshairs(screen, scale, now)
            self._render_hud(screen, scale, now)

    def _draw_arena(self, screen: pygame.Surface, scale: float) -> None:
        _draw_shadow_card(
            screen,
            self.arena_rect,
            fill=CARD_WHITE,
            radius=int(22 * scale),
            shadow_offset=int(8 * scale),
            border_width=int(5 * scale),
        )

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, scale: float) -> None:
        """
        El fondo (727 círculos) y la tarjeta de la arena son lo primero que se dibuja y no cambian en
        toda la partida: se dibujan una vez en una capa y se copian de una vez. Solo la rehace un
        cambio de tamaño o de arena.
        """
        key = (w, h, tuple(self.arena_rect))
        if self._scene is None or self._scene_key != key:
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            _draw_neobrutalist_background(scene, w, h)
            self._draw_arena(scene, scale)
            self._scene, self._scene_key = scene, key
        screen.blit(self._scene, (0, 0))

    def _render_discs(self, screen: pygame.Surface, scale: float) -> None:
        for disc in self.discs:
            center = (int(disc.x), int(disc.y))
            r = int(disc.radius)
            if r < 2:
                continue
            border = max(1, int(4 * scale))
            pygame.draw.circle(screen, disc.color, center, r)
            pygame.draw.circle(screen, INK_DARK, center, r, width=min(border, r))
            if r > 12 * scale:
                pygame.draw.circle(screen, CARD_WHITE, center, int(r * 0.55), width=border)
                pygame.draw.circle(screen, INK_DARK, center, int(r * 0.18))

    def _render_pops(self, screen: pygame.Surface, scale: float) -> None:
        for pop in self.pops:
            progress = pop.age / POP_DURATION
            dist = pop.radius + 55 * scale * progress
            size = max(2, int(10 * scale * (1.0 - progress)))
            for i in range(8):
                angle = 2.0 * math.pi * i / 8
                px = int(pop.x + math.cos(angle) * dist)
                py = int(pop.y + math.sin(angle) * dist)
                if i % 2 == 0:
                    pygame.draw.circle(screen, pop.color, (px, py), size)
                    pygame.draw.circle(screen, INK_DARK, (px, py), size, width=1)
                else:
                    rect = pygame.Rect(px - size, py - size, size * 2, size * 2)
                    pygame.draw.rect(screen, pop.color, rect)
                    pygame.draw.rect(screen, INK_DARK, rect, width=1)
            plus = self._font(int(26 * scale)).render("+1", True, INK_DARK)
            screen.blit(plus, plus.get_rect(center=(int(pop.x), int(pop.y - 30 * scale * progress))))

    def _render_crosshairs(self, screen: pygame.Surface, scale: float, now: float) -> None:
        for c in self.crosshairs.values():
            if not c.connected:
                continue
            color = hex_to_rgb(c.player.color)
            recoil = c.recoil / RECOIL_DURATION
            center = (int(c.x), int(c.y))
            r = int(CROSSHAIR_RADIUS * scale * (1.0 + 0.4 * recoil))

            # Contorno oscuro bajo el color para que se vea sobre cualquier disco.
            pygame.draw.circle(screen, INK_DARK, center, r + 2, width=max(3, int(8 * scale)))
            pygame.draw.circle(screen, color, center, r, width=max(2, int(4 * scale)))
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                start = (center[0] + dx * int(r * 0.45), center[1] + dy * int(r * 0.45))
                end = (center[0] + dx * int(r * 1.35), center[1] + dy * int(r * 1.35))
                pygame.draw.line(screen, INK_DARK, start, end, max(3, int(5 * scale)))
            pygame.draw.circle(screen, color, center, max(2, int(4 * scale)))
            if recoil > 0.0:
                pygame.draw.circle(screen, ACCENT_YELLOW, center, int(r * 0.6 * recoil))

            # Placa con la forma del jugador y su número.
            tag = pygame.Rect(0, 0, int(54 * scale), int(24 * scale))
            tag.midtop = (center[0], center[1] + int(r * 1.35) + int(2 * scale))
            entry = self._tag_sprite(screen, c, tag, scale, now) if self.scene_cache_enabled else None
            if entry is not None:
                screen.blit(entry[0], (tag.x + entry[1][0], tag.y + entry[1][1]))
            else:
                self._draw_tag(screen, c, tag, scale, now)

    def _draw_tag(self, surface: pygame.Surface, c: Crosshair, tag: pygame.Rect, scale: float,
                  now: float) -> list[pygame.Rect]:
        """La placa: tarjeta, avatar y número. Devuelve lo que ocupan el avatar y el número."""
        _draw_shadow_card(
            surface, tag, fill=CARD_WHITE, radius=int(8 * scale),
            shadow_offset=max(1, int(2 * scale)), border_width=max(1, int(2 * scale)),
        )
        center = (tag.x + int(14 * scale), tag.centery)
        draw_cute_avatar(
            surface, center, int(9 * scale),
            color_hex=c.player.color, shape=c.player.shape, is_pinging=False, t=now,
        )
        half = _avatar_half(int(9 * scale))
        number = self._font(int(13 * scale)).render(str(c.player.number), True, INK_DARK)
        number_rect = number.get_rect(center=(tag.right - int(14 * scale), tag.centery))
        surface.blit(number, number_rect)
        return [pygame.Rect(center[0] - half, center[1] - half, 2 * half, 2 * half), number_rect]

    def _tag_sprite(self, screen: pygame.Surface, c: Crosshair, tag: pygame.Rect, scale: float,
                    now: float) -> tuple[pygame.Surface, tuple[int, int]] | None:
        """
        La placa como sprite y dónde cae su esquina respecto a la de la tarjeta: solo cambia con el
        jugador, el tamaño y el parpadeo del avatar. El avatar se sale de la tarjeta (es más alto), así
        que el lienzo abarca tarjeta, sombra y avatar. Se pega solo si cabe entero en la pantalla
        (pygame recorta distinto lo que se sale), si el número cabe dentro de la tarjeta (el texto
        suavizado sobre fondo transparente saldría distinto) y si el avatar se dibuja igual en
        cualquier posición; si no, None y se dibuja a mano.
        """
        if not _avatar_translation_safe(c.player.shape, int(9 * scale)):
            return None
        blinking = (now % 3.6) > 3.45
        player = c.player
        key = (scale, tag.size, player.id, player.color, player.shape, player.number, blinking)
        if key not in self._tags:
            if len(self._tags) >= 96:
                self._tags.clear()
            shadow = max(1, int(2 * scale))
            card = pygame.Rect((0, 0), tag.size)
            half = _avatar_half(int(9 * scale))
            avatar = pygame.Rect(0, 0, 2 * half, 2 * half)
            avatar.center = (int(14 * scale), card.centery)
            canvas = pygame.Rect(0, 0, card.w + shadow, card.h + shadow).union(avatar)
            sprite = pygame.Surface(canvas.size, pygame.SRCALPHA)
            drawn_card = card.move(-canvas.x, -canvas.y)
            drawn = self._draw_tag(sprite, c, drawn_card, scale, 3.5 if blinking else 0.0)
            if drawn_card.contains(drawn[1]):
                if pygame.display.get_surface() is not None:
                    sprite = sprite.convert_alpha()
                self._tags[key] = (sprite, canvas.topleft)
            else:
                self._tags[key] = None
        entry = self._tags[key]
        if entry is None:
            return None
        sprite, offset = entry
        if not screen.get_rect().contains(pygame.Rect((tag.x + offset[0], tag.y + offset[1]), sprite.get_size())):
            return None
        return sprite, offset

    def _render_hud(self, screen: pygame.Surface, scale: float, now: float) -> None:
        w = screen.get_width()
        count = max(1, len(self.crosshairs))
        gap = int(10 * scale)
        card_w = min(int(210 * scale), (w - int(48 * scale) - gap * (count - 1)) // count)
        card_h = int(58 * scale)
        x = (w - (card_w * count + gap * (count - 1))) // 2

        for c in self.crosshairs.values():
            card = pygame.Rect(x, int(14 * scale), card_w, card_h)
            x += card_w + gap
            fill = CARD_WHITE if c.connected else DOT_CREAM
            sprite = (self._hud_card_sprite(screen, c, card, fill, scale, now)
                      if self.scene_cache_enabled else None)
            if sprite is not None:
                screen.blit(sprite, card.topleft)
            else:
                self._draw_hud_card(screen, c, card, fill, scale, now)

        remaining = max(0.0, MATCH_DURATION - self.elapsed)
        pill = pygame.Rect(0, 0, int(260 * scale), int(44 * scale))
        pill.midtop = (w // 2, int(90 * scale))
        fill = ACCENT_CORAL if remaining <= 10.0 else ACCENT_YELLOW
        label = f"{math.ceil(remaining)}s  |  Discos: {MAX_DISCS - self.spawned}"
        if self.scene_cache_enabled:
            sprite = self._pill_sprite(label, pill, fill, scale)
            if sprite is not None and screen.get_rect().contains(
                pygame.Rect(pill.topleft, sprite.get_size())
            ):
                screen.blit(sprite, pill.topleft)
                return
        self._draw_pill(screen, label, pill, fill, scale)

    def _draw_hud_card(self, surface: pygame.Surface, c: Crosshair, card: pygame.Rect, fill, scale: float,
                       now: float) -> list[pygame.Rect]:
        """La tarjeta del jugador. Devuelve lo que ocupan el avatar y los textos."""
        _draw_shadow_card(
            surface, card, fill=fill,
            radius=int(14 * scale), shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(3 * scale)),
        )
        center = (card.x + int(24 * scale), card.centery)
        draw_cute_avatar(
            surface, center, int(15 * scale),
            color_hex=c.player.color if c.connected else "#8D99AE",
            shape=c.player.shape, is_pinging=False, t=now,
        )
        half = _avatar_half(int(15 * scale))
        hits = self._font(int(28 * scale)).render(str(c.hits), True, INK_DARK)
        hits_rect = hits.get_rect(midright=(card.right - int(12 * scale), card.centery))
        surface.blit(hits, hits_rect)
        name = self._font(int(14 * scale)).render(c.player.name[:9], True, INK_DARK)
        name_space = max(0, hits_rect.left - card.x - int(50 * scale))
        name_pos = (card.x + int(46 * scale), card.centery - name.get_height() // 2)
        surface.blit(name, name_pos, pygame.Rect(0, 0, name_space, name.get_height()))
        return [
            pygame.Rect(center[0] - half, center[1] - half, 2 * half, 2 * half),
            hits_rect,
            pygame.Rect(name_pos, (min(name_space, name.get_width()), name.get_height())),
        ]

    def _hud_card_sprite(self, screen: pygame.Surface, c: Crosshair, card: pygame.Rect, fill,
                         scale: float, now: float) -> pygame.Surface | None:
        """
        La tarjeta como sprite: solo cambia con los aciertos, la conexión, el parpadeo del avatar y el
        tamaño. Se pega solo si cabe entera en la pantalla (pygame recorta distinto lo que se sale),
        si el avatar y los textos caben dentro de la tarjeta y si el avatar se dibuja igual en
        cualquier posición; si no, se dibuja a mano.
        """
        shadow = max(2, int(3 * scale))
        size = (card.w + shadow, card.h + shadow)
        if not _avatar_translation_safe(c.player.shape, int(15 * scale)):
            return None
        if not screen.get_rect().contains(pygame.Rect(card.topleft, size)):
            return None
        blinking = (now % 3.6) > 3.45
        player = c.player
        key = (scale, card.size, fill, c.connected, c.hits, player.color, player.shape,
               player.name[:9], blinking)
        if key not in self._hud_cards:
            if len(self._hud_cards) >= 96:
                self._hud_cards.clear()
            sprite = pygame.Surface(size, pygame.SRCALPHA)
            drawn = self._draw_hud_card(sprite, c, pygame.Rect((0, 0), card.size), fill, scale,
                                        3.5 if blinking else 0.0)
            canvas = pygame.Rect((0, 0), card.size)
            if all(canvas.contains(rect) for rect in drawn):
                if pygame.display.get_surface() is not None:
                    sprite = sprite.convert_alpha()
            else:
                sprite = None
            self._hud_cards[key] = sprite
        return self._hud_cards[key]

    def _pill_sprite(self, label: str, pill: pygame.Rect, fill, scale: float) -> pygame.Surface | None:
        """
        El cartel del tiempo (sombra, tarjeta y texto) como sprite; solo cambia con el texto y el color.
        None si el texto se sale de la tarjeta (con pantallas muy pequeñas): se dibuja a mano.
        """
        key = (label, pill.size, fill, scale)
        sprite = self._pills.get(key)
        if sprite is None:
            if len(self._pills) >= 128:
                self._pills.clear()
            shadow = int(4 * scale)
            sprite = pygame.Surface((pill.w + shadow, pill.h + shadow), pygame.SRCALPHA)
            card = pygame.Rect((0, 0), pill.size)
            if card.contains(self._draw_pill(sprite, label, card, fill, scale)):
                if pygame.display.get_surface() is not None:
                    sprite = sprite.convert_alpha()
            else:
                sprite = None
            self._pills[key] = sprite
        return sprite

    def _draw_pill(self, surface: pygame.Surface, label: str, pill: pygame.Rect, fill,
                   scale: float) -> pygame.Rect:
        _draw_shadow_card(
            surface, pill, fill=fill,
            radius=pill.height // 2, shadow_offset=int(4 * scale),
            border_width=int(3 * scale),
        )
        text = self._font(int(20 * scale)).render(label, True, INK_DARK)
        text_rect = text.get_rect(center=pill.center)
        surface.blit(text, text_rect)
        return text_rect
