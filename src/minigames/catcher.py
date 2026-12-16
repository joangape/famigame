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
        # Dibujar con la capa en caché; False dibuja todo a mano en cada fotograma y es la
        # referencia con la que las pruebas comparan píxeles (tests/test_catcher_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._scene_boxes: list[pygame.Rect] = []
        self._texts: dict[tuple, pygame.Surface] = {}
        self._avatars: dict[tuple, pygame.Surface] = {}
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

    def _avatar(self, screen: pygame.Surface, center: tuple[int, int], radius: int, color_hex: str,
                shape: str, now: float) -> None:
        """
        Un avatar como sprite: solo cambia con el color, la forma, el tamaño y el parpadeo. Se pega solo
        si cabe entero en la pantalla (pygame recorta distinto lo que se sale) y si se dibuja igual en
        cualquier posición; si no, se dibuja a mano.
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

    def _text(self, size: int, text: str) -> pygame.Surface:
        """El texto ya dibujado: solo cambia con los puntos y el cronómetro, así que se guarda."""
        if not self.scene_cache_enabled:
            return self._font(size).render(text, True, INK_DARK)
        key = (max(10, size), text)
        surf = self._texts.get(key)
        if surf is None:
            if len(self._texts) >= 256:
                self._texts.clear()
            surf = self._texts[key] = self._font(size).render(text, True, INK_DARK)
        return surf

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

            cached = self.scene_cache_enabled and self._blit_scene(screen, w, h, s, pt)
            if not cached:
                _draw_neobrutalist_background(screen, w, h)
                self._render_header(screen, s, pt)
            drops = self.live_drops()
            for index, basket in enumerate(self.baskets.values()):
                self._render_lane(screen, index, basket, drops, s, pt, now, cached)

    def _time_left(self) -> int:
        return max(0, math.ceil(DURATION - self.elapsed - 1e-9))

    def _render_timer(self, screen, s, pt) -> None:
        left = self._time_left()
        self._pill(screen, f"{left} s", pt(640, 32), 22, s,
                   ACCENT_CORAL if left <= 10 else CARD_WHITE)

    def _render_legend(self, screen, s, pt, boxes: list[pygame.Rect] | None = None) -> None:
        """Leyenda: qué vale cada cosa. Con `boxes`, anota lo que ocupa cada elemento."""
        for i, (kind, text) in enumerate(((FRUIT, "+1"), (GOLDEN, "+3"), (BOMB, "-2"))):
            x = 60 + i * 100
            self._draw_item(screen, kind, pt(x, 32), 15 * s, 0)
            self._pill(screen, text, pt(x + 40, 32), 15, s, CARD_WHITE, boxes)
        self._pill(screen, "Cruceta: izquierda / derecha", pt(1110, 32), 15, s, CARD_WHITE, boxes)

    def _render_header(self, screen, s, pt) -> None:
        self._render_timer(screen, s, pt)
        self._render_legend(screen, s, pt)

    def _lane_rects(self, index: int, s, pt) -> tuple[float, pygame.Rect, pygame.Rect, int]:
        """El carril, su suelo y la y donde acaba el marcador (en píxeles), y la x lógica del carril."""
        width = self.lane_width
        x = self.lane_left(index)
        left, top = pt(x, LANE_TOP)
        right, bottom = pt(x + width, LANE_BOTTOM)
        lane = pygame.Rect(left, top, right - left, bottom - top)
        ground_top = pt(0, GROUND_Y)[1]
        ground = pygame.Rect(left, ground_top, lane.width, bottom - ground_top)
        return x, lane, ground, pt(0, SKY_TOP)[1]

    @staticmethod
    def _draw_lane_base(surface: pygame.Surface, lane: pygame.Rect, ground: pygame.Rect,
                        connected: bool, s) -> None:
        """El cielo y el suelo del carril (gris si el jugador se ha desconectado)."""
        radius = int(10 * s)
        pygame.draw.rect(surface, SKY_COLOR if connected else DOT_CREAM, lane, border_radius=radius)
        pygame.draw.rect(surface, GROUND_COLOR if connected else GREY, ground,
                         border_bottom_left_radius=radius, border_bottom_right_radius=radius)

    @staticmethod
    def _draw_lane_header(surface: pygame.Surface, lane: pygame.Rect, sky_top: int, s) -> pygame.Rect:
        """La tarjeta blanca del marcador, en lo alto del carril."""
        header = pygame.Rect(lane.x, lane.y, lane.width, sky_top - lane.y)
        pygame.draw.rect(surface, CARD_WHITE, header,
                         border_top_left_radius=int(10 * s), border_top_right_radius=int(10 * s))
        return header

    def _scene_ok(self, s, pt) -> bool:
        """Los carriles no se pisan entre sí (a escalas diminutas el orden de dibujo importaría)."""
        previous = None
        for index in range(len(self.baskets)):
            lane = self._lane_rects(index, s, pt)[1]
            if previous is not None and lane.left <= previous.right:
                return False
            previous = lane
        return True

    def _blit_scene(self, screen: pygame.Surface, w: int, h: int, s: float, pt) -> bool:
        """
        El fondo (727 círculos), la leyenda, el cielo, el suelo y la tarjeta del marcador de cada carril
        solo cambian con el tamaño y con quién sigue conectado: se dibujan una vez en una capa y se copian
        de una vez. El cronómetro, que cambia cada segundo, se dibuja encima; en el original iba debajo
        de la leyenda y de los carriles, así que si sus cajas se tocan (pantallas diminutas) se devuelve
        False y se dibuja todo a mano.
        """
        flags = tuple(b.connected for b in self.baskets.values())
        key = (w, h, len(self.players), flags)
        if self._scene is None or self._scene_key != key:
            if not self._scene_ok(s, pt):
                self._scene = self._scene_key = None
                return False
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            boxes: list[pygame.Rect] = []
            _draw_neobrutalist_background(scene, w, h)
            self._render_legend(scene, s, pt, boxes)
            for index, connected in enumerate(flags):
                _, lane, ground, sky_top = self._lane_rects(index, s, pt)
                self._draw_lane_base(scene, lane, ground, connected, s)
                self._draw_lane_header(scene, lane, sky_top, s)
                boxes.append(lane.inflate(8, 8))
            self._scene, self._scene_key, self._scene_boxes = scene, key, boxes
        if self._scene is None:
            return False
        timer = self._text(int(22 * s), f"{self._time_left()} s")
        extent = timer.get_rect(center=pt(640, 32)).inflate(int(16 * s), int(10 * s))
        extent = extent.union(extent.move(max(2, int(3 * s)), max(2, int(3 * s)))).inflate(4, 4)
        if extent.collidelist(self._scene_boxes) >= 0:
            return False
        screen.blit(self._scene, (0, 0))
        self._render_timer(screen, s, pt)
        return True

    def _render_lane(self, screen, index: int, basket: Basket, drops, s, pt, now,
                     cached: bool = False) -> None:
        """
        Dibuja un carril. Con `cached` el cielo, el suelo y la tarjeta del marcador ya están en la capa.
        Lo que se sale de un carril (la cesta aturdida tiembla, el aviso de puntos es ancho) cae en la
        separación entre carriles: en el original el carril siguiente lo tapaba, y con la capa no hace falta
        porque no llega (las pruebas lo comprueban con miles de estados y tamaños).
        """
        width = self.lane_width
        x, lane, ground, sky_top = self._lane_rects(index, s, pt)
        left, bottom = lane.left, lane.bottom
        radius = int(10 * s)
        if not cached:
            self._draw_lane_base(screen, lane, ground, basket.connected, s)

        previous = screen.get_clip()
        screen.set_clip(pygame.Rect(left, sky_top, lane.width, bottom - sky_top))
        caught = self.caught[basket.player.id]
        for i, drop in drops:
            if i not in caught:
                center = pt(x + drop.pos * width, drop.y(self.elapsed))
                self._draw_item(screen, drop.kind, center, self.item_radius * s, i)
        screen.set_clip(previous)

        self._render_basket(screen, basket, x, s, pt, now)
        self._render_score(screen, basket, lane, sky_top, s, now, card=not cached)
        pygame.draw.rect(screen, INK_DARK, lane, max(2, int(3 * s)), border_radius=radius)

        age = self.elapsed - basket.popup_at
        if 0.0 <= age < POPUP_TIME:
            good = not basket.popup.startswith("-")
            self._pill(screen, basket.popup,
                       pt(x + basket.x * width, MOUTH_Y - 46 - 40 * age), 22, s,
                       ACCENT_YELLOW if good else ACCENT_CORAL)

    def _render_score(self, screen, basket: Basket, lane: pygame.Rect, sky_top, s, now,
                      card: bool = True) -> None:
        """Marcador en la cabecera del carril: avatar, nombre y puntos."""
        player = basket.player
        if card:
            header = self._draw_lane_header(screen, lane, sky_top, s)
        else:  # la tarjeta ya está en la capa
            header = pygame.Rect(lane.x, lane.y, lane.width, sky_top - lane.y)
        pygame.draw.line(screen, INK_DARK, header.bottomleft, header.bottomright,
                         max(2, int(3 * s)))
        self._avatar(screen, (header.centerx, header.y + int(22 * s)), int(14 * s),
                     player.color if basket.connected else "#8D99AE", player.shape, now)
        room = header.width - int(8 * s)
        name = self._text(int(13 * s), player.name[:10])
        area = pygame.Rect(0, 0, min(room, name.get_width()), name.get_height())
        screen.blit(name, area.move(header.centerx - area.width // 2, header.y + int(40 * s)),
                    area)
        points = self._text(int(30 * s), str(basket.points))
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
        self._avatar(screen, pt(center, MOUTH_Y + BASKET_HEIGHT * 0.55), int(min(15, half * 0.6) * s),
                     basket.player.color if basket.connected else "#8D99AE", basket.player.shape, now)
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

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill,
              boxes: list[pygame.Rect] | None = None) -> pygame.Rect:
        """Dibuja una píldora de texto; devuelve todo lo que toca (con su sombra y su borde)."""
        surf = self._text(int(size * s), text)
        box = surf.get_rect(center=center).inflate(int(16 * s), int(10 * s))
        shadow = max(2, int(3 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=shadow, border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))
        extent = box.union(box.move(shadow, shadow)).inflate(4, 4)
        if boxes is not None:
            boxes.append(extent)
        return extent
