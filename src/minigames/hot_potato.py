from __future__ import annotations

from dataclasses import dataclass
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
ARENA = pygame.Rect(128, 108, 1024, 576)

PLAYER_RADIUS: float = 22.0
MOVE_SPEED: float = 220.0
HOLDER_SPEED_FACTOR: float = 1.1
DASH_SPEED: float = 700.0
DASH_TIME: float = 0.16
DASH_COOLDOWN: float = 2.0
FUSE_MIN: float = 10.0
FUSE_MAX: float = 20.0
# Quien acaba de pasar la bomba no puede recibirla durante este tiempo.
IMMUNITY_TIME: float = 0.6
# Pausa tras cada explosión, con el eliminado en el centro.
ROUND_BREAK: float = 2.0
HURRY_TIME: float = 3.0
PULSE_INTERVAL: float = 1.0
# Paso máximo de simulación: dos dashes de frente no deben atravesarse.
MAX_STEP: float = 0.01

PULSE_HAPTIC: list[int] = [40]
BLAST_HAPTIC: list[int] = [600]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
DIRECTIONS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}

FLOOR_COLOR = (236, 230, 214)
FLOOR_LINE_COLOR = (222, 214, 194)
BOMB_RED = (230, 45, 55)

HOT_POTATO_INFO = MinigameInfo(
    id="hot_potato",
    title="¡Patata Caliente!",
    subtitle="¡Que no te explote!",
    instructions="Si llevas la bomba, toca a otro para pasársela antes de que explote. Huye o persigue con el dash de [A]. ¡Gana el último en pie!",
    controls_hint="Cruceta: Moverse | [A]: Dash",
    duration=5.0,
)


@dataclass
class Runner:
    player: Player
    x: float
    y: float
    direction: str = "none"
    facing: str = "right"  # última dirección, para hacer dash estando quieto
    dash_direction: str = "right"
    dash_until: float = 0.0
    dash_ready_at: float = 0.0
    immune_until: float = 0.0
    eliminated_at: float | None = None
    exploded: bool = False  # False si salió por desconexión

    @property
    def alive(self) -> bool:
        return self.eliminated_at is None


class HotPotatoMinigame(BaseMinigame):
    """Una bomba con mecha oculta que se pasa al tocarse: gana el último que queda."""

    def __init__(
        self,
        info: MinigameInfo = HOT_POTATO_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
        rng: random.Random | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        self._rng = rng if rng is not None else random.Random()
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
            self.holder_id: str | None = None
            self.fuse_remaining = 0.0
            self.blasted: Runner | None = None  # el último al que le explotó
            self._break_until = 0.0
            self._pulse_at = 0.0
            self._spark_phase = 0.0
            self._bumps = BumpTracker()
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self.runners: dict[str, Runner] = {}
            for i, player in enumerate(self.players):
                angle = math.pi + 2.0 * math.pi * i / len(self.players)
                self.runners[player.id] = Runner(
                    player,
                    ARENA.centerx + 340 * math.cos(angle),
                    ARENA.centery + 200 * math.sin(angle),
                )
            if self.runners:
                self._start_round()

    def _start_round(self) -> None:
        for runner in self.runners.values():
            runner.immune_until = 0.0
        self.blasted = None
        self.fuse_remaining = self._rng.uniform(FUSE_MIN, FUSE_MAX)
        self._give_bomb(self._rng.choice(self._alive()))

    def _give_bomb(self, runner: Runner) -> None:
        self.holder_id = runner.player.id
        self._pulse_at = self.elapsed  # el nuevo portador lo nota enseguida

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            runner = self.runners.get(player.id)
            if runner is None or not runner.alive or self.is_finished():
                return False
            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTIONS:
                    return False
                runner.direction = target
                if target != "none":
                    runner.facing = target
                return True
            if button == "a" and action in ("press", "button_down", "button"):
                return self._dash(runner)
            return False

    def _dash(self, runner: Runner) -> bool:
        if self.holder_id is None or self.elapsed < runner.dash_ready_at:
            return False
        runner.dash_direction = runner.facing
        runner.dash_until = self.elapsed + DASH_TIME
        runner.dash_ready_at = self.elapsed + DASH_COOLDOWN
        self.sound_engine.play("jump")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            runner = self.runners.get(player_id)
            if runner is None or not runner.alive:
                return
            runner.eliminated_at = self.elapsed
            if self.holder_id != player_id:
                if self._decided():
                    self.holder_id = None
                return
            self.holder_id = None
            if not self._decided():
                # La mecha sigue igual; la hereda el vivo más cercano.
                self._give_bomb(min(
                    self._alive(), key=lambda o: math.hypot(o.x - runner.x, o.y - runner.y)
                ))

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    # ------------------------------------------------------------------ simulación

    def dashing(self, runner: Runner) -> bool:
        return self.elapsed < runner.dash_until

    def immune(self, runner: Runner) -> bool:
        return self.elapsed < runner.immune_until

    def _alive(self) -> list[Runner]:
        return [r for r in self.runners.values() if r.alive]

    def _decided(self) -> bool:
        return len(self._alive()) <= (1 if len(self.runners) >= 2 else 0)

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            steps = math.ceil(dt / MAX_STEP - 1e-9)
            for _ in range(steps):
                self._step(dt / steps)

    def _step(self, dt: float) -> None:
        if self.is_finished():
            return
        self.elapsed += dt
        if self.holder_id is None:
            if not self._decided() and self.elapsed >= self._break_until:
                self._start_round()
            return
        self._move(dt)
        hurry = self.fuse_remaining <= HURRY_TIME
        self._spark_phase += dt * (30.0 if hurry else 9.0)
        if self.elapsed >= self._pulse_at:
            self._pulse_at = self.elapsed + PULSE_INTERVAL
            self._haptics.append((self.holder_id, list(PULSE_HAPTIC)))
        self.fuse_remaining -= dt
        if self.fuse_remaining <= 1e-9:
            self._explode()

    def _move(self, dt: float) -> None:
        runners = self._alive()
        for runner in runners:
            if self.dashing(runner):
                dx, dy = DIRECTIONS[runner.dash_direction]
                speed = DASH_SPEED
            else:
                dx, dy = DIRECTIONS[runner.direction]
                speed = MOVE_SPEED
                if runner.player.id == self.holder_id:
                    speed *= HOLDER_SPEED_FACTOR
            runner.x += dx * speed * dt
            runner.y += dy * speed * dt
            self._clamp(runner)

        passed = False
        for _ in range(4):
            for i, a in enumerate(runners):
                for b in runners[i + 1:]:
                    fastest = DASH_SPEED if self.dashing(a) or self.dashing(b) else MOVE_SPEED
                    distance = push_apart(a, b, 2 * PLAYER_RADIUS, fastest * dt)
                    a_id, b_id = a.player.id, b.player.id
                    if self._bumps.update(a_id, b_id, distance, 2 * PLAYER_RADIUS, self.elapsed):
                        self._sounds.append((a_id, "bump"))
                        self._sounds.append((b_id, "bump"))
                    # Solo cuenta el contacto si alguien empuja: dos quietos y
                    # pegados no se devuelven la bomba sin parar.
                    if not passed and distance < 2 * PLAYER_RADIUS - 0.01:
                        passed = self._try_pass(a, b)
            for runner in runners:
                self._clamp(runner)

    def _try_pass(self, a: Runner, b: Runner) -> bool:
        if b.player.id == self.holder_id:
            a, b = b, a
        if a.player.id != self.holder_id or self.immune(b):
            return False
        a.immune_until = self.elapsed + IMMUNITY_TIME
        self._give_bomb(b)
        self.sound_engine.play("click")
        return True

    @staticmethod
    def _clamp(runner: Runner) -> None:
        r = PLAYER_RADIUS
        runner.x = min(max(runner.x, ARENA.left + r), ARENA.right - r)
        runner.y = min(max(runner.y, ARENA.top + r), ARENA.bottom - r)

    def _explode(self) -> None:
        runner = self.runners[self.holder_id]
        runner.eliminated_at = self.elapsed
        runner.exploded = True
        runner.direction = "none"
        self.blasted = runner
        self.holder_id = None
        self._break_until = self.elapsed + ROUND_BREAK
        for other in self._alive():
            other.dash_until = 0.0
        self._haptics.append((runner.player.id, list(BLAST_HAPTIC)))
        self._sounds.append((runner.player.id, "hit"))
        self.sound_engine.play("explosion")

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            # Tras la última explosión se espera a que se vea.
            return self._decided() and self.elapsed >= self._break_until

    def get_scores(self) -> list[PlayerScore]:
        """Por orden de eliminación: el superviviente primero."""
        with self._lock:
            def key(r: Runner) -> float:
                return math.inf if r.alive else r.eliminated_at

            ordered = sorted(self.runners.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, runner in enumerate(ordered):
                if i > 0 and key(runner) < key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=runner.player, round_score=points,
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

            _draw_neobrutalist_background(screen, w, h)
            self._render_arena(screen, s, pt)
            holder = self.runners.get(self.holder_id)
            # El portador se dibuja el último para que la bomba quede encima.
            for runner in sorted(self._alive(), key=lambda r: (r is holder, r.y)):
                self._render_runner(screen, runner, s, pt, now)
            if holder is not None:
                self._render_bomb(screen, holder, s, pt)
            self._render_hud(screen, s, now)
            self._render_sidebar(screen, s, pt)
            if self.blasted is not None:
                self._render_blast(screen, self.blasted, s, pt, now)

    def _render_arena(self, screen, s, pt) -> None:
        frame = pygame.Rect(pt(*ARENA.topleft), (int(ARENA.width * s), int(ARENA.height * s)))
        _draw_shadow_card(screen, frame.inflate(int(12 * s), int(12 * s)), fill=FLOOR_COLOR,
                          radius=int(10 * s), shadow_offset=int(8 * s),
                          border_width=max(3, int(5 * s)))
        for x in range(ARENA.left + 64, ARENA.right, 64):
            pygame.draw.line(screen, FLOOR_LINE_COLOR, pt(x, ARENA.top + 2),
                             pt(x, ARENA.bottom - 2), max(1, int(2 * s)))
        for y in range(ARENA.top + 64, ARENA.bottom, 64):
            pygame.draw.line(screen, FLOOR_LINE_COLOR, pt(ARENA.left + 2, y),
                             pt(ARENA.right - 2, y), max(1, int(2 * s)))

    def _render_runner(self, screen, runner: Runner, s, pt, now) -> None:
        cx, cy = pt(runner.x, runner.y)
        player = runner.player
        size = int(PLAYER_RADIUS * s)
        holding = player.id == self.holder_id

        if self.dashing(runner):
            dx, dy = DIRECTIONS[runner.dash_direction]
            for side in (-1, 0, 1):
                start = (cx - dx * size * 1.5 + dy * side * size * 0.7,
                         cy - dy * size * 1.5 + dx * side * size * 0.7)
                end = (start[0] - dx * size * 1.2, start[1] - dy * size * 1.2)
                pygame.draw.line(screen, INK_DARK, start, end, max(2, int(4 * s)))
        if holding:
            pulse = 1.0 + 0.12 * math.sin(self.elapsed * 10)
            pygame.draw.circle(screen, ACCENT_CORAL, (cx, cy), int(size * 1.55 * pulse),
                               max(3, int(5 * s)))
        elif self.immune(runner):
            pygame.draw.circle(screen, CARD_WHITE, (cx, cy), int(size * 1.4), max(3, int(5 * s)))
            pygame.draw.circle(screen, INK_DARK, (cx, cy), int(size * 1.4), max(1, int(2 * s)))

        draw_cute_avatar(screen, (cx, cy), size, color_hex=player.color,
                         shape=player.shape, is_pinging=False, t=now)

        name = self._font(int(12 * s)).render(player.name[:10], True, INK_DARK)
        tag = name.get_rect(midtop=(cx, cy + int(size * 1.3)))
        if tag.bottom > pt(0, ARENA.bottom)[1]:  # pegado al borde de abajo, el nombre va encima
            tag.bottom = cy - int(size * 1.3)
        pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)),
                         border_radius=max(2, int(6 * s)))
        screen.blit(name, tag)

    def _render_bomb(self, screen, holder: Runner, s, pt) -> None:
        """La bomba sobre el portador. Nada en ella indica cuánto queda de mecha
        salvo en los últimos segundos, en los que chisporrotea y parpadea."""
        hurry = self.fuse_remaining <= HURRY_TIME
        # Pegada al borde de arriba, se coloca a un lado para no salirse.
        if holder.y - ARENA.top < 3.2 * PLAYER_RADIUS:
            side = -1 if holder.x > ARENA.centerx else 1
            x, y = holder.x + side * 2.0 * PLAYER_RADIUS, holder.y
        else:
            x, y = holder.x, holder.y - 2.0 * PLAYER_RADIUS
        cx, cy = pt(x, y)
        r = int(18 * s)
        red = hurry and int(self.fuse_remaining * 8) % 2 == 0
        pygame.draw.circle(screen, BOMB_RED if red else INK_DARK, (cx, cy), r)
        pygame.draw.circle(screen, INK_DARK, (cx, cy), r, max(2, int(3 * s)))
        pygame.draw.circle(screen, CARD_WHITE, (cx - r // 3, cy - r // 3), max(2, r // 4))
        tip = (cx + int(r * 1.3), cy - int(r * 1.3))
        pygame.draw.lines(screen, INK_DARK, False,
                          [(cx + r // 2, cy - r // 2), (cx + r, cy - int(r * 1.4)), tip],
                          max(2, int(4 * s)))
        rays = 8 if hurry else 5
        length = r * (0.9 if hurry else 0.6)
        for i in range(rays):
            angle = self._spark_phase + 2.0 * math.pi * i / rays
            reach = length * (1.0 if (i + int(self._spark_phase)) % 2 == 0 else 0.55)
            end = (tip[0] + math.cos(angle) * reach, tip[1] + math.sin(angle) * reach)
            pygame.draw.line(screen, ACCENT_CORAL if i % 2 else (255, 159, 28), tip, end,
                             max(2, int(3 * s)))
        pygame.draw.circle(screen, ACCENT_YELLOW, tip, max(2, int(5 * s)))

    def _render_blast(self, screen, runner: Runner, s, pt, now) -> None:
        """Explosión y eliminado en el centro durante la pausa entre rondas."""
        progress = max(0.0, (self.elapsed - runner.eliminated_at) / ROUND_BREAK)
        cx, cy = pt(*ARENA.center)
        grow = min(1.0, progress * 5)
        for radius, color in ((150, ACCENT_CORAL), (112, ACCENT_YELLOW), (72, CARD_WHITE)):
            points = []
            for i in range(24):
                reach = radius * grow * s * (1.0 if i % 2 == 0 else 0.72)
                angle = math.pi * i / 12 + progress * 0.6
                points.append((cx + math.cos(angle) * reach, cy + math.sin(angle) * reach))
            pygame.draw.polygon(screen, color, points)
            pygame.draw.polygon(screen, INK_DARK, points, max(2, int(3 * s)))
        draw_cute_avatar(screen, (cx, cy), int(40 * s), color_hex=runner.player.color,
                         shape=runner.player.shape, is_pinging=False, t=now)
        self._pill(screen, "¡BOOM!", pt(ARENA.centerx, ARENA.centery - 180), int(44 * s), s,
                   ACCENT_CORAL)
        self._pill(screen, f"{runner.player.name[:12]} queda fuera",
                   pt(ARENA.centerx, ARENA.centery + 180), int(26 * s), s, CARD_WHITE)

    def _render_hud(self, screen, s, now) -> None:
        w = screen.get_width()
        runners = list(self.runners.values())
        count = max(1, len(runners))
        gap = int(10 * s)
        card_w = min(int(200 * s), (w - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(62 * s)
        x = (w - (card_w * count + gap * (count - 1))) // 2
        for runner in runners:
            card = pygame.Rect(x, int(16 * s), card_w, card_h)
            x += card_w + gap
            holding = runner.player.id == self.holder_id
            fill_color = ACCENT_CORAL if holding else CARD_WHITE if runner.alive else DOT_CREAM
            _draw_shadow_card(screen, card, fill=fill_color,
                              radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                              border_width=max(2, int(3 * s)))
            draw_cute_avatar(screen, (card.x + int(24 * s), card.centery), int(15 * s),
                             color_hex=runner.player.color if runner.alive else "#8D99AE",
                             shape=runner.player.shape, is_pinging=False, t=now)
            text_x = card.x + int(46 * s)
            text_w = card.right - text_x - int(8 * s)
            name = self._font(int(13 * s)).render(runner.player.name[:9], True, INK_DARK)
            screen.blit(name, (text_x, card.y + int(10 * s)),
                        pygame.Rect(0, 0, text_w, name.get_height()))
            if not runner.alive:
                out = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
                screen.blit(out, (text_x, card.y + int(36 * s)))
                continue
            # Barra de recarga del dash.
            bar = pygame.Rect(text_x, card.y + int(38 * s), text_w, max(5, int(11 * s)))
            charge = 1.0 - min(1.0, max(0.0, runner.dash_ready_at - self.elapsed) / DASH_COOLDOWN)
            fill = bar.copy()
            fill.width = int(bar.width * charge)
            pygame.draw.rect(screen, CARD_WHITE, bar)
            pygame.draw.rect(screen, ACCENT_MINT if charge >= 1.0 else ACCENT_YELLOW, fill)
            pygame.draw.rect(screen, hex_to_rgb(runner.player.color) if charge >= 1.0 else INK_DARK,
                             bar, max(1, int(2 * s)))

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill) -> None:
        surf = self._font(size).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(18 * s), int(12 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))

    def _render_sidebar(self, screen, s, pt) -> None:
        """Vivos y botón en los márgenes. Sin cronómetro: la mecha es secreta."""
        self._pill(screen, f"Quedan {len(self._alive())}", pt(62, 140), int(16 * s), s, CARD_WHITE)
        self._pill(screen, "[A] Dash", pt(1218, 140), int(14 * s), s, CARD_WHITE)
