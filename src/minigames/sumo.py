from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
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
from src.minigames.collisions import BumpTracker, bounce, drive
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
CENTER: tuple[float, float] = (640.0, 400.0)
RING_RADIUS: float = 290.0
SPAWN_RADIUS: float = 175.0
SHRINK_START: float = 30.0
# Encoge hasta desaparecer, así que la partida siempre termina.
SHRINK_SPEED: float = 8.0

PLAYER_RADIUS: float = 24.0
# Mismo modelo que el fútbol, con menos frenado para que los golpes hagan deslizar.
PLAYER_MAX_SPEED: float = 240.0
PLAYER_ACCEL: float = 1200.0
PLAYER_BRAKE: float = 4.0  # frenado exponencial (1/s)
PLAYER_MASS: float = 1.0
RESTITUTION: float = 0.8
CHARGE_SPEED: float = 620.0
CHARGE_COOLDOWN: float = 1.5
CHARGE_TRAIL_TIME: float = 0.3
TRAIL_LENGTH: float = 0.18
PLANT_TIME: float = 0.8
PLANT_COOLDOWN: float = 2.5
PLANT_MASS_FACTOR: float = 3.0
PLANT_BRAKE: float = 20.0
MAX_SUBSTEP: float = 1.0 / 240.0
# La partida espera a que se vea caer al último.
FALL_ANIMATION: float = 0.7

FALL_HAPTIC: list[int] = [600]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
DIRECTIONS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}

RING_COLOR = (236, 206, 160)
RING_INNER_COLOR = (244, 220, 180)
RING_SIDE_COLOR = (168, 130, 96)
GHOST_COLOR = (206, 208, 214)
# Por debajo de esta escala el texto (con tamaño mínimo) se sale de las cajas de los sprites y no se
# recortaría igual: ahí se dibuja todo a mano.
_MIN_SPRITE_SCALE: float = 0.5

SUMO_INFO = MinigameInfo(
    id="sumo",
    title="¡Sumo en la Plataforma!",
    subtitle="¡Que no te echen!",
    instructions="Echa a los demás fuera del ring. Embiste con [A] y plántate con [B] para aguantar los golpes. A los 30 s el ring encoge. ¡Gana el último dentro!",
    controls_hint="Cruceta: Moverse | [A]: Embestir | [B]: Plantarse",
    duration=5.0,
)


@dataclass
class Wrestler:
    player: Player
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    direction: str = "none"
    facing: str = "right"  # última dirección, para embestir estando quieto
    charge_ready_at: float = 0.0
    charge_until: float = 0.0
    plant_ready_at: float = 0.0
    plant_until: float = 0.0
    eliminated_at: float | None = None
    fell: bool = False  # False si salió por desconexión
    trail: list[tuple[float, float, float]] = field(default_factory=list)  # (t, x, y)

    @property
    def alive(self) -> bool:
        return self.eliminated_at is None


class SumoMinigame(BaseMinigame):
    """Empujones dentro de un ring circular: gana el último que no se sale."""

    def __init__(
        self,
        info: MinigameInfo = SUMO_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Fondo y ring ya dibujados (ver _blit_scene). Se pueden apagar para compararlos píxel a píxel
        # con el dibujado completo (tests/test_sumo_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._backdrop: pygame.Surface | None = None
        self._backdrop_key: tuple | None = None
        self._scene: pygame.Surface | None = None
        self._scene_state: tuple[int, bool] = (0, False)  # radio del ring y franjas encendidas
        # Luchadores, tarjetas del marcador y carteles ya dibujados, por estado (ver _sprite).
        self._sprites: dict[tuple, Any] = {}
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
            self._decided_at: float | None = None
            self._finish_at = 0.0
            self._bumps = BumpTracker()
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self.wrestlers: dict[str, Wrestler] = {}
            for i, player in enumerate(self.players):
                angle = math.pi + 2.0 * math.pi * i / len(self.players)
                cos, sin = math.cos(angle), math.sin(angle)
                # Todos empiezan mirando al centro.
                if abs(cos) >= abs(sin):
                    facing = "left" if cos > 0 else "right"
                else:
                    facing = "up" if sin > 0 else "down"
                self.wrestlers[player.id] = Wrestler(
                    player,
                    CENTER[0] + SPAWN_RADIUS * cos,
                    CENTER[1] + SPAWN_RADIUS * sin,
                    facing=facing,
                )

    @property
    def ring_radius(self) -> float:
        now = self.elapsed if self._decided_at is None else self._decided_at
        return max(0.0, RING_RADIUS - max(0.0, now - SHRINK_START) * SHRINK_SPEED)

    def planted(self, wrestler: Wrestler) -> bool:
        return self.elapsed < wrestler.plant_until

    def charging(self, wrestler: Wrestler) -> bool:
        return self.elapsed < wrestler.charge_until

    def mass(self, wrestler: Wrestler) -> float:
        return PLAYER_MASS * (PLANT_MASS_FACTOR if self.planted(wrestler) else 1.0)

    def _alive(self) -> list[Wrestler]:
        return [w for w in self.wrestlers.values() if w.alive]

    def _decided(self) -> bool:
        return len(self._alive()) <= (1 if len(self.wrestlers) >= 2 else 0)

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            wrestler = self.wrestlers.get(player.id)
            if wrestler is None or not wrestler.alive or self._decided():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTIONS:
                    return False
                wrestler.direction = target
                if target != "none":
                    wrestler.facing = target
                return True
            if action in ("press", "button_down", "button"):
                if button == "a":
                    return self._charge(wrestler)
                if button == "b":
                    return self._plant(wrestler)
            return False

    def _charge(self, wrestler: Wrestler) -> bool:
        if self.planted(wrestler) or self.elapsed < wrestler.charge_ready_at:
            return False
        dx, dy = DIRECTIONS[wrestler.facing]
        wrestler.vx, wrestler.vy = dx * CHARGE_SPEED, dy * CHARGE_SPEED
        wrestler.charge_until = self.elapsed + CHARGE_TRAIL_TIME
        wrestler.charge_ready_at = self.elapsed + CHARGE_COOLDOWN
        self.sound_engine.play("jump")
        return True

    def _plant(self, wrestler: Wrestler) -> bool:
        if self.elapsed < wrestler.plant_ready_at:
            return False
        wrestler.plant_until = self.elapsed + PLANT_TIME
        wrestler.plant_ready_at = self.elapsed + PLANT_COOLDOWN
        wrestler.charge_until = 0.0
        self.sound_engine.play("click")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            wrestler = self.wrestlers.get(player_id)
            if wrestler is None or not wrestler.alive or self._decided():
                return
            wrestler.eliminated_at = self.elapsed
            self._check_decided()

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
            steps = math.ceil(dt / MAX_SUBSTEP - 1e-9)
            for _ in range(steps):
                self._step(dt / steps)
            for w in self.wrestlers.values():
                if w.alive and self.charging(w):
                    w.trail.append((self.elapsed, w.x, w.y))
                w.trail = [p for p in w.trail if self.elapsed - p[0] <= TRAIL_LENGTH]

    def _step(self, h: float) -> None:
        self.elapsed += h
        if self._decided():  # solo queda ver la caída; el ganador ya no se mueve
            return
        alive = self._alive()
        for w in alive:
            self._move(w, h)
        # Varias pasadas para que los grupos se separen bien.
        for _ in range(3):
            for i, a in enumerate(alive):
                for b in alive[i + 1:]:
                    self._collide(a, b)
        radius = self.ring_radius
        fallen = [w for w in alive if math.hypot(w.x - CENTER[0], w.y - CENTER[1]) > radius]
        for w in fallen:
            self._fall(w)
        if fallen:
            self._check_decided()

    def _move(self, w: Wrestler, h: float) -> None:
        planted = self.planted(w)
        drive(w, DIRECTIONS["none" if planted else w.direction], h, PLAYER_ACCEL,
              PLAYER_MAX_SPEED, PLANT_BRAKE if planted else PLAYER_BRAKE)

    def _collide(self, a: Wrestler, b: Wrestler) -> None:
        dist = math.hypot(b.x - a.x, b.y - a.y)
        a_id, b_id = a.player.id, b.player.id
        if self._bumps.update(a_id, b_id, dist, 2 * PLAYER_RADIUS, self.elapsed):
            self._sounds.append((a_id, "bump"))
            self._sounds.append((b_id, "bump"))
        bounce(a, b, 2 * PLAYER_RADIUS, 1.0 / self.mass(a), 1.0 / self.mass(b), RESTITUTION)

    def _fall(self, w: Wrestler) -> None:
        w.eliminated_at = self.elapsed
        w.fell = True
        w.direction = "none"
        w.trail = []
        self._finish_at = self.elapsed + FALL_ANIMATION
        self._haptics.append((w.player.id, list(FALL_HAPTIC)))
        self._sounds.append((w.player.id, "hit"))
        self.sound_engine.play("hit")

    def _check_decided(self) -> None:
        if self._decided_at is None and self._decided():
            self._decided_at = self.elapsed
            for w in self.wrestlers.values():
                w.direction = "none"

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self._decided() and self.elapsed >= self._finish_at

    def get_scores(self) -> list[PlayerScore]:
        """Por orden de eliminación: el superviviente primero."""
        with self._lock:
            def key(w: Wrestler) -> float:
                return math.inf if w.alive else w.eliminated_at

            ordered = sorted(self.wrestlers.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, w in enumerate(ordered):
                if i > 0 and key(w) < key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=w.player, round_score=points,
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
            sprites = self.scene_cache_enabled and s >= _MIN_SPRITE_SCALE

            def pt(x: float, y: float) -> tuple[int, int]:
                return int(ox + x * s), int(oy + y * s)

            if self.scene_cache_enabled:
                self._blit_scene(screen, w, h, s, pt)
            else:
                _draw_neobrutalist_background(screen, w, h)
                self._render_ring(screen, s, pt)
            for wrestler in self.wrestlers.values():
                if wrestler.fell:
                    self._render_fall(screen, wrestler, s, pt, now)
            alive = sorted(self._alive(), key=lambda o: o.y)
            for wrestler in alive:
                self._render_trail(screen, wrestler, s, pt)
            for wrestler in alive:
                self._render_wrestler(screen, wrestler, s, pt, now, sprites)
            self._render_hud(screen, s, now, sprites)
            self._render_sidebar(screen, s, pt, sprites)

    def _ring_state(self, s: float) -> tuple[int, bool]:
        """Radio del ring en píxeles y si las franjas de aviso están en la fase encendida."""
        radius = int(self.ring_radius * s)
        shrinking = self.elapsed >= SHRINK_START and self._decided_at is None
        return radius, shrinking and int(self.elapsed * 6) % 2 == 0

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, s: float, pt) -> None:
        """
        El fondo (727 círculos) y el ring (cinco círculos y 48 trapecios) son lo más caro de dibujar
        y solo cambian con el tamaño de la pantalla, el radio del ring (que encoge de a un píxel cada
        pocos fotogramas desde los 30 s) y el parpadeo de sus franjas: se dibujan una vez por valor y
        se copian de una vez. Los luchadores y el marcador se dibujan encima, como antes.
        """
        on_display = pygame.display.get_surface() is not None
        key = (w, h)
        if self._backdrop is None or self._backdrop_key != key:
            backdrop = pygame.Surface((w, h))
            if on_display:
                backdrop = backdrop.convert()
            _draw_neobrutalist_background(backdrop, w, h)
            self._backdrop, self._backdrop_key = backdrop, key
            self._scene = None
        radius, lit = self._ring_state(s)
        if radius < 2:  # sin ring no hay franjas que parpadeen
            radius, lit = 0, False
        if self._scene is None:
            self._scene = self._backdrop.copy()
            self._scene_state = (0, False)
        old_radius, old_lit = self._scene_state
        if (radius, lit) != self._scene_state:
            if radius >= 2 and radius == old_radius:
                # Solo cambió el parpadeo: las franjas y el borde se repintan encima, cubriendo
                # exactamente los mismos píxeles.
                self._render_ring_edge(self._scene, s, pt)
            else:
                if old_radius >= 2:
                    # El ring viejo solo ocupaba su caja: se restaura el fondo de ahí, no de todo.
                    cx, cy = pt(*CENTER)
                    m = int(4 * s) + 4
                    box = pygame.Rect(cx - old_radius - m, cy - old_radius - m,
                                      2 * (old_radius + m), 2 * (old_radius + m) + int(14 * s))
                    box = box.clip(self._scene.get_rect())
                    self._scene.blit(self._backdrop, box.topleft, box)
                self._render_ring(self._scene, s, pt)
            self._scene_state = (radius, lit)
        screen.blit(self._scene, (0, 0))

    def _render_ring(self, screen, s, pt) -> None:
        radius, _ = self._ring_state(s)
        if radius < 2:
            return
        cx, cy = pt(*CENTER)
        side = int(14 * s)
        pygame.draw.circle(screen, INK_DARK, (cx, cy + side), radius + int(4 * s))
        pygame.draw.circle(screen, RING_SIDE_COLOR, (cx, cy + side), radius)
        pygame.draw.circle(screen, RING_COLOR, (cx, cy), radius)
        pygame.draw.circle(screen, RING_INNER_COLOR, (cx, cy), int(radius * 0.6))
        pygame.draw.circle(screen, CARD_WHITE, (cx, cy), int(radius * 0.6), max(2, int(4 * s)))
        self._render_ring_edge(screen, s, pt)

    def _render_ring_edge(self, screen, s, pt) -> None:
        """Borde de advertencia a franjas (parpadea mientras el ring encoge) y contorno."""
        radius, lit = self._ring_state(s)
        if radius < 2:
            return
        cx, cy = pt(*CENTER)
        colors = (ACCENT_CORAL, CARD_WHITE) if lit else (ACCENT_YELLOW, INK_DARK)
        width = min(radius, int(16 * s))
        segments = 48
        for i in range(segments):
            a0, a1 = (2 * math.pi * n / segments for n in (i, i + 1))
            points = [(cx + math.cos(a) * r, cy + math.sin(a) * r)
                      for a, r in ((a0, radius), (a1, radius), (a1, radius - width), (a0, radius - width))]
            pygame.draw.polygon(screen, colors[i % 2], points)
        pygame.draw.circle(screen, INK_DARK, (cx, cy), radius, max(2, int(3 * s)))

    def _render_trail(self, screen, w: Wrestler, s, pt) -> None:
        if not w.trail:
            return
        size = int(PLAYER_RADIUS * s)
        ghost = pygame.Surface((size * 2 + 2, size * 2 + 2), pygame.SRCALPHA)
        for t, x, y in w.trail:
            fresh = max(0.0, 1.0 - (self.elapsed - t) / TRAIL_LENGTH)
            ghost.fill((0, 0, 0, 0))
            pygame.draw.circle(ghost, (*hex_to_rgb(w.player.color), int(30 + 90 * fresh)),
                               (size + 1, size + 1), int(size * (0.5 + 0.5 * fresh)))
            screen.blit(ghost, ghost.get_rect(center=pt(x, y)))

    def _render_wrestler(self, screen, w: Wrestler, s, pt, now, sprites: bool = False) -> None:
        cx, cy = pt(w.x, w.y)
        if sprites:
            sprite, dx, dy = self._wrestler_sprite(w, s, now)
            if self._fits(screen, sprite, cx + dx, cy + dy):
                screen.blit(sprite, (cx + dx, cy + dy))
                return
        self._draw_wrestler(screen, (cx, cy), w.player, self.planted(w), s, now)

    @staticmethod
    def _fits(screen: pygame.Surface, sprite: pygame.Surface, x: int, y: int) -> bool:
        """
        Los sprites solo valen si caben enteros en la pantalla: pygame recorta de otra manera las
        primitivas que se salen (a veces cambia un píxel del borde), así que el sprite que asoma
        se dibuja a mano.
        """
        w, h = sprite.get_size()
        return x >= 0 and y >= 0 and x + w <= screen.get_width() and y + h <= screen.get_height()

    def _draw_wrestler(self, surface, center, player: Player, planted: bool, s, now) -> None:
        cx, cy = center
        size = int(PLAYER_RADIUS * s)

        if planted:
            # Base ancha y ancla: se ve que ahora pesa mucho.
            pygame.draw.circle(surface, INK_DARK, (cx, cy), int(size * 1.55))
            pygame.draw.circle(surface, ACCENT_MINT, (cx, cy), int(size * 1.55) - max(2, int(3 * s)))
            for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                pygame.draw.line(surface, INK_DARK, (cx + dx * size, cy + dy * size),
                                 (cx + dx * size * 1.45, cy + dy * size * 1.45), max(3, int(6 * s)))
        draw_cute_avatar(surface, (cx, cy), size, color_hex=player.color,
                         shape=player.shape, is_pinging=False, t=now)

        name = self._font(int(12 * s)).render(player.name[:10], True, INK_DARK)
        tag = name.get_rect(midtop=(cx, cy + int(size * 1.3)))
        pygame.draw.rect(surface, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)),
                         border_radius=max(2, int(6 * s)))
        surface.blit(name, tag)

    def _new_sprite(self, size: tuple[int, int]) -> pygame.Surface:
        sprite = pygame.Surface(size, pygame.SRCALPHA)
        if pygame.display.get_surface() is not None:
            sprite = sprite.convert_alpha()
        return sprite

    def _anchored_sprite(self, left: int, top: int, right: int, bottom: int, draw) -> tuple:
        """
        Dibuja con `draw(superficie, (left, top))` sobre un lienzo transparente con esos márgenes
        alrededor del punto. Devuelve el sprite y su posición respecto al punto. Los márgenes se
        calculan a mano (recortar con get_bounding_rect cuesta ~10 ms por sprite en la Pi).
        """
        canvas = self._new_sprite((left + right, top + bottom))
        draw(canvas, (left, top))
        return canvas, -left, -top

    def _sprite(self, key: tuple, build):
        """El sprite de ese estado, dibujado una sola vez (la caché se vacía al pasar de 200)."""
        cached = self._sprites.get(key)
        if cached is None:
            if len(self._sprites) >= 200:
                self._sprites.clear()
            cached = self._sprites[key] = build()
        return cached

    def _wrestler_sprite(self, w: Wrestler, s: float, now: float) -> tuple:
        """
        Cada luchador (con su base si está plantado, el avatar y la placa del nombre) son una veintena
        de primitivas, un texto y una tarjeta, y solo cambian al plantarse o al parpadear el avatar:
        se dibujan una vez por estado.
        """
        player, planted = w.player, self.planted(w)
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = ("wrestler", s, player.name[:10], player.color, player.shape, planted, blinking)

        def build():
            size = int(PLAYER_RADIUS * s)
            text_w, text_h = self._font(int(12 * s)).size(player.name[:10])
            # Hasta dónde llegan la base (con las anclas) y el avatar (el más ancho, la estrella).
            reach = max(int(size * 1.55), int(size * 1.45) + int(6 * s), int(max(10, size) * 1.12) + 3) + 6
            wide = max(reach, text_w // 2 + int(4 * s) + 6)
            below = max(reach, int(size * 1.3) + text_h + int(2 * s) + 6)
            return self._anchored_sprite(
                wide, reach, wide, below,
                lambda surface, c: self._draw_wrestler(surface, c, player, planted, s, now),
            )

        return self._sprite(key, build)

    def _render_fall(self, screen, w: Wrestler, s, pt, now) -> None:
        """El eliminado sale despedido hacia fuera, girando y encogiendo."""
        progress = (self.elapsed - w.eliminated_at) / FALL_ANIMATION
        if progress >= 1.0:
            return
        dx, dy = w.x - CENTER[0], w.y - CENTER[1]
        dist = math.hypot(dx, dy) or 1.0
        away = 80.0 * progress
        cx, cy = pt(w.x + dx / dist * away, w.y + dy / dist * away + 60.0 * progress ** 2)
        size = int(PLAYER_RADIUS * s * (1.0 - 0.8 * progress))
        for i in range(4):
            angle = progress * 9.0 + i * math.pi / 2
            start = (cx + math.cos(angle) * size * 1.4, cy + math.sin(angle) * size * 1.4)
            end = (cx + math.cos(angle + 0.5) * size * 1.9, cy + math.sin(angle + 0.5) * size * 1.9)
            pygame.draw.line(screen, INK_DARK, start, end, max(2, int(3 * s)))
        draw_cute_avatar(screen, (cx, cy), max(3, size), color_hex=w.player.color,
                         shape=w.player.shape, is_pinging=False, t=now)

    def _render_hud(self, screen, s, now, sprites: bool = False) -> None:
        width = screen.get_width()
        wrestlers = list(self.wrestlers.values())
        count = max(1, len(wrestlers))
        gap = int(10 * s)
        card_w = min(int(200 * s), (width - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(64 * s)
        x = (width - (card_w * count + gap * (count - 1))) // 2
        for w in wrestlers:
            card = pygame.Rect(x, int(14 * s), card_w, card_h)
            x += card_w + gap
            if not sprites:
                self._draw_card(screen, card, w, s, now, only_full=False)
                continue
            sprite, dx, dy = self._card_sprite(w, s, card_w, card_h, now)
            if not self._fits(screen, sprite, card.x + dx, card.y + dy):
                self._draw_card(screen, card, w, s, now, only_full=False)
                continue
            screen.blit(sprite, (card.x + dx, card.y + dy))
            if w.alive:
                # Los medidores en recarga cambian en cada fotograma: se dibujan encima.
                for row, ready in enumerate(self._gauges_ready(w)):
                    if not ready:
                        self._draw_gauge(screen, card, w, row, s)

    def _gauges_ready(self, w: Wrestler) -> tuple[bool, bool]:
        return (self._gauge_charge(w.charge_ready_at, CHARGE_COOLDOWN) >= 1.0,
                self._gauge_charge(w.plant_ready_at, PLANT_COOLDOWN) >= 1.0)

    def _gauge_charge(self, ready_at: float, cooldown: float) -> float:
        return 1.0 - min(1.0, max(0.0, ready_at - self.elapsed) / cooldown)

    def _card_sprite(self, w: Wrestler, s: float, card_w: int, card_h: int, now: float) -> tuple:
        """
        La tarjeta (marco, avatar, nombre, rótulos y medidores llenos) solo cambia al caer el jugador,
        al parpadear el avatar o al llenarse un medidor: se dibuja una vez por estado. Cuatro tarjetas
        cuestan ~7 ms por fotograma en la Raspberry Pi 3B+.
        """
        player = w.player
        ready = self._gauges_ready(w) if w.alive else (False, False)
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = ("card", s, card_w, card_h, player.name[:9], player.color, player.shape,
               w.alive, ready, blinking)

        def build():
            # La sombra cae hacia abajo y a la derecha; «FUERA» puede asomar si la tarjeta es estrecha.
            shadow = max(2, int(3 * s)) + 6
            return self._anchored_sprite(
                6, 6, card_w + shadow + int(30 * s), card_h + shadow,
                lambda surface, origin: self._draw_card(
                    surface, pygame.Rect(origin[0], origin[1], card_w, card_h), w, s, now,
                    only_full=True, ready=ready),
            )

        return self._sprite(key, build)

    def _draw_card(self, surface, card: pygame.Rect, w: Wrestler, s, now,
                   only_full: bool, ready: tuple[bool, bool] = (False, False)) -> None:
        """
        La tarjeta de un jugador. Con `only_full` (el sprite) los medidores se dibujan solo si están
        llenos (`ready`), y el resto se dibuja a mano en cada fotograma.
        """
        _draw_shadow_card(surface, card, fill=CARD_WHITE if w.alive else DOT_CREAM,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))
        draw_cute_avatar(surface, (card.x + int(24 * s), card.centery), int(15 * s),
                         color_hex=w.player.color if w.alive else "#8D99AE",
                         shape=w.player.shape, is_pinging=False, t=now)
        text_x = card.x + int(46 * s)
        text_w = card.right - text_x - int(8 * s)
        name = self._font(int(13 * s)).render(w.player.name[:9], True, INK_DARK)
        surface.blit(name, (text_x, card.y + int(8 * s)),
                     pygame.Rect(0, 0, text_w, name.get_height()))
        if not w.alive:
            out = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
            surface.blit(out, (text_x, card.y + int(36 * s)))
            return
        # Recargas de la embestida (A) y de plantarse (B).
        for row, letter in enumerate("AB"):
            top = card.y + int((31 + 14 * row) * s)
            label = self._font(int(8 * s)).render(letter, True, INK_DARK)
            surface.blit(label, label.get_rect(midleft=(text_x, top + int(5 * s))))
            if not only_full or ready[row]:
                self._draw_gauge(surface, card, w, row, s)

    def _draw_gauge(self, surface, card: pygame.Rect, w: Wrestler, row: int, s) -> None:
        text_x = card.x + int(46 * s)
        text_w = card.right - text_x - int(8 * s)
        ready_at, cooldown = ((w.charge_ready_at, CHARGE_COOLDOWN), (w.plant_ready_at, PLANT_COOLDOWN))[row]
        top = card.y + int((31 + 14 * row) * s)
        bar = pygame.Rect(text_x + int(14 * s), top, text_w - int(14 * s), max(5, int(10 * s)))
        charge = self._gauge_charge(ready_at, cooldown)
        fill = bar.copy()
        fill.width = int(bar.width * charge)
        pygame.draw.rect(surface, GHOST_COLOR, bar)
        pygame.draw.rect(surface, ACCENT_MINT if charge >= 1.0 else ACCENT_YELLOW, fill)
        pygame.draw.rect(surface, INK_DARK, bar, max(1, int(2 * s)))

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill,
              sprites: bool = False) -> None:
        if not sprites:
            self._draw_pill(screen, text, center, size, s, fill)
            return
        key = ("pill", s, text, size, fill)

        def build():
            text_w, text_h = self._font(size).size(text)
            hx, hy = text_w // 2 + int(9 * s) + 6, text_h // 2 + int(6 * s) + 6
            shadow = max(2, int(3 * s)) + 6
            return self._anchored_sprite(
                hx, hy, hx + shadow, hy + shadow,
                lambda surface, c: self._draw_pill(surface, text, c, size, s, fill),
            )

        sprite, dx, dy = self._sprite(key, build)
        if self._fits(screen, sprite, center[0] + dx, center[1] + dy):
            screen.blit(sprite, (center[0] + dx, center[1] + dy))
        else:
            self._draw_pill(screen, text, center, size, s, fill)

    def _draw_pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill) -> None:
        surf = self._font(size).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(18 * s), int(12 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))

    def _render_sidebar(self, screen, s, pt, sprites: bool = False) -> None:
        self._pill(screen, f"Quedan {len(self._alive())}", pt(130, 140), int(18 * s), s, CARD_WHITE, sprites)
        left = SHRINK_START - self.elapsed
        if left > 0:
            self._pill(screen, f"Encoge en {math.ceil(left)}", pt(130, 190), int(16 * s), s, CARD_WHITE, sprites)
        else:
            self._pill(screen, "¡El ring encoge!", pt(130, 190), int(16 * s), s, ACCENT_CORAL, sprites)
        self._pill(screen, "[A] Embestir", pt(1150, 140), int(16 * s), s, CARD_WHITE, sprites)
        self._pill(screen, "[B] Plantarse", pt(1150, 190), int(16 * s), s, CARD_WHITE, sprites)
