from __future__ import annotations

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
    DOT_CREAM,
    INK_DARK,
    _draw_shadow_card,
    _star_points,
    draw_cute_avatar,
    get_scale_factor,
)
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Distancias y velocidades en unidades lógicas de una pantalla de 1280 de ancho.
TRACK_WIDTH: float = 1280.0
START_X: float = 90.0
FINISH_X: float = 1200.0
BELT_SPEED: float = 170.0
RUN_SPEED: float = 210.0  # avance neto: RUN_SPEED - BELT_SPEED
PLAYER_WIDTH: float = 36.0
OBSTACLE_WIDTH: float = 30.0
SPAWN_X: float = TRACK_WIDTH + OBSTACLE_WIDTH
FIRST_OBSTACLE_X: float = 640.0

MATCH_DURATION: float = 45.0
SPAWN_INTERVAL_START: float = 2.2
SPAWN_INTERVAL_END: float = 1.1
JUMP_DURATION: float = 0.75
DUCK_DURATION: float = 0.75
STUN_DURATION: float = 1.0
# Fracción de la altura máxima del salto a partir de la cual se libra un obstáculo bajo.
JUMP_CLEARANCE: float = 0.3
TRIP_HAPTIC_PATTERN: list[int] = [80]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

_MIN_CACHED_SCALE: float = 0.25  # escala mínima (ancho/1280, alto/720) con la que se usan las cachés
_BELT_STEP: float = 60.0  # separación de las franjas de la cinta, en unidades lógicas

LOW = "low"
HIGH = "high"

TREADMILL_DASH_INFO = MinigameInfo(
    id="treadmill_dash",
    title="¡Carrera en la Cinta!",
    subtitle="¡El primero en llegar a la meta gana!",
    instructions="Salta las cajas con [A] y agáchate bajo las vigas con [B]. ¡Si tropiezas, la cinta te arrastra!",
    controls_hint="[A] o Arriba: Saltar | [B] o Abajo: Agacharse",
    duration=MATCH_DURATION,
)


@dataclass
class Runner:
    player: Player
    x: float = START_X
    jump_time: float = 0.0  # segundos restantes de salto
    duck_time: float = 0.0
    stun_time: float = 0.0
    trips: int = 0
    finished: bool = False
    connected: bool = True

    @property
    def jump_height(self) -> float:
        """Altura actual del salto, de 0 (suelo) a 1 (punto más alto)."""
        if self.jump_time <= 0.0:
            return 0.0
        p = 1.0 - self.jump_time / JUMP_DURATION
        return max(0.0, 4.0 * p * (1.0 - p))


@dataclass
class Obstacle:
    kind: str
    x: float
    hit_ids: set[str] = field(default_factory=set)


class TreadmillDashMinigame(BaseMinigame):
    """
    Carrera sobre una cinta que va hacia atrás. Cada jugador corre por su carril
    y esquiva los mismos obstáculos saltando o agachándose.
    """

    def __init__(
        self,
        info: MinigameInfo = TREADMILL_DASH_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con las capas en caché; False dibuja todo a mano en cada fotograma y es la
        # referencia con la que las pruebas comparan píxeles (tests/test_treadmill_dash_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._cached: bool = False  # si el último render usó las cachés
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._belt_strips: dict[tuple, pygame.Surface] = {}
        self._avatars: dict[tuple, tuple[pygame.Surface, int, int]] = {}
        self._labels: dict[str, tuple[tuple, pygame.Surface, tuple[int, int]]] = {}
        self._timer: tuple[tuple, pygame.Surface | None] | None = None
        super().__init__(
            info=info,
            players=players or [],
            screen_size=screen_size,
            sound_engine=sound_engine,
        )

    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        with self._lock:
            self.players = list(players)
            self.screen_size = screen_size
            self.elapsed = 0.0
            self.spawn_timer = 0.0
            self.obstacles: list[Obstacle] = [Obstacle(LOW, FIRST_OBSTACLE_X)]
            self.runners: dict[str, Runner] = {p.id: Runner(player=p) for p in self.players}
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            runner = self.runners.get(player.id)
            if runner is None or not runner.connected or self.is_finished():
                return False

            if action in ("direction", "direction_change") or direction is not None:
                move = {"up": "jump", "down": "duck"}.get((direction or "").lower())
            elif action in ("press", "button_down", "button"):
                move = {"a": "jump", "b": "duck"}.get(button or "")
            else:
                move = None

            if move is None or runner.stun_time > 0.0:
                return False
            if runner.jump_time > 0.0 or runner.duck_time > 0.0:
                return False

            if move == "jump":
                runner.jump_time = JUMP_DURATION
                self.sound_engine.play("jump")
            else:
                runner.duck_time = DUCK_DURATION
                self.sound_engine.play("click")
            return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            runner = self.runners.get(player_id)
            if runner is not None:
                runner.connected = False

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    def spawn_obstacle(self, kind: str | None = None, x: float = SPAWN_X) -> Obstacle:
        with self._lock:
            obstacle = Obstacle(kind or random.choice((LOW, HIGH)), x)
            self.obstacles.append(obstacle)
            return obstacle

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt

            for obstacle in self.obstacles:
                obstacle.x -= BELT_SPEED * dt
            self.obstacles = [o for o in self.obstacles if o.x > -OBSTACLE_WIDTH]

            progress = min(1.0, self.elapsed / MATCH_DURATION)
            interval = SPAWN_INTERVAL_START + (SPAWN_INTERVAL_END - SPAWN_INTERVAL_START) * progress
            self.spawn_timer += dt
            if self.spawn_timer >= interval:
                self.spawn_timer -= interval
                self.spawn_obstacle()

            for runner in self.runners.values():
                if not runner.connected:
                    continue
                runner.jump_time = max(0.0, runner.jump_time - dt)
                runner.duck_time = max(0.0, runner.duck_time - dt)
                if runner.stun_time > 0.0:
                    runner.stun_time = max(0.0, runner.stun_time - dt)
                    runner.x = max(START_X, runner.x - BELT_SPEED * dt)
                    continue
                runner.x += (RUN_SPEED - BELT_SPEED) * dt
                self._check_trip(runner)
                if runner.stun_time <= 0.0 and runner.x >= FINISH_X:
                    runner.x = FINISH_X
                    runner.finished = True

    def _check_trip(self, runner: Runner) -> None:
        reach = (PLAYER_WIDTH + OBSTACLE_WIDTH) / 2.0
        for obstacle in self.obstacles:
            if runner.player.id in obstacle.hit_ids or abs(obstacle.x - runner.x) > reach:
                continue
            if obstacle.kind == LOW and runner.jump_height >= JUMP_CLEARANCE:
                continue
            if obstacle.kind == HIGH and runner.duck_time > 0.0:
                continue
            obstacle.hit_ids.add(runner.player.id)
            runner.stun_time = STUN_DURATION
            runner.jump_time = runner.duck_time = 0.0
            runner.trips += 1
            self._haptics.append((runner.player.id, list(TRIP_HAPTIC_PATTERN)))
            self._sounds.append((runner.player.id, "hit"))
            self.sound_engine.play("hit")
            return

    def is_finished(self) -> bool:
        with self._lock:
            if self.elapsed >= MATCH_DURATION:
                return True
            active = [r for r in self.runners.values() if r.connected]
            return not active or any(r.finished for r in active)

    def get_scores(self) -> list[PlayerScore]:
        """Clasifica por distancia; quien se desconectó queda al final sin puntos."""
        with self._lock:

            def key(r: Runner) -> tuple[bool, int]:
                return (r.connected, round(r.x))

            ordered = sorted(self.runners.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, runner in enumerate(ordered):
                if i > 0 and key(runner) < key(ordered[i - 1]):
                    rank = i + 1
                points = 0
                if runner.connected and rank <= len(TIERED_BASE_SCORES):
                    points = TIERED_BASE_SCORES[rank - 1]
                scores.append(
                    PlayerScore(player=runner.player, round_score=points, total_score=points, rank=rank)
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
            sx = w / TRACK_WIDTH
            # Por debajo de este tamaño los carriles son tan bajos que el contenido de uno invade al
            # siguiente, y entonces importa el orden de dibujo carril a carril: se dibuja todo a mano.
            cached = self.scene_cache_enabled and scale >= _MIN_CACHED_SCALE
            self._cached = cached
            if cached:
                self._blit_scene(screen, w, h, scale)
            else:
                _draw_neobrutalist_background(screen, w, h)

            for runner, lane in self._lanes(w, h, scale):
                if cached:
                    self._render_lane_cached(screen, runner, lane, sx, scale, now)
                else:
                    self._render_lane(screen, runner, lane, sx, scale, now)
            self._render_timer(screen, scale)

    def _lanes(self, w: int, h: int, scale: float) -> list[tuple[Runner, pygame.Rect]]:
        top = int(96 * scale)
        count = max(1, len(self.runners))
        lane_h = min(int(170 * scale), (h - top - int(12 * scale)) // count)
        y = top + (h - top - int(12 * scale) - lane_h * count) // 2
        lanes = []
        for runner in self.runners.values():
            lanes.append((runner, pygame.Rect(0, y, w, lane_h)))
            y += lane_h
        return lanes

    @staticmethod
    def _lane_geometry(lane: pygame.Rect, scale: float) -> tuple[int, int, pygame.Rect, int, pygame.Rect, int]:
        """Unidad, grosor del borde, cinta, suelo, tarjeta y lado de las casillas de la meta."""
        unit = min(int(lane.height * 0.45), int(64 * scale))
        border = max(2, int(3 * scale))
        belt = pygame.Rect(lane.x, lane.bottom - int(lane.height * 0.28), lane.width, int(lane.height * 0.2))
        card = lane.inflate(-int(12 * scale), -int(6 * scale))
        cell = max(4, int(9 * scale))
        return unit, border, belt, belt.top, card, cell

    def _draw_finish(self, surface: pygame.Surface, card: pygame.Rect, belt: pygame.Rect, border: int,
                     cell: int, sx: float) -> None:
        """Meta ajedrezada."""
        finish = int((FINISH_X + PLAYER_WIDTH / 2) * sx)
        for row, cy in enumerate(range(card.top + border, belt.top, cell)):
            for col in range(2):
                color = INK_DARK if (row + col) % 2 == 0 else ACCENT_YELLOW
                pygame.draw.rect(surface, color, (finish + col * cell, cy, cell, min(cell, belt.top - cy)))

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, scale: float) -> None:
        """
        El fondo (727 círculos), las tarjetas de los carriles y la meta ajedrezada no cambian durante
        la partida: se dibujan una vez en una capa y se copian de una vez. Solo la rehace un cambio de
        tamaño o de quién sigue conectado (cambia el color de su tarjeta).
        """
        runners = tuple(r.connected for r in self.runners.values())
        key = (w, h, runners)
        if self._scene is None or self._scene_key != key:
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            _draw_neobrutalist_background(scene, w, h)
            sx = w / TRACK_WIDTH
            for runner, lane in self._lanes(w, h, scale):
                _, border, belt, _, card, cell = self._lane_geometry(lane, scale)
                _draw_shadow_card(
                    scene, card, fill=CARD_WHITE if runner.connected else DOT_CREAM,
                    radius=int(12 * scale), shadow_offset=max(1, int(2 * scale)), border_width=border,
                )
                self._draw_finish(scene, card, belt, border, cell, sx)
            self._scene, self._scene_key = scene, key
        screen.blit(self._scene, (0, 0))

    def _render_lane_cached(
        self,
        screen: pygame.Surface,
        runner: Runner,
        lane: pygame.Rect,
        sx: float,
        scale: float,
        now: float,
    ) -> None:
        unit, border, belt, ground, card, _ = self._lane_geometry(lane, scale)

        stripes = self._belt_stripes(sx)
        if belt.x == 0 and screen.get_rect().contains(belt):
            screen.blit(self._belt_strip(belt, border, stripes), belt.topleft)
        else:  # la tira solo vale si cabe: pygame recorta distinto las primitivas que se salen
            self._draw_belt(screen, belt, border, stripes)

        self._render_obstacles(screen, sx, scale, ground, unit, border, card)
        self._render_runner(screen, runner, int(runner.x * sx), ground, unit, scale, now)
        self._render_label(screen, runner, card, scale)

    def _belt_stripes(self, sx: float) -> tuple[int, ...]:
        """Posición en x de cada franja de la cinta, a la velocidad real de la cinta."""
        offset = (self.elapsed * BELT_SPEED) % _BELT_STEP
        xs = []
        x = -offset
        while x < TRACK_WIDTH:
            xs.append(int(x * sx))
            x += _BELT_STEP
        return tuple(xs)

    @staticmethod
    def _draw_belt(surface: pygame.Surface, belt: pygame.Rect, border: int, stripes: tuple[int, ...]) -> None:
        pygame.draw.rect(surface, (92, 96, 120), belt)
        for px in stripes:
            pygame.draw.line(surface, DOT_CREAM, (px + belt.height // 2, belt.top), (px, belt.bottom - 1), border)
        pygame.draw.rect(surface, INK_DARK, belt, width=border)

    def _belt_strip(self, belt: pygame.Rect, border: int, stripes: tuple[int, ...]) -> pygame.Surface:
        """
        La cinta (relleno, franjas y borde) en una de sus posiciones. Las franjas van de a píxel, así
        que hay una cantidad pequeña de posiciones distintas (60 a 1280 de ancho) y cada una se dibuja
        una vez. Los carriles comparten el mismo tamaño de cinta, así que comparten las tiras.
        """
        key = (belt.size, border, stripes)
        strip = self._belt_strips.get(key)
        if strip is None:
            if len(self._belt_strips) >= 256:
                self._belt_strips.clear()
            strip = pygame.Surface(belt.size)
            if pygame.display.get_surface() is not None:
                strip = strip.convert()
            self._draw_belt(strip, pygame.Rect((0, 0), belt.size), border, stripes)
            self._belt_strips[key] = strip
        return strip

    def _render_lane(
        self,
        screen: pygame.Surface,
        runner: Runner,
        lane: pygame.Rect,
        sx: float,
        scale: float,
        now: float,
    ) -> None:
        """Dibujo completo, a mano, de un carril: la referencia de las cachés."""
        unit, border, belt, ground, card, cell = self._lane_geometry(lane, scale)

        _draw_shadow_card(
            screen, card, fill=CARD_WHITE if runner.connected else DOT_CREAM,
            radius=int(12 * scale), shadow_offset=max(1, int(2 * scale)), border_width=border,
        )

        # Cinta: las franjas se desplazan a la velocidad real de la cinta.
        pygame.draw.rect(screen, (92, 96, 120), belt)
        step = 60.0
        offset = (self.elapsed * BELT_SPEED) % step
        x = -offset
        while x < TRACK_WIDTH:
            px = int(x * sx)
            pygame.draw.line(screen, DOT_CREAM, (px + belt.height // 2, belt.top), (px, belt.bottom - 1), border)
            x += step
        pygame.draw.rect(screen, INK_DARK, belt, width=border)

        self._draw_finish(screen, card, belt, border, cell, sx)
        self._render_obstacles(screen, sx, scale, ground, unit, border, card)
        self._render_runner(screen, runner, int(runner.x * sx), ground, unit, scale, now)
        self._render_label(screen, runner, card, scale)

    def _render_obstacles(
        self, screen: pygame.Surface, sx: float, scale: float, ground: int, unit: int, border: int,
        card: pygame.Rect,
    ) -> None:
        ow = int(OBSTACLE_WIDTH * sx)
        for obstacle in self.obstacles:
            left = int(obstacle.x * sx) - ow // 2
            if obstacle.kind == LOW:
                box = pygame.Rect(left, ground - int(unit * 0.34), ow, int(unit * 0.34))
                pygame.draw.rect(screen, ACCENT_CORAL, box)
                pygame.draw.line(screen, INK_DARK, box.topleft, box.bottomright, border)
            else:
                box = pygame.Rect(left, card.top + border, ow, ground - int(unit * 0.62) - card.top - border)
                pygame.draw.rect(screen, ACCENT_YELLOW, box)
                for stripe in range(box.bottom - border, box.top, -max(8, int(16 * scale))):
                    pygame.draw.line(screen, INK_DARK, (box.left, stripe), (box.right - 1, stripe), border)
            pygame.draw.rect(screen, INK_DARK, box, width=border)

    def _render_label(self, screen: pygame.Surface, runner: Runner, card: pygame.Rect, scale: float) -> None:
        done = int(100 * (runner.x - START_X) / (FINISH_X - START_X))
        text = f"{runner.player.number}. {runner.player.name[:10]}  {max(0, min(100, done))}%"
        font = self._font(int(14 * scale))
        if self._cached:
            # La placa solo cambia cuando cambia el porcentaje (cada ~0,3 s): se guarda la última de
            # cada jugador, que ya acota la caché.
            pad_x, pad_y = int(8 * scale), int(2 * scale)
            key = (text, int(14 * scale), pad_x, pad_y)
            memo = self._labels.get(runner.player.id)
            if memo is None or memo[0] != key:
                label = font.render(text, True, INK_DARK)
                tag = label.get_rect()
                outer = tag.inflate(pad_x, pad_y)
                tag.topleft = (tag.x - outer.x, tag.y - outer.y)
                sprite = pygame.Surface(outer.size, pygame.SRCALPHA)
                pygame.draw.rect(sprite, CARD_WHITE, (0, 0, outer.w, outer.h), border_radius=6)
                sprite.blit(label, tag)
                if pygame.display.get_surface() is not None:
                    sprite = sprite.convert_alpha()
                memo = self._labels[runner.player.id] = (key, sprite, tag.size)
            sprite = memo[1]
            # La placa se coloca como la tarjeta de texto: su esquina es card + (10, 6) y la placa
            # sobresale (pad // 2) por cada lado.
            tag = pygame.Rect((0, 0), memo[2])
            tag.topleft = (card.x + int(10 * scale), card.y + int(6 * scale))
            outer = tag.inflate(pad_x, pad_y)
            if screen.get_rect().contains(outer):
                screen.blit(sprite, outer.topleft)
                return
        label = font.render(text, True, INK_DARK)
        tag = label.get_rect(topleft=(card.x + int(10 * scale), card.y + int(6 * scale)))
        pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * scale), int(2 * scale)), border_radius=6)
        screen.blit(label, tag)

    def _render_runner(
        self,
        screen: pygame.Surface,
        runner: Runner,
        cx: int,
        ground: int,
        unit: int,
        scale: float,
        now: float,
    ) -> None:
        radius = max(8, int(unit * 0.44))
        stunned = runner.stun_time > 0.0
        lift = int(runner.jump_height * unit * 0.75)  # sin salirse del carril
        if not stunned and lift == 0 and runner.duck_time <= 0.0:
            lift = int(abs(math.sin(self.elapsed * 14.0 + runner.player.number)) * 4 * scale)

        side = radius * 4
        ducking = runner.duck_time > 0.0
        color_hex = runner.player.color if runner.connected else "#8D99AE"
        center_y = ground - radius - lift
        if ducking:
            center_y = ground - radius // 2
        if self._cached:
            sprite, ox, oy = self._avatar_sprite(color_hex, runner.player.shape, radius, now, ducking)
            full = pygame.Rect(0, 0, side, side // 2 if ducking else side)
            full.center = (cx, center_y)
            screen.blit(sprite, (full.x + ox, full.y + oy))
        else:
            sprite = pygame.Surface((side, side), pygame.SRCALPHA)
            draw_cute_avatar(
                sprite, (side // 2, side // 2), radius,
                color_hex=color_hex, shape=runner.player.shape, is_pinging=False, t=now,
            )
            if ducking:
                sprite = pygame.transform.smoothscale(sprite, (side, side // 2))
            screen.blit(sprite, sprite.get_rect(center=(cx, center_y)))

        if stunned:
            for i in range(3):
                angle = now * 6.0 + i * 2.0 * math.pi / 3.0
                points = _star_points(
                    int(cx + math.cos(angle) * radius),
                    int(center_y - radius - math.sin(angle) * radius * 0.25),
                    max(4, int(8 * scale)), max(2, int(3 * scale)), 5,
                )
                pygame.draw.polygon(screen, ACCENT_YELLOW, points)
                pygame.draw.polygon(screen, INK_DARK, points, width=1)

    def _avatar_sprite(
        self, color_hex: str, shape: str, radius: int, now: float, ducking: bool
    ) -> tuple[pygame.Surface, int, int]:
        """
        El avatar (con el aplastado de agacharse ya aplicado) recortado a lo que ocupa, más su posición
        respecto a la esquina del lienzo completo. Solo cambia con el color, la forma, el tamaño, el
        parpadeo (la única parte que depende del tiempo) y si se agacha. Los márgenes se calculan a mano:
        get_bounding_rect cuesta ~10 ms por sprite en la Pi.
        """
        blinking = (now % 3.6) > 3.45
        key = (color_hex, shape, radius, blinking, ducking)
        cached = self._avatars.get(key)
        if cached is None:
            if len(self._avatars) >= 200:
                self._avatars.clear()
            side = radius * 4
            canvas = pygame.Surface((side, side), pygame.SRCALPHA)
            draw_cute_avatar(
                canvas, (side // 2, side // 2), radius,
                color_hex=color_hex, shape=shape, is_pinging=False, t=3.5 if blinking else 0.0,
            )
            height = side
            if ducking:
                canvas = pygame.transform.smoothscale(canvas, (side, side // 2))
                height = side // 2
            half = int(max(10, radius) * 1.25) + 4  # la figura más ancha sobresale 1,12 radios
            crop = pygame.Rect(0, 0, 2 * half, 2 * half if not ducking else half + 2).clip(
                pygame.Rect(0, 0, side, height))
            crop.center = (side // 2, height // 2)
            sprite = canvas.subsurface(crop).copy()
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            cached = self._avatars[key] = (sprite, crop.x, crop.y)
        return cached

    def _render_timer(self, screen: pygame.Surface, scale: float) -> None:
        remaining = max(0.0, MATCH_DURATION - self.elapsed)
        pill = pygame.Rect(0, 0, int(360 * scale), int(50 * scale))
        pill.midtop = (screen.get_width() // 2, int(20 * scale))
        fill = ACCENT_CORAL if remaining <= 10.0 else ACCENT_MINT
        shadow = int(4 * scale)
        message = f"¡Llega a la meta!  {math.ceil(remaining)}s"
        covered = pygame.Rect(pill.x, pill.y, pill.w + shadow, pill.h + shadow)
        if self._cached and screen.get_rect().contains(covered):
            # Cambia una vez por segundo: el cartel entero (sombra, tarjeta y texto) se dibuja una vez
            # por valor y se guarda el último.
            key = (message, fill, pill.size, shadow, int(3 * scale), int(21 * scale))
            if self._timer is None or self._timer[0] != key:
                sprite = pygame.Surface((pill.w + shadow, pill.h + shadow), pygame.SRCALPHA)
                local = pygame.Rect(0, 0, pill.w, pill.h)
                _draw_shadow_card(
                    sprite, local, fill=fill, radius=local.height // 2, shadow_offset=shadow,
                    border_width=int(3 * scale),
                )
                text = self._font(int(21 * scale)).render(message, True, INK_DARK)
                text_rect = text.get_rect(center=local.center)
                if local.contains(text_rect):
                    sprite.blit(text, text_rect)
                    if pygame.display.get_surface() is not None:
                        sprite = sprite.convert_alpha()
                else:  # en pantallas diminutas el texto se sale del cartel y el lienzo lo recortaría
                    sprite = None
                self._timer = (key, sprite)
            if self._timer[1] is not None:
                screen.blit(self._timer[1], pill.topleft)
                return
        _draw_shadow_card(
            screen, pill, fill=fill, radius=pill.height // 2, shadow_offset=shadow,
            border_width=int(3 * scale),
        )
        text = self._font(int(21 * scale)).render(message, True, INK_DARK)
        screen.blit(text, text.get_rect(center=pill.center))
