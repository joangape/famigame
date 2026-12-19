from __future__ import annotations

from dataclasses import dataclass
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

SYMBOLS: tuple[str, ...] = ARROW_SIGNALS + BUTTON_SIGNALS
# Cada ronda enseña la secuencia: una pausa para mirar la tele y, por elemento,
# un rato encendido y un hueco que separa los símbolos repetidos.
LEAD_TIME: float = 1.5
SHOW_ON: float = 0.6
SHOW_OFF: float = 0.25
INPUT_BASE: float = 3.0
INPUT_PER_SYMBOL: float = 1.0
RESULT_TIME: float = 3.0
# Tope para que la partida acabe aunque nadie falle.
MAX_ROUNDS: int = 20

COMPLETE_HAPTIC: list[int] = [60, 50, 120]
TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]

GREY = (141, 153, 174)
FAIL_RED = (230, 45, 55)

MEMORY_RACE_INFO = MinigameInfo(
    id="memory_race",
    title="¡Carrera de Memoria!",
    subtitle="¡Repite la secuencia!",
    instructions="Mira la secuencia de flechas y botones y, cuando termine, repítela en tu móvil. Levanta el dedo de la cruceta entre flecha y flecha. Si fallas o no llegas a tiempo, quedas eliminado. ¡Cada ronda es un paso más larga!",
    controls_hint="Cruceta (una pulsación por flecha), [A] y [B]",
    duration=6.0,
)


@dataclass
class Racer:
    player: Player
    progress: int = 0  # aciertos de la ronda en curso
    cleared: int = 0  # rondas completadas
    alive: bool = True
    left: bool = False  # eliminado por desconectarse
    held: str = "none"  # dirección que mantiene en la cruceta


class MemoryRaceMinigame(BaseMinigame):
    """La tele enseña una secuencia cada vez más larga y hay que repetirla sin fallar."""

    def __init__(
        self,
        info: MinigameInfo = MEMORY_RACE_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
        rng: random.Random | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        # Dibujar con la capa en caché; False dibuja todo a mano en cada fotograma y es la
        # referencia con la que las pruebas comparan píxeles (tests/test_memory_race_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._background: pygame.Surface | None = None
        self._base: pygame.Surface | None = None
        self._base_key: tuple | None = None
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
            self.racers = {p.id: Racer(p) for p in self.players}
            self.sequence: list[str] = []
            self.round = 0
            self.phase = "SHOWING"
            self._phase_start = 0.0
            self._sounded = 0  # elementos de la secuencia que ya han sonado
            self._paused = False
            self._finished = False
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []
            if self.racers:
                self._start_round()

    def _start_round(self) -> None:
        self.round += 1
        self.sequence.append(self._rng.choice(SYMBOLS))
        for racer in self.racers.values():
            racer.progress = 0
        self._set_phase("SHOWING")

    def _set_phase(self, phase: str) -> None:
        self.phase = phase
        self._phase_start = self.elapsed
        self._sounded = 0

    @property
    def phase_time(self) -> float:
        return self.elapsed - self._phase_start

    @property
    def input_limit(self) -> float:
        return INPUT_BASE + INPUT_PER_SYMBOL * len(self.sequence)

    def shown_index(self) -> int | None:
        """Elemento de la secuencia que está ahora en la tele, o None entre elementos."""
        t = self.phase_time - LEAD_TIME
        if self.phase != "SHOWING" or t < -1e-9:
            return None
        index, offset = divmod(t + 1e-9, SHOW_ON + SHOW_OFF)
        if offset >= SHOW_ON or index >= len(self.sequence):
            return None
        return int(index)

    def completed(self, racer: Racer) -> bool:
        return racer.progress >= len(self.sequence)

    def _alive(self) -> list[Racer]:
        return [r for r in self.racers.values() if r.alive]

    def _pending(self) -> list[Racer]:
        return [r for r in self._alive() if not self.completed(r)]

    def _decided(self) -> bool:
        """Queda uno (o ninguno). Jugando solo, se sigue hasta fallar."""
        return len(self._alive()) <= (1 if len(self.racers) >= 2 else 0)

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            racer = self.racers.get(player.id)
            if racer is None:
                return False
            entry = None
            if action in ("direction", "direction_change"):
                if direction not in ARROW_SIGNALS and direction != "none":
                    return False
                # Solo cuenta al salir del centro: deslizar el dedo de una flecha a
                # otra no es otra pulsación. Se sigue también fuera del turno.
                if racer.held == "none" and direction != "none":
                    entry = direction
                racer.held = direction
            elif action in ("press", "button_down", "button") and button in BUTTON_SIGNALS:
                entry = button
            if (entry is None or self.phase != "INPUT" or self._paused or self._finished
                    or not racer.alive or self.completed(racer)):
                return False
            if entry != self.sequence[racer.progress]:
                self._eliminate(racer)
                return True
            racer.progress += 1
            if self.completed(racer):
                racer.cleared = self.round
                self._haptics.append((player.id, list(COMPLETE_HAPTIC)))
                self.sound_engine.play("coin")
            return True

    def _eliminate(self, racer: Racer) -> None:
        racer.alive = False
        self._sounds.append((racer.player.id, "hit"))
        self.sound_engine.play("warning")

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            racer = self.racers.get(player_id)
            if racer is None:
                return
            racer.held = "none"  # al volver, el mando empieza centrado
            if not racer.alive or self._finished:
                return
            racer.alive = False
            racer.left = True
            if not self._decided():
                return
            # Si otro ha fallado en esta ronda, quien queda tiene que completarla
            # para ganarle; si no la completa, empatan.
            failed_now = any(
                not r.alive and not r.left and r.cleared == self.round - 1
                for r in self.racers.values()
            )
            if not (failed_now and self.phase != "RESULT" and self._pending()):
                self._finished = True

    def on_pause(self) -> None:
        with self._lock:
            self._paused = True
            if self.phase == "RESULT" or not self._pending():
                return
            # Tras la pausa nadie se acordaría: la secuencia se enseña otra vez y
            # quien no la había terminado empieza de nuevo.
            for racer in self._pending():
                racer.progress = 0
            self._set_phase("SHOWING")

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

    # ------------------------------------------------------------------ simulación

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self._finished or not self.racers:
                return
            self.elapsed += dt
            if self.phase == "SHOWING":
                index = self.shown_index()
                if index is not None and index == self._sounded:
                    self.sound_engine.play(f"memory_{self.sequence[index]}")
                    self._sounded += 1
                duration = LEAD_TIME + len(self.sequence) * (SHOW_ON + SHOW_OFF)
                if self.phase_time >= duration - 1e-9:
                    self._set_phase("INPUT")
                    self.sound_engine.play("countdown_go")
            elif self.phase == "INPUT":
                if self.phase_time >= self.input_limit - 1e-9:
                    for racer in self._pending():
                        self._eliminate(racer)
                if not self._pending():
                    self._set_phase("RESULT")
            elif self.phase_time >= RESULT_TIME - 1e-9:
                if self._decided() or self.round >= MAX_ROUNDS:
                    self._finished = True
                else:
                    self._start_round()

    # ------------------------------------------------------------------ resultado

    def is_finished(self) -> bool:
        with self._lock:
            return self._finished

    def get_scores(self) -> list[PlayerScore]:
        """Por la ronda alcanzada; quienes fallan en la misma empatan."""
        with self._lock:
            def key(r: Racer) -> tuple[bool, int, bool]:
                return r.alive, r.cleared, not r.left

            ordered = sorted(self.racers.values(), key=key, reverse=True)
            scores: list[PlayerScore] = []
            rank = 1
            for i, racer in enumerate(ordered):
                if i > 0 and key(racer) < key(ordered[i - 1]):
                    rank = i + 1
                points = TIERED_BASE_SCORES[rank - 1] if rank <= len(TIERED_BASE_SCORES) else 0
                scores.append(PlayerScore(player=racer.player, round_score=points,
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

            # Por debajo de media escala los bordes (de ancho fijo) harían que lo de la tele y
            # las tarjetas de abajo se pisaran: se dibuja a mano, como antes.
            if self.scene_cache_enabled and s >= 0.5:
                screen.blit(self._get_base(w, h, s, pt, now), (0, 0))
                self._render_phase(screen, s, pt)
                return
            self._draw_frame(screen, w, h, s, pt, now)

    def _render_phase(self, screen, s, pt) -> None:
        if self.phase == "SHOWING":
            self._render_showing(screen, s, pt)
        elif self.phase == "INPUT":
            self._render_input(screen, s, pt)
        else:
            self._render_result(screen, s, pt)

    def _draw_frame(self, surface: pygame.Surface, w: int, h: int, s, pt, now) -> None:
        """Todo dibujado a mano, en el orden de siempre: fondo, ronda, la tele o la barra, jugadores."""
        _draw_neobrutalist_background(surface, w, h)
        self._round_pill(surface, s, pt)
        self._render_phase(surface, s, pt)
        self._render_racers(surface, s, pt, now)

    def _round_pill(self, surface, s, pt) -> None:
        length = len(self.sequence)
        self._pill(surface, f"Ronda {self.round}  ·  {length} "
                   f"{'símbolo' if length == 1 else 'símbolos'}",
                   pt(640, 38), int(24 * s), s, CARD_WHITE)

    def _base_state(self, w: int, h: int, now) -> tuple:
        """
        Lo que pinta la capa de abajo: fondo, cartel de la ronda y tarjetas de los jugadores. Cambia
        solo cuando empieza una ronda o alguien acierta, falla o se va.
        """
        racers = tuple(
            (r.player.name[:12], r.player.color, r.player.shape, r.left, r.alive, r.cleared,
             r.progress, self.completed(r))
            for r in self.racers.values()
        )
        return (w, h, self.round, len(self.sequence), self.phase == "SHOWING", racers,
                (now % 3.6) > 3.45)

    def _get_base(self, w: int, h: int, s, pt, now) -> pygame.Surface:
        """
        El fondo (727 círculos), el cartel de la ronda y las tarjetas de los jugadores. Lo de la
        tele o la barra de tiempo va encima y no toca las tarjetas, así que el orden no importa.
        """
        key = self._base_state(w, h, now)
        if self._base is not None and self._base_key == key:
            return self._base
        if self._background is None or self._background.get_size() != (w, h):
            background = pygame.Surface((w, h))
            _draw_neobrutalist_background(background, w, h)
            if pygame.display.get_surface() is not None:
                background = background.convert()
            self._background = background
            self._base = None
        if self._base is None:
            base = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                base = base.convert()
            self._base = base
        self._base.blit(self._background, (0, 0))
        self._round_pill(self._base, s, pt)
        self._render_racers(self._base, s, pt, now)
        self._base_key = key
        return self._base

    def _render_showing(self, screen, s, pt) -> None:
        card = pygame.Rect(pt(490, 82), (int(300 * s), int(300 * s)))
        index = self.shown_index()
        _draw_shadow_card(screen, card, fill=DOT_CREAM if index is None else CARD_WHITE,
                          radius=int(32 * s), shadow_offset=int(10 * s),
                          border_width=max(4, int(7 * s)))
        if index is not None:
            draw_pad_symbol(screen, self.sequence[index], card.center, 115 * s, self._font)
            self._pill(screen, f"{index + 1} de {len(self.sequence)}", pt(940, 232),
                       int(26 * s), s, ACCENT_YELLOW)
        elif self.phase_time < LEAD_TIME:
            self._text(screen, "¡Mirad!", card.center, int(56 * s))

    def _render_input(self, screen, s, pt) -> None:
        self._text(screen, "¡Ahora vosotros!", pt(640, 180), int(64 * s))
        self._text(screen, "Repetid la secuencia en el móvil", pt(640, 250), int(28 * s))
        left = max(0.0, 1.0 - self.phase_time / self.input_limit)
        bar = pygame.Rect(pt(340, 310), (int(600 * s), int(34 * s)))
        radius = int(12 * s)
        _draw_shadow_card(screen, bar, fill=DOT_CREAM, radius=radius,
                          shadow_offset=max(2, int(4 * s)), border_width=0)
        fill = bar.copy()
        fill.width = int(bar.width * left)
        if fill.width:
            pygame.draw.rect(screen, ACCENT_CORAL if left < 0.3 else ACCENT_MINT, fill,
                             border_radius=radius)
        pygame.draw.rect(screen, INK_DARK, bar, max(2, int(3 * s)), border_radius=radius)

    def _render_result(self, screen, s, pt) -> None:
        alive = self._alive()
        if not alive:
            headline, fill = "¡Habéis fallado todos!", ACCENT_CORAL
        elif self._decided():
            headline, fill = f"¡{alive[0].player.name[:12]} gana!", ACCENT_YELLOW
        else:
            headline, fill = f"Siguen en juego: {len(alive)}", ACCENT_MINT
        self._pill(screen, headline, pt(640, 150), int(48 * s), s, fill)
        self._text(screen, "La secuencia era", pt(640, 236), int(24 * s))
        step = min(96.0, 1200.0 / len(self.sequence))
        start = 640 - step * (len(self.sequence) - 1) / 2
        for i, symbol in enumerate(self.sequence):
            draw_pad_symbol(screen, symbol, pt(start + i * step, 312), step * 0.43 * s,
                            self._font)

    def card_rect(self, index: int, s: float, pt) -> pygame.Rect:
        """Tarjeta del jugador `index`: cuatro por fila, centradas."""
        count = len(self.racers)
        row, col = divmod(index, 4)
        in_row = min(4, count - row * 4)
        x = 640 - (in_row * 296 + (in_row - 1) * 16) / 2 + col * 312
        return pygame.Rect(pt(x, 424 + row * 140), (int(296 * s), int(122 * s)))

    def _render_racers(self, screen, s, pt, now) -> None:
        length = max(1, len(self.sequence))
        for index, racer in enumerate(self.racers.values()):
            card = self.card_rect(index, s, pt)
            done = racer.alive and self.completed(racer)
            if racer.left:
                fill, note, ink = DOT_CREAM, "Sin señal", GREY
            elif not racer.alive:
                fill, note, ink = ACCENT_CORAL, f"Eliminado · ronda {racer.cleared + 1}", INK_DARK
            elif done and self.phase != "SHOWING":
                fill, note, ink = ACCENT_MINT, "¡Completada!", INK_DARK
            else:
                fill, note, ink = CARD_WHITE, "En juego", GREY
            _draw_shadow_card(screen, card, fill=fill, radius=int(16 * s),
                              shadow_offset=max(2, int(4 * s)), border_width=max(2, int(3 * s)))
            draw_cute_avatar(screen, (card.x + int(40 * s), card.y + int(40 * s)), int(22 * s),
                             color_hex="#8D99AE" if racer.left else racer.player.color,
                             shape=racer.player.shape, is_pinging=False, t=now)
            for text, size, y, color in ((racer.player.name[:12], 22, 28, INK_DARK),
                                         (note, 16, 56, ink)):
                surf = self._font(int(size * s)).render(text, True, color)
                screen.blit(surf, surf.get_rect(midleft=(card.x + int(76 * s),
                                                         card.y + int(y * s))),
                            pygame.Rect(0, 0, card.width - int(84 * s), surf.get_height()))
            # Las casillas dicen cuántos se llevan, nunca cuáles. Quien sale de la
            # ronda deja de tenerlas en las siguientes.
            if not racer.alive and racer.cleared < self.round - 1:
                continue
            step = min(30.0, 272.0 / length)
            x = 148 - step * length / 2
            for i in range(length):
                box = pygame.Rect(card.x + int((x + i * step + 1) * s), card.y + int(86 * s),
                                  max(3, int((step - 3) * s)), int(22 * s))
                if i < racer.progress:
                    color = INK_DARK
                elif i == racer.progress and not racer.alive and not racer.left:
                    color = FAIL_RED
                else:
                    color = CARD_WHITE
                pygame.draw.rect(screen, color, box, border_radius=int(4 * s))
                pygame.draw.rect(screen, INK_DARK, box, max(1, int(2 * s)),
                                 border_radius=int(4 * s))

    def _text(self, screen, text: str, center: tuple[int, int], size: int) -> None:
        surf = self._font(size).render(text, True, INK_DARK)
        screen.blit(surf, surf.get_rect(center=center))

    def _pill(self, screen, text: str, center: tuple[int, int], size: int, s, fill) -> None:
        surf = self._font(size).render(text, True, INK_DARK)
        box = surf.get_rect(center=center).inflate(int(24 * s), int(12 * s))
        _draw_shadow_card(screen, box, fill=fill, radius=int(12 * s),
                          shadow_offset=max(2, int(3 * s)), border_width=max(2, int(3 * s)))
        screen.blit(surf, surf.get_rect(center=center))
