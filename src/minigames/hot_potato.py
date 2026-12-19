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
    """Medio lado del cuadrado que contiene el avatar (la figura más ancha sobresale 1,12 radios)."""
    return int(max(10, radius) * 1.25) + 4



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
        # Dibujar con la capa y los sprites en caché; False dibuja todo a mano en cada fotograma y es
        # la referencia con la que las pruebas comparan píxeles (tests/test_hot_potato_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._hud_cards: dict[tuple, pygame.Surface | None] = {}
        self._avatars: dict[tuple, pygame.Surface] = {}
        self._tags: dict[str, tuple[tuple, pygame.Surface, tuple[int, int]]] = {}
        self._pills: dict[tuple, tuple[pygame.Surface, tuple[int, int]]] = {}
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

            if self.scene_cache_enabled:
                self._blit_scene(screen, w, h, s, pt)
            else:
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

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, s: float, pt) -> None:
        """
        El fondo (727 círculos) y la arena (tarjeta y 14 líneas) son lo primero que se dibuja y no
        cambian en toda la partida: se dibujan una vez en una capa y se copian de una vez. Solo la
        rehace un cambio de tamaño. Todo lo demás va encima, en el mismo orden que antes.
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

        self._draw_avatar(screen, (cx, cy), size, player.color, player.shape, now)

        if self.scene_cache_enabled and self._blit_tag(screen, runner, cx, cy, size, s, pt):
            return
        name = self._font(int(12 * s)).render(player.name[:10], True, INK_DARK)
        tag = name.get_rect(midtop=(cx, cy + int(size * 1.3)))
        if tag.bottom > pt(0, ARENA.bottom)[1]:  # pegado al borde de abajo, el nombre va encima
            tag.bottom = cy - int(size * 1.3)
        pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)),
                         border_radius=max(2, int(6 * s)))
        screen.blit(name, tag)

    def _draw_avatar(self, screen: pygame.Surface, center: tuple[int, int], radius: int,
                     color_hex: str, shape: str, now: float) -> None:
        """
        Un avatar como sprite: solo cambia con el color, la forma, el tamaño y el parpadeo. Se pega
        solo si cabe entero en la pantalla (pygame recorta distinto lo que se sale) y si se dibuja
        igual en cualquier posición; si no, se dibuja a mano.
        """
        if self.scene_cache_enabled and _avatar_translation_safe(shape, radius):
            half = _avatar_half(radius)
            topleft = (center[0] - half, center[1] - half)
            if screen.get_rect().contains(pygame.Rect(topleft, (2 * half, 2 * half))):
                blinking = (now % 3.6) > 3.45
                key = (color_hex, shape, radius, blinking)
                sprite = self._avatars.get(key)
                if sprite is None:
                    if len(self._avatars) >= 64:
                        self._avatars.clear()
                    # El margen se calcula a mano: get_bounding_rect cuesta ~10 ms por sprite en la Pi.
                    sprite = pygame.Surface((2 * half, 2 * half), pygame.SRCALPHA)
                    draw_cute_avatar(sprite, (half, half), radius, color_hex=color_hex, shape=shape,
                                     is_pinging=False, t=3.5 if blinking else 0.0)
                    if pygame.display.get_surface() is not None:
                        sprite = sprite.convert_alpha()
                    self._avatars[key] = sprite
                screen.blit(sprite, topleft)
                return
        draw_cute_avatar(screen, center, radius, color_hex=color_hex, shape=shape,
                         is_pinging=False, t=now)

    def _blit_tag(self, screen: pygame.Surface, runner: Runner, cx: int, cy: int, size: int, s,
                  pt) -> bool:
        """La placa del nombre como sprite (solo cambia con el nombre y el tamaño). False si no cabe."""
        font_size = int(12 * s)
        pad_x, pad_y, radius = int(8 * s), int(2 * s), max(2, int(6 * s))
        key = (runner.player.name[:10], max(10, font_size), pad_x, pad_y, radius)
        memo = self._tags.get(runner.player.id)
        if memo is None or memo[0] != key:
            name = self._font(font_size).render(runner.player.name[:10], True, INK_DARK)
            text = name.get_rect()
            outer = text.inflate(pad_x, pad_y)
            sprite = pygame.Surface(outer.size, pygame.SRCALPHA)
            pygame.draw.rect(sprite, CARD_WHITE, (0, 0, outer.w, outer.h), border_radius=radius)
            sprite.blit(name, (text.x - outer.x, text.y - outer.y))
            if pygame.display.get_surface() is not None:
                sprite = sprite.convert_alpha()
            memo = self._tags[runner.player.id] = (key, sprite, text.size)
        tag = pygame.Rect((0, 0), memo[2])
        tag.midtop = (cx, cy + int(size * 1.3))
        if tag.bottom > pt(0, ARENA.bottom)[1]:
            tag.bottom = cy - int(size * 1.3)
        outer = tag.inflate(pad_x, pad_y)
        if not screen.get_rect().contains(outer):
            return False
        screen.blit(memo[1], outer.topleft)
        return True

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
            sprite = (self._hud_card_sprite(screen, runner, card, fill_color, s, now)
                      if self.scene_cache_enabled else None)
            if sprite is not None:
                screen.blit(sprite, card.topleft)
            else:
                self._draw_hud_card(screen, runner, card, fill_color, s, now)
            if not runner.alive:
                continue
            text_x = card.x + int(46 * s)
            text_w = card.right - text_x - int(8 * s)
            # Barra de recarga del dash.
            bar = pygame.Rect(text_x, card.y + int(38 * s), text_w, max(5, int(11 * s)))
            charge = 1.0 - min(1.0, max(0.0, runner.dash_ready_at - self.elapsed) / DASH_COOLDOWN)
            fill = bar.copy()
            fill.width = int(bar.width * charge)
            pygame.draw.rect(screen, CARD_WHITE, bar)
            pygame.draw.rect(screen, ACCENT_MINT if charge >= 1.0 else ACCENT_YELLOW, fill)
            pygame.draw.rect(screen, hex_to_rgb(runner.player.color) if charge >= 1.0 else INK_DARK,
                             bar, max(1, int(2 * s)))

    def _draw_hud_card(self, surface: pygame.Surface, runner: Runner, card: pygame.Rect,
                       fill_color, s, now) -> list[pygame.Rect]:
        """
        La tarjeta del jugador sin la barra: marco, avatar, nombre y, si está fuera, "FUERA".
        Devuelve lo que ocupan el avatar y los textos (pueden salirse de la tarjeta si es muy pequeña).
        """
        _draw_shadow_card(surface, card, fill=fill_color,
                          radius=int(14 * s), shadow_offset=max(2, int(3 * s)),
                          border_width=max(2, int(3 * s)))
        center = (card.x + int(24 * s), card.centery)
        draw_cute_avatar(surface, center, int(15 * s),
                         color_hex=runner.player.color if runner.alive else "#8D99AE",
                         shape=runner.player.shape, is_pinging=False, t=now)
        half = _avatar_half(int(15 * s))
        text_x = card.x + int(46 * s)
        text_w = card.right - text_x - int(8 * s)
        name = self._font(int(13 * s)).render(runner.player.name[:9], True, INK_DARK)
        name_pos = (text_x, card.y + int(10 * s))
        surface.blit(name, name_pos, pygame.Rect(0, 0, text_w, name.get_height()))
        drawn = [pygame.Rect(center[0] - half, center[1] - half, 2 * half, 2 * half),
                 pygame.Rect(name_pos, (min(text_w, name.get_width()), name.get_height()))]
        if not runner.alive:
            out = self._font(int(12 * s)).render("FUERA", True, ACCENT_CORAL)
            out_pos = (text_x, card.y + int(36 * s))
            surface.blit(out, out_pos)
            drawn.append(pygame.Rect(out_pos, out.get_size()))
        return drawn

    def _hud_card_sprite(self, screen: pygame.Surface, runner: Runner, card: pygame.Rect, fill_color,
                         s, now) -> pygame.Surface | None:
        """
        La tarjeta (sin la barra, que cambia en cada fotograma) como sprite. Solo cambia con quién
        lleva la bomba y quién sigue en pie (el color de fondo), el parpadeo del avatar (la única
        parte que depende del tiempo) y el tamaño. Se pega solo si cabe entera en la pantalla
        (pygame recorta distinto lo que se sale) y si todo lo que se dibuja cabe en el lienzo (en
        tarjetas muy pequeñas el avatar y los textos se salen de la tarjeta), y si el avatar se
        dibuja igual en cualquier posición.
        """
        shadow = max(2, int(3 * s))
        size = (card.w + shadow, card.h + shadow)
        if not _avatar_translation_safe(runner.player.shape, int(15 * s)):
            return None
        if not screen.get_rect().contains(pygame.Rect(card.topleft, size)):
            return None
        blinking = (now % 3.6) > 3.45
        player = runner.player
        key = (s, card.size, fill_color, runner.alive, player.color, player.shape, player.name[:9],
               blinking)
        if key not in self._hud_cards:
            if len(self._hud_cards) >= 96:
                self._hud_cards.clear()
            sprite = pygame.Surface(size, pygame.SRCALPHA)
            drawn = self._draw_hud_card(sprite, runner, pygame.Rect((0, 0), card.size), fill_color, s,
                                        3.5 if blinking else 0.0)
            canvas = sprite.get_rect()
            if all(canvas.contains(rect) for rect in drawn):
                if pygame.display.get_surface() is not None:
                    sprite = sprite.convert_alpha()
            else:
                sprite = None
            self._hud_cards[key] = sprite
        return self._hud_cards[key]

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
        Solo cambia con el texto, el tamaño y el color. Los puntos de la tarjeta no dependen de
        dónde esté el centro, así que sirve en cualquier sitio.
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
        """Vivos y botón en los márgenes. Sin cronómetro: la mecha es secreta."""
        self._pill(screen, f"Quedan {len(self._alive())}", pt(62, 140), int(16 * s), s, CARD_WHITE)
        self._pill(screen, "[A] Dash", pt(1218, 140), int(14 * s), s, CARD_WHITE)
