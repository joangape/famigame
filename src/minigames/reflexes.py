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
    draw_cute_avatar,
)
from src.minigames.base import BaseMinigame
from src.minigames.symbols import ARROW_SIGNALS, BUTTON_SIGNALS, draw_pad_symbol
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

ROUNDS: int = 8
TRAP_ROUNDS: int = 2
WAIT_MIN: float = 1.5
WAIT_MAX: float = 5.0
# Tiempo que se puede contestar desde que sale la señal.
SIGNAL_TIME: float = 2.0
RESULT_TIME: float = 3.0
# Descuento máximo por el retardo del Wi-Fi: el móvil podría retrasar el eco del
# ping a propósito, así que nunca se le cree más que esto.
MAX_COMPENSATION: float = 0.1

TRAP: str = "x"
SIGNALS: tuple[str, ...] = BUTTON_SIGNALS + ARROW_SIGNALS

WIN_HAPTIC: list[int] = [80, 60, 80, 60, 160]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

TRAP_RED = (230, 45, 55)
GREY = (141, 153, 174)

REFLEXES_INFO = MinigameInfo(
    id="reflexes",
    title="¡Reflejos!",
    subtitle="¡El más rápido gana!",
    instructions="Espera la señal y pulsa lo que diga: [A], [B] o la flecha. Gana la ronda quien acierte antes. Si te adelantas o fallas, quedas fuera de la ronda. ¡Con la X no se pulsa nada!",
    controls_hint="Cruceta, [A] o [B]: lo que diga la señal",
    duration=6.0,
)


@dataclass
class Answer:
    entry: str  # "a", "b" o la dirección pulsada
    time: float | None  # reacción ya compensada; None si se adelantó


@dataclass
class Reactor:
    player: Player
    wins: int = 0
    times: list[float] = field(default_factory=list)  # reacciones acertadas
    connected: bool = True

    @property
    def mean_time(self) -> float:
        return sum(self.times) / len(self.times) if self.times else math.inf


class ReflexesMinigame(BaseMinigame):
    """Sale una señal y gana la ronda quien antes pulsa lo que indica."""

    def __init__(
        self,
        info: MinigameInfo = REFLEXES_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
        rng: random.Random | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con la capa en caché; False dibuja todo a mano en cada fotograma y es la
        # referencia con la que las pruebas comparan píxeles (tests/test_reflexes_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._background: pygame.Surface | None = None
        self._scene: pygame.Surface | None = None
        self._scene_key: tuple | None = None
        self._frame: pygame.Surface | None = None
        self._frame_key: tuple | None = None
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
            # Reloj propio: solo avanza con update(), así la pausa no cuenta.
            self.elapsed = 0.0
            self.reactors = {p.id: Reactor(p) for p in self.players}
            self.round = 0
            self.phase = "WAITING"
            self.signal = SIGNALS[0]
            self.signal_at = 0.0
            self.answers: dict[str, Answer] = {}
            self.winner_id: str | None = None
            self._phase_until = 0.0
            self._paused = False
            self._finished = False
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            self._pings: list[str] = []
            self._deck = self._build_deck()
            if self.reactors:
                self._start_round()

    def _build_deck(self) -> list[str]:
        """Las señales de la partida: dos trampas, nunca en la primera ronda."""
        traps = set(self._rng.sample(range(1, ROUNDS), TRAP_ROUNDS))
        return [TRAP if i in traps else self._rng.choice(SIGNALS) for i in range(ROUNDS)]

    def _start_round(self) -> None:
        self.round += 1
        self.signal = self._deck[self.round - 1]
        self.answers = {}
        self.winner_id = None
        self._wait()

    def _wait(self) -> None:
        self.phase = "WAITING"
        self._phase_until = self.elapsed + self._rng.uniform(WAIT_MIN, WAIT_MAX)
        # Se vuelve a medir el retardo de cada móvil antes de cada señal.
        self._pings.extend(r.player.id for r in self._connected())

    def _connected(self) -> list[Reactor]:
        return [r for r in self.reactors.values() if r.connected]

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if action in ("direction", "direction_change"):
            entry = direction if direction in ARROW_SIGNALS else None
        elif action in ("press", "button_down", "button"):
            entry = button if button in BUTTON_SIGNALS else None
        else:
            entry = None
        if entry is None:
            return False
        with self._lock:
            reactor = self.reactors.get(player.id)
            if reactor is None or self._finished or self._paused:
                return False
            reactor.connected = True  # quien volvió tras caerse el Wi-Fi sigue jugando
            if self.phase == "RESULT" or player.id in self.answers:
                return False
            if self.phase == "WAITING":
                self._disqualify(player.id, Answer(entry, None))
                return True
            reaction = self.elapsed - self.signal_at - self.compensation(reactor.player)
            if reaction < 0.0:  # salió del móvil antes de que apareciera la señal
                self._disqualify(player.id, Answer(entry, None))
            elif reaction > SIGNAL_TIME:
                return False
            elif entry != self.signal:
                self._disqualify(player.id, Answer(entry, reaction))
            else:
                self.answers[player.id] = Answer(entry, reaction)
            return True

    def _disqualify(self, player_id: str, answer: Answer) -> None:
        self.answers[player_id] = answer
        self._sounds.append((player_id, "hit"))
        self.sound_engine.play("warning")

    @staticmethod
    def compensation(player: Player) -> float:
        """Retardo de ida (medio ping) que se descuenta a la reacción, acotado."""
        return min(MAX_COMPENSATION, max(0.0, (player.rtt or 0.0) / 2.0))

    def correct(self, answer: Answer) -> bool:
        return answer.entry == self.signal and answer.time is not None

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            reactor = self.reactors.get(player_id)
            if reactor is None or not reactor.connected or self._finished:
                return
            reactor.connected = False
            if len(self._connected()) <= (1 if len(self.reactors) >= 2 else 0):
                self._finished = True

    def on_pause(self) -> None:
        with self._lock:
            self._paused = True
            if self.phase != "SIGNAL":
                return
            # La señal ya se ha visto: se anula y sale otra, o al reanudar se
            # contestaría sabiéndola. Los descalificados siguen fuera.
            self.answers = {
                pid: a for pid, a in self.answers.items() if not self.correct(a)
            }
            self.signal = self._rng.choice(SIGNALS + (TRAP,) * TRAP_ROUNDS)
            self._wait()

    def on_resume(self) -> None:
        with self._lock:
            self._paused = False

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    def drain_pings(self) -> list[str]:
        with self._lock:
            pending, self._pings = self._pings, []
            return pending

    # ------------------------------------------------------------------ simulación

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self._finished or not self.reactors:
                return
            self.elapsed += dt
            all_answered = all(r.player.id in self.answers for r in self._connected())
            timed_out = self.elapsed >= self._phase_until - 1e-9
            if self.phase == "WAITING":
                if all_answered:  # todos se han adelantado
                    self._resolve()
                elif timed_out:
                    self.phase = "SIGNAL"
                    self.signal_at = self.elapsed
                    # El margen extra recoge las respuestas que aún vienen de camino.
                    self._phase_until = self.elapsed + SIGNAL_TIME + MAX_COMPENSATION
                    self.sound_engine.play("countdown_go")
            elif self.phase == "SIGNAL":
                if all_answered or timed_out:
                    self._resolve()
            elif timed_out:
                if self.round >= ROUNDS:
                    self._finished = True
                else:
                    self._start_round()

    def _resolve(self) -> None:
        """Cierra la ronda: gana la menor reacción acertada, no la que llegó antes."""
        correct = [(a.time, pid) for pid, a in self.answers.items() if self.correct(a)]
        for reaction, pid in correct:
            self.reactors[pid].times.append(reaction)
        if correct:
            self.winner_id = min(correct, key=lambda item: item[0])[1]
            self.reactors[self.winner_id].wins += 1
            self._haptics.append((self.winner_id, list(WIN_HAPTIC)))
            self.sound_engine.play("score")
        self.phase = "RESULT"
        self._phase_until = self.elapsed + RESULT_TIME

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self._finished

    def get_scores(self) -> list[PlayerScore]:
        """Por rondas ganadas; a igualdad, por el mejor tiempo medio."""
        with self._lock:
            def key(r: Reactor) -> tuple[int, float]:
                return -r.wins, r.mean_time

            ordered = sorted(self.reactors.values(), key=key)
            scores: list[PlayerScore] = []
            rank = 1
            for i, reactor in enumerate(ordered):
                if i > 0 and key(reactor) > key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=reactor.player, round_score=points,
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
                screen.blit(self._get_frame(w, h, s, pt, now), (0, 0))
                return
            self._draw_scene(screen, w, h, s, pt, now)
            if self.phase == "RESULT":
                self._render_result(screen, s, pt, now)
            else:
                self._render_signal(screen, s, pt)

    def _draw_scene(self, surface: pygame.Surface, w: int, h: int, s, pt, now) -> None:
        """Lo primero que se dibuja: fondo, tarjetas de los jugadores y cartel de la ronda."""
        _draw_neobrutalist_background(surface, w, h)
        self._render_hud(surface, s, now)
        self._pill(surface, f"Ronda {max(1, self.round)} de {ROUNDS}", pt(640, 118),
                   int(22 * s), s, CARD_WHITE)

    def _hud_state(self) -> tuple:
        """Todo lo que decide cómo se ven las tarjetas: lo que cambia pocas veces por ronda."""
        cards = []
        for reactor in self.reactors.values():
            answer = self.answers.get(reactor.player.id)
            out = answer is not None and not self.correct(answer)
            cards.append((reactor.player.name[:9], reactor.player.color, reactor.player.shape,
                          reactor.connected, reactor.wins, answer is not None, out))
        return tuple(cards)

    def _get_scene(self, w: int, h: int, s, pt, now) -> pygame.Surface:
        """
        El fondo (727 círculos), las tarjetas y el cartel de la ronda van debajo de todo lo demás y solo
        cambian con el tamaño, la ronda y lo que han contestado los jugadores (y el parpadeo del avatar):
        se dibujan en una capa que se copia de una vez.
        """
        key = (w, h, max(1, self.round), self._hud_state(), (now % 3.6) > 3.45)
        if self._scene is not None and self._scene_key == key:
            return self._scene
        if self._background is None or self._background.get_size() != (w, h):
            background = pygame.Surface((w, h))
            _draw_neobrutalist_background(background, w, h)
            if pygame.display.get_surface() is not None:
                background = background.convert()
            self._background = background
            self._scene = None
        if self._scene is None:
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            self._scene = scene
        self._scene.blit(self._background, (0, 0))
        self._render_hud(self._scene, s, now)
        self._pill(self._scene, f"Ronda {max(1, self.round)} de {ROUNDS}", pt(640, 118),
                   int(22 * s), s, CARD_WHITE)
        self._scene_key = key
        return self._scene

    def _frame_content(self) -> tuple:
        """
        Lo que pinta la parte de arriba del fotograma. Esperando, solo se mueve el punto encendido (tres
        veces por segundo); con la señal no cambia nada; en el resultado, la clave es lo que pinta la
        tabla: la señal, quién gana y, por orden de fila, el nombre, el avatar, el fondo de la tarjeta
        y el texto de cada jugador.
        """
        if self.phase == "WAITING":
            return ("WAITING", int(self.elapsed * 3) % 3)
        if self.phase != "RESULT":
            return (self.phase, self.signal)
        winner = self.reactors.get(self.winner_id)
        rows = []
        for reactor in self._result_rows():
            text, ink = self._outcome(reactor)
            rows.append((reactor.player.name[:11], reactor.player.color, reactor.player.shape,
                         reactor.connected, reactor.player.id == self.winner_id, text, ink))
        return ("RESULT", self.signal, winner.player.name[:12] if winner else None, tuple(rows))

    def _get_frame(self, w: int, h: int, s, pt, now) -> pygame.Surface:
        """
        El fotograma entero: la capa y, encima, la señal o la tabla. Cambia poco (al salir la señal, al
        contestar alguien, al pasar de fase, cada tercio de segundo esperando), así que se dibuja entonces
        y se copia el resto de fotogramas.
        """
        scene = self._get_scene(w, h, s, pt, now)
        key = (self._scene_key, self._frame_content())
        if self._frame is not None and self._frame_key == key:
            return self._frame
        if self._frame is None or self._frame.get_size() != (w, h):
            frame = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                frame = frame.convert()
            self._frame = frame
        self._frame.blit(scene, (0, 0))
        if self.phase == "RESULT":
            self._render_result(self._frame, s, pt, now)
        else:
            self._render_signal(self._frame, s, pt)
        self._frame_key = key
        return self._frame

    def _result_rows(self) -> list[Reactor]:
        """Los jugadores en el orden de la tabla: aciertos por tiempo, luego sin respuesta, luego fallos."""
        def order(r: Reactor) -> tuple[int, float]:
            answer = self.answers.get(r.player.id)
            if answer is not None and self.correct(answer):
                return 0, answer.time
            return (1 if answer is None else 2), 0.0

        return sorted(self.reactors.values(), key=order)

    def _render_hud(self, screen, s, now) -> None:
        w = screen.get_width()
        reactors = list(self.reactors.values())
        count = max(1, len(reactors))
        gap = int(10 * s)
        card_w = min(int(200 * s), (w - int(48 * s) - gap * (count - 1)) // count)
        card_h = int(68 * s)
        x = (w - (card_w * count + gap * (count - 1))) // 2
        for reactor in reactors:
            pid = reactor.player.id
            card = pygame.Rect(x, int(16 * s), card_w, card_h)
            x += card_w + gap
            answer = self.answers.get(pid)
            out = answer is not None and not self.correct(answer)
            if not reactor.connected:
                fill, note, color = DOT_CREAM, "SIN SEÑAL", GREY
            elif out:
                fill, note, color = ACCENT_CORAL, "FUERA", INK_DARK
            else:
                fill = ACCENT_MINT if answer is not None else CARD_WHITE
                note, color = f"Ganadas: {reactor.wins}", INK_DARK
            _draw_shadow_card(screen, card, fill=fill, radius=int(14 * s),
                              shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
            draw_cute_avatar(screen, (card.x + int(24 * s), card.centery), int(15 * s),
                             color_hex=reactor.player.color if reactor.connected else "#8D99AE",
                             shape=reactor.player.shape, is_pinging=False, t=now)
            text_x = card.x + int(46 * s)
            text_w = card.right - text_x - int(6 * s)
            for text, size, y, ink in ((reactor.player.name[:9], 13, 14, INK_DARK),
                                       (note, 12, 42, color)):
                surf = self._font(int(size * s)).render(text, True, ink)
                screen.blit(surf, (text_x, card.y + int(y * s)),
                            pygame.Rect(0, 0, text_w, surf.get_height()))

    def _render_signal(self, screen, s, pt) -> None:
        card = pygame.Rect(0, 0, int(420 * s), int(420 * s))
        card.center = pt(640, 390)
        waiting = self.phase == "WAITING"
        _draw_shadow_card(screen, card, fill=DOT_CREAM if waiting else CARD_WHITE,
                          radius=int(36 * s), shadow_offset=int(12 * s),
                          border_width=max(4, int(8 * s)))
        if waiting:
            for i in range(3):
                center = (card.centerx + int((i - 1) * 80 * s), card.centery - int(30 * s))
                lit = int(self.elapsed * 3) % 3 == i
                radius = int((28 if lit else 20) * s)
                pygame.draw.circle(screen, ACCENT_YELLOW if lit else CARD_WHITE, center, radius)
                pygame.draw.circle(screen, INK_DARK, center, radius, max(2, int(4 * s)))
            self._text(screen, "¡Atentos!", (card.centerx, card.centery + int(90 * s)),
                       int(48 * s))
            self._text(screen, "No te adelantes", pt(640, 660), int(24 * s))
        else:
            self._draw_symbol(screen, self.signal, card.center, 150 * s)
            if self.signal != TRAP:
                self._text(screen, "¡PULSA!", pt(640, 660), int(44 * s))

    def _draw_symbol(self, screen, symbol: str, center: tuple[int, int], radius: float) -> None:
        """La señal (o una respuesta) dibujada dentro de un círculo de `radius` píxeles."""
        cx, cy = center
        border = max(2, int(radius * 0.06))
        if symbol == TRAP:
            for width, color in ((0.46, INK_DARK), (0.32, TRAP_RED)):
                half = radius * width / 2
                for sign in (1, -1):
                    a = (cx - radius * 0.62, cy - radius * 0.62 * sign)
                    b = (cx + radius * 0.62, cy + radius * 0.62 * sign)
                    nx, ny = half * sign * 0.7071, -half * 0.7071
                    pygame.draw.polygon(screen, color, [
                        (a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny),
                        (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])
            return
        draw_pad_symbol(screen, symbol, center, radius, self._font)

    def _render_result(self, screen, s, pt, now) -> None:
        winner = self.reactors.get(self.winner_id)
        if winner is not None:
            headline, fill = f"¡{winner.player.name[:12]} gana la ronda!", ACCENT_YELLOW
        elif self.signal == TRAP:
            headline, fill = "¡Era una trampa!", ACCENT_MINT
        else:
            headline, fill = "Nadie acertó", CARD_WHITE
        self._draw_symbol(screen, self.signal, pt(170, 186), 40 * s)
        self._pill(screen, headline, pt(640, 186), int(36 * s), s, fill)

        rows = self._result_rows()
        per_column = 4 if len(rows) > 4 else len(rows)
        columns = 2 if len(rows) > 4 else 1
        for i, reactor in enumerate(rows):
            column, row = divmod(i, per_column)
            x = 640 - (columns * 500 + (columns - 1) * 24) / 2 + column * 524
            card = pygame.Rect(pt(x, 250 + row * 98), (int(500 * s), int(82 * s)))
            pid = reactor.player.id
            _draw_shadow_card(screen, card,
                              fill=ACCENT_YELLOW if pid == self.winner_id else CARD_WHITE,
                              radius=int(16 * s), shadow_offset=max(2, int(4 * s)),
                              border_width=max(2, int(3 * s)))
            draw_cute_avatar(screen, (card.x + int(44 * s), card.centery), int(24 * s),
                             color_hex=reactor.player.color if reactor.connected else "#8D99AE",
                             shape=reactor.player.shape, is_pinging=False, t=now)
            name = self._font(int(22 * s)).render(reactor.player.name[:11], True, INK_DARK)
            screen.blit(name, name.get_rect(midleft=(card.x + int(84 * s), card.centery)))
            text, ink = self._outcome(reactor)
            surf = self._font(int(24 * s)).render(text, True, ink)
            screen.blit(surf, surf.get_rect(midright=(card.right - int(18 * s), card.centery)))

    def _outcome(self, reactor: Reactor) -> tuple[str, tuple[int, int, int]]:
        """Qué hizo un jugador en la ronda, para la tabla de tiempos."""
        answer = self.answers.get(reactor.player.id)
        if answer is None:
            if not reactor.connected:
                return "Sin señal", GREY
            if self.signal == TRAP:
                return "¡Aguantó!", INK_DARK
            return "Sin respuesta", GREY
        if answer.time is None:
            return "¡Antes de tiempo!", TRAP_RED
        if self.signal == TRAP:
            return "¡Picó!", TRAP_RED
        if not self.correct(answer):
            return "¡Fallo!", TRAP_RED
        return f"{round(answer.time * 1000)} ms", INK_DARK

    def _text(self, screen, text: str, center: tuple[int, int], size: int) -> None:
        surf = self._font(size).render(text, True, INK_DARK)
        screen.blit(surf, surf.get_rect(center=center))

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill) -> None:
        surf = self._font(size).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(24 * s), int(12 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))
