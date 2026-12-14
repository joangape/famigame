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
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Unidades lógicas de una pantalla de 1280x720.
LANES_WIDTH: float = 1248.0
MAX_LANE_WIDTH: float = 300.0
LANE_GAP: float = 6.0
LANE_TOP: float = 62.0
SKY_TOP: float = 164.0  # debajo del marcador de cada carril
SPAWN_Y: float = 152.0  # los objetos asoman por detrás del marcador
MOUTH_Y: float = 612.0
MOUTH_HEIGHT: float = 18.0
BASKET_HEIGHT: float = 46.0
GROUND_Y: float = 664.0
LANE_BOTTOM: float = 706.0

# Posiciones y anchos relativos al carril, para que la dificultad no dependa
# del número de jugadores.
BASKET_REL: float = 0.38
BASKET_SPEED: float = 0.9  # anchos de carril por segundo
POS_MIN: float = 0.14
POS_MAX: float = 0.86
ITEM_REL: float = 0.13  # radio de un objeto respecto al carril
MAX_ITEM_RADIUS: float = 24.0

DURATION: float = 45.0
FIRST_DROP: float = 0.6
# La lluvia acelera: caen más seguido y salen más rápido.
INTERVAL_START: float = 0.9
INTERVAL_END: float = 0.42
SPEED_START: float = 170.0
SPEED_END: float = 340.0
GRAVITY: float = 160.0
SUBSTEP: float = 1.0 / 120.0

FRUIT = "fruit"
GOLDEN = "golden"
BOMB = "bomb"
KINDS: tuple[str, ...] = (FRUIT, GOLDEN, BOMB)
KIND_WEIGHTS: tuple[int, ...] = (68, 8, 24)
POINTS: dict[str, int] = {FRUIT: 1, GOLDEN: 3, BOMB: -2}
STUN_TIME: float = 1.0
POPUP_TIME: float = 0.7

GOLDEN_HAPTIC: list[int] = [80]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

SKY_COLOR = (214, 238, 250)
GROUND_COLOR = (126, 190, 110)
BOMB_COLOR = (45, 47, 62)
GOLD = (255, 196, 0)
FRUIT_COLORS: tuple[tuple[int, int, int], ...] = ((230, 57, 70), (255, 140, 40), (132, 94, 194))
GREY = (141, 153, 174)

CATCHER_INFO = MinigameInfo(
    id="catcher",
    title="¡Recolector!",
    subtitle="¡Que no caiga nada!",
    instructions="Mueve tu cesta y recoge la fruta: +1, y la dorada +3. ¡Cuidado con las bombas! Quitan 2 puntos y te dejan aturdido 1 segundo. La lluvia es igual para todos y cada vez va más rápida.",
    controls_hint="Cruceta: Izquierda / Derecha",
    duration=5.0,
)


@dataclass(frozen=True)
class Drop:
    time: float
    pos: float  # posición horizontal dentro del carril, de 0 a 1
    kind: str
    speed: float  # velocidad de salida

    def y(self, elapsed: float) -> float:
        age = elapsed - self.time
        return SPAWN_Y + self.speed * age + 0.5 * GRAVITY * age * age


@dataclass
class Basket:
    player: Player
    x: float = 0.5  # centro, relativo al carril
    move: int = 0  # -1 izquierda, 1 derecha
    points: int = 0
    stunned_until: float = 0.0
    connected: bool = True
    popup: str = ""
    popup_at: float = -POPUP_TIME


def _fall_time(speed: float) -> float:
    """Segundos que tarda un objeto en llegar al suelo."""
    distance = GROUND_Y - SPAWN_Y
    return (math.sqrt(speed * speed + 2 * GRAVITY * distance) - speed) / GRAVITY


def build_rain(rng: random.Random) -> list[Drop]:
    """La secuencia de objetos de una partida; todos llegan al suelo antes del final."""
    rain: list[Drop] = []
    t = FIRST_DROP
    while True:
        progress = t / DURATION
        speed = SPEED_START + (SPEED_END - SPEED_START) * progress
        if t + _fall_time(speed) > DURATION:
            return rain
        kind = rng.choices(KINDS, KIND_WEIGHTS)[0]
        rain.append(Drop(t, rng.uniform(POS_MIN, POS_MAX), kind, speed))
        t += INTERVAL_START + (INTERVAL_END - INTERVAL_START) * progress


class CatcherMinigame(BaseMinigame):
    """
    Cada jugador recoge en su carril la misma lluvia de frutas y bombas:
    gana quien más puntos suma.
    """

    def __init__(
        self,
        info: MinigameInfo = CATCHER_INFO,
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
            self.rain = build_rain(self._rng)
            self.baskets = {p.id: Basket(p) for p in self.players}
            # Objetos que ya no caen en cada carril porque su cesta los recogió.
            self.caught: dict[str, set[int]] = {p.id: set() for p in self.players}
            self._first_live = 0  # primer objeto que aún no ha llegado al suelo
            self._finished = False
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self._cues: set[str] = set()  # sonidos de la tele pendientes

    @property
    def lane_width(self) -> float:
        """Ancho visible de un carril, sin la separación con el siguiente."""
        return self._lane_pitch - LANE_GAP

    @property
    def _lane_pitch(self) -> float:
        return min(MAX_LANE_WIDTH, LANES_WIDTH / max(1, len(self.players)))

    def lane_left(self, index: int) -> float:
        pitch = self._lane_pitch
        return 640.0 - pitch * len(self.players) / 2 + index * pitch + LANE_GAP / 2

    @property
    def item_radius(self) -> float:
        return min(MAX_ITEM_RADIUS, self.lane_width * ITEM_REL)

    def stunned(self, basket: Basket) -> bool:
        return self.elapsed < basket.stunned_until

    def live_drops(self) -> list[tuple[int, Drop]]:
        """Los objetos que están en el aire, con su índice en la secuencia."""
        drops: list[tuple[int, Drop]] = []
        for i in range(self._first_live, len(self.rain)):
            drop = self.rain[i]
            if drop.time > self.elapsed:
                break
            if drop.y(self.elapsed) < GROUND_Y:
                drops.append((i, drop))
        return drops

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if action not in ("direction", "direction_change") and direction is None:
            return False
        target = (direction or "none").lower()
        if target not in ("left", "right", "up", "down", "none"):
            return False
        with self._lock:
            basket = self.baskets.get(player.id)
            if basket is None or self.is_finished():
                return False
            basket.connected = True  # quien volvió tras caerse el Wi-Fi sigue jugando
            # Arriba y abajo no mueven la cesta, pero sueltan izquierda/derecha.
            basket.move = {"left": -1, "right": 1}.get(target, 0)
            return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            basket = self.baskets.get(player_id)
            if basket is None or not basket.connected or self.is_finished():
                return
            basket.connected = False
            basket.move = 0
            remaining = sum(b.connected for b in self.baskets.values())
            if remaining <= (1 if len(self.baskets) >= 2 else 0):
                self._finished = True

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
            if self.is_finished() or not self.baskets:
                return
            steps = max(1, math.ceil(dt / SUBSTEP - 1e-9))
            for _ in range(steps):
                self._step(dt / steps)
            # Uno de cada clase por fotograma: con ocho cestas se amontonarían.
            for name in self._cues:
                self.sound_engine.play(name)
            self._cues.clear()

    def _step(self, dt: float) -> None:
        self.elapsed += dt
        width, side = self.lane_width, self.item_radius * 1.7
        half = BASKET_REL / 2
        while (self._first_live < len(self.rain)
               and self.rain[self._first_live].y(self.elapsed) >= GROUND_Y
               and self.rain[self._first_live].time <= self.elapsed):
            self._first_live += 1
        drops = self.live_drops()
        for basket in self.baskets.values():
            if not basket.connected or self.stunned(basket):
                continue  # aturdida: ni se mueve ni recoge
            basket.x = min(1.0 - half, max(half, basket.x + basket.move * BASKET_SPEED * dt))
            # En coordenadas del carril, iguales para todos.
            mouth = pygame.FRect((basket.x - half) * width, MOUTH_Y,
                                 BASKET_REL * width, MOUTH_HEIGHT)
            caught = self.caught[basket.player.id]
            for i, drop in drops:
                if i in caught:
                    continue
                item = pygame.FRect(0, 0, side, side)
                item.center = (drop.pos * width, drop.y(self.elapsed))
                if mouth.colliderect(item):
                    caught.add(i)
                    self._collect(basket, drop.kind)
                    if drop.kind == BOMB:
                        break

    def _collect(self, basket: Basket, kind: str) -> None:
        points = POINTS[kind]
        basket.points += points
        basket.popup = f"{points:+d}"
        basket.popup_at = self.elapsed
        pid = basket.player.id
        if kind == BOMB:
            basket.stunned_until = self.elapsed + STUN_TIME
            self._sounds.append((pid, "hit"))
            self._cues.add("explosion")
        elif kind == GOLDEN:
            self._haptics.append((pid, list(GOLDEN_HAPTIC)))
            self._cues.add("score")
        else:
            self._cues.add("click")

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self._finished or self.elapsed >= DURATION - 1e-9

    def get_scores(self) -> list[PlayerScore]:
        """Por puntos recogidos; quien se ha desconectado queda el último y sin puntos."""
        with self._lock:
            def key(b: Basket) -> tuple[bool, int]:
                return b.connected, b.points if b.connected else 0

            ordered = sorted(self.baskets.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, basket in enumerate(ordered):
                if i > 0 and key(basket) < key(ordered[i - 1]):
                    rank = i + 1
                points = 0
                if basket.connected and rank <= len(TIERED_BASE_SCORES):
                    points = TIERED_BASE_SCORES[rank - 1]
                scores.append(PlayerScore(player=basket.player, round_score=points,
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
            self._render_header(screen, s, pt)
            drops = self.live_drops()
            for index, basket in enumerate(self.baskets.values()):
                self._render_lane(screen, index, basket, drops, s, pt, now)

    def _render_header(self, screen, s, pt) -> None:
        left = max(0, math.ceil(DURATION - self.elapsed - 1e-9))
        self._pill(screen, f"{left} s", pt(640, 32), 22, s,
                   ACCENT_CORAL if left <= 10 else CARD_WHITE)
        # Leyenda: qué vale cada cosa.
        for i, (kind, text) in enumerate(((FRUIT, "+1"), (GOLDEN, "+3"), (BOMB, "-2"))):
            x = 60 + i * 100
            self._draw_item(screen, kind, pt(x, 32), 15 * s, 0)
            self._pill(screen, text, pt(x + 40, 32), 15, s, CARD_WHITE)
        self._pill(screen, "Cruceta: izquierda / derecha", pt(1110, 32), 15, s, CARD_WHITE)

    def _render_lane(self, screen, index: int, basket: Basket, drops, s, pt, now) -> None:
        width = self.lane_width
        x = self.lane_left(index)
        left, top = pt(x, LANE_TOP)
        right, bottom = pt(x + width, LANE_BOTTOM)
        lane = pygame.Rect(left, top, right - left, bottom - top)
        radius = int(10 * s)
        pygame.draw.rect(screen, SKY_COLOR if basket.connected else DOT_CREAM, lane,
                         border_radius=radius)
        ground = pygame.Rect(left, pt(0, GROUND_Y)[1], lane.width, bottom - pt(0, GROUND_Y)[1])
        pygame.draw.rect(screen, GROUND_COLOR if basket.connected else GREY, ground,
                         border_bottom_left_radius=radius, border_bottom_right_radius=radius)

        sky_top = pt(0, SKY_TOP)[1]
        previous = screen.get_clip()
        screen.set_clip(pygame.Rect(left, sky_top, lane.width, bottom - sky_top))
        caught = self.caught[basket.player.id]
        for i, drop in drops:
            if i not in caught:
                center = pt(x + drop.pos * width, drop.y(self.elapsed))
                self._draw_item(screen, drop.kind, center, self.item_radius * s, i)
        screen.set_clip(previous)

        self._render_basket(screen, basket, x, s, pt, now)
        self._render_score(screen, basket, lane, sky_top, s, now)
        pygame.draw.rect(screen, INK_DARK, lane, max(2, int(3 * s)), border_radius=radius)

        age = self.elapsed - basket.popup_at
        if 0.0 <= age < POPUP_TIME:
            good = not basket.popup.startswith("-")
            self._pill(screen, basket.popup,
                       pt(x + basket.x * width, MOUTH_Y - 46 - 40 * age), 22, s,
                       ACCENT_YELLOW if good else ACCENT_CORAL)

    def _render_score(self, screen, basket: Basket, lane: pygame.Rect, sky_top, s, now) -> None:
        """Marcador en la cabecera del carril: avatar, nombre y puntos."""
        player = basket.player
        header = pygame.Rect(lane.x, lane.y, lane.width, sky_top - lane.y)
        pygame.draw.rect(screen, CARD_WHITE, header,
                         border_top_left_radius=int(10 * s), border_top_right_radius=int(10 * s))
        pygame.draw.line(screen, INK_DARK, header.bottomleft, header.bottomright,
                         max(2, int(3 * s)))
        draw_cute_avatar(screen, (header.centerx, header.y + int(22 * s)), int(14 * s),
                         color_hex=player.color if basket.connected else "#8D99AE",
                         shape=player.shape, is_pinging=False, t=now)
        room = header.width - int(8 * s)
        name = self._font(int(13 * s)).render(player.name[:10], True, INK_DARK)
        area = pygame.Rect(0, 0, min(room, name.get_width()), name.get_height())
        screen.blit(name, area.move(header.centerx - area.width // 2, header.y + int(40 * s)),
                    area)
        points = self._font(int(30 * s)).render(str(basket.points), True, INK_DARK)
        screen.blit(points, points.get_rect(center=(header.centerx, header.y + int(78 * s))))

    def _render_basket(self, screen, basket: Basket, x: float, s, pt, now) -> None:
        width = self.lane_width
        stunned = basket.connected and self.stunned(basket)
        center = x + basket.x * width
        if stunned:
            center += math.sin(self.elapsed * 40) * 3
        half = BASKET_REL * width / 2
        color = hex_to_rgb(basket.player.color) if basket.connected else GREY
        body = [pt(center - half, MOUTH_Y), pt(center + half, MOUTH_Y),
                pt(center + half * 0.72, MOUTH_Y + BASKET_HEIGHT),
                pt(center - half * 0.72, MOUTH_Y + BASKET_HEIGHT)]
        line = max(2, int(3 * s))
        pygame.draw.polygon(screen, color, body)
        pygame.draw.polygon(screen, INK_DARK, body, line)
        pygame.draw.line(screen, INK_DARK, pt(center - half, MOUTH_Y),
                         pt(center + half, MOUTH_Y), max(3, int(7 * s)))
        draw_cute_avatar(screen, pt(center, MOUTH_Y + BASKET_HEIGHT * 0.55),
                         int(min(15, half * 0.6) * s), color_hex=basket.player.color
                         if basket.connected else "#8D99AE",
                         shape=basket.player.shape, is_pinging=False, t=now)
        if stunned:
            # Estrellitas girando sobre la cesta.
            for i in range(3):
                angle = self.elapsed * 7 + i * math.tau / 3
                star = pt(center + math.cos(angle) * half * 0.8,
                          MOUTH_Y - 16 + math.sin(angle) * 7)
                pygame.draw.circle(screen, ACCENT_YELLOW, star, max(3, int(6 * s)))
                pygame.draw.circle(screen, INK_DARK, star, max(3, int(6 * s)), max(1, int(2 * s)))

    def _draw_item(self, screen, kind: str, center: tuple[int, int], radius: float,
                   index: int) -> None:
        cx, cy = center
        r = max(5, int(radius))
        line = max(2, int(r * 0.14))
        if kind == BOMB:
            pygame.draw.circle(screen, BOMB_COLOR, (cx, cy + r // 8), r)
            pygame.draw.circle(screen, CARD_WHITE, (cx - r // 3, cy - r // 6), max(2, r // 5))
            tip = (cx + int(r * 0.8), cy - int(r * 1.15))
            pygame.draw.line(screen, INK_DARK, (cx + r // 4, cy - int(r * 0.7)), tip, line + 1)
            pygame.draw.circle(screen, ACCENT_CORAL, tip, max(2, int(r * 0.34)))
            pygame.draw.circle(screen, ACCENT_YELLOW, tip, max(1, int(r * 0.18)))
            return
        if kind == GOLDEN:
            # Estrella dorada, con una forma distinta a la de la fruta normal.
            points = []
            for i in range(10):
                angle = -math.pi / 2 + i * math.pi / 5
                reach = r * (1.35 if i % 2 == 0 else 0.66)
                points.append((cx + math.cos(angle) * reach, cy + math.sin(angle) * reach))
            pygame.draw.polygon(screen, GOLD, points)
            pygame.draw.polygon(screen, INK_DARK, points, line)
            pygame.draw.circle(screen, CARD_WHITE, (cx - r // 5, cy - r // 5), max(2, r // 5))
            return
        color = FRUIT_COLORS[index % len(FRUIT_COLORS)]
        pygame.draw.circle(screen, color, (cx, cy), r)
        pygame.draw.circle(screen, INK_DARK, (cx, cy), r, line)
        pygame.draw.circle(screen, CARD_WHITE, (cx - r // 3, cy - r // 3), max(2, r // 5))
        pygame.draw.line(screen, INK_DARK, (cx, cy - r), (cx + r // 6, cy - int(r * 1.45)), line)
        pygame.draw.ellipse(screen, ACCENT_MINT,
                            (cx + r // 6, cy - int(r * 1.5), int(r * 0.8), int(r * 0.45)))

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill) -> None:
        surf = self._font(int(size * s)).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(16 * s), int(10 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))
