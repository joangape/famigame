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
            _draw_neobrutalist_background(screen, w, h)

            top = int(96 * scale)
            count = max(1, len(self.runners))
            lane_h = min(int(170 * scale), (h - top - int(12 * scale)) // count)
            y = top + (h - top - int(12 * scale) - lane_h * count) // 2
            for runner in self.runners.values():
                self._render_lane(screen, runner, pygame.Rect(0, y, w, lane_h), sx, scale, now)
                y += lane_h
            self._render_timer(screen, scale)

    def _render_lane(
        self,
        screen: pygame.Surface,
        runner: Runner,
        lane: pygame.Rect,
        sx: float,
        scale: float,
        now: float,
    ) -> None:
        unit = min(int(lane.height * 0.45), int(64 * scale))
        border = max(2, int(3 * scale))
        belt = pygame.Rect(lane.x, lane.bottom - int(lane.height * 0.28), lane.width, int(lane.height * 0.2))
        ground = belt.top

        card = lane.inflate(-int(12 * scale), -int(6 * scale))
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

        # Meta ajedrezada.
        cell = max(4, int(9 * scale))
        finish = int((FINISH_X + PLAYER_WIDTH / 2) * sx)
        for row, cy in enumerate(range(card.top + border, belt.top, cell)):
            for col in range(2):
                color = INK_DARK if (row + col) % 2 == 0 else ACCENT_YELLOW
                pygame.draw.rect(screen, color, (finish + col * cell, cy, cell, min(cell, belt.top - cy)))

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

        self._render_runner(screen, runner, int(runner.x * sx), ground, unit, scale, now)

        done = int(100 * (runner.x - START_X) / (FINISH_X - START_X))
        label = self._font(int(14 * scale)).render(
            f"{runner.player.number}. {runner.player.name[:10]}  {max(0, min(100, done))}%", True, INK_DARK
        )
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
        sprite = pygame.Surface((side, side), pygame.SRCALPHA)
        draw_cute_avatar(
            sprite, (side // 2, side // 2), radius,
            color_hex=runner.player.color if runner.connected else "#8D99AE",
            shape=runner.player.shape, is_pinging=False, t=now,
        )
        center_y = ground - radius - lift
        if runner.duck_time > 0.0:
            sprite = pygame.transform.smoothscale(sprite, (side, side // 2))
            center_y = ground - radius // 2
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

    def _render_timer(self, screen: pygame.Surface, scale: float) -> None:
        remaining = max(0.0, MATCH_DURATION - self.elapsed)
        pill = pygame.Rect(0, 0, int(360 * scale), int(50 * scale))
        pill.midtop = (screen.get_width() // 2, int(20 * scale))
        _draw_shadow_card(
            screen, pill, fill=ACCENT_CORAL if remaining <= 10.0 else ACCENT_MINT,
            radius=pill.height // 2, shadow_offset=int(4 * scale), border_width=int(3 * scale),
        )
        text = self._font(int(21 * scale)).render(
            f"¡Llega a la meta!  {math.ceil(remaining)}s", True, INK_DARK
        )
        screen.blit(text, text.get_rect(center=pill.center))
