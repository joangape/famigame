"""Animación de arranque, al estilo de una consola: negro -> logo -> lobby.

Empieza y termina enlazando con lo que hay a cada lado: negro, como el arranque
silencioso de la Pi, y el color de fondo del lobby.
"""

from __future__ import annotations

import math
import time
from typing import Callable

import pygame

from src.audio import BOOT_CHORD_AT, BOOT_NOTE_STEP, SoundEngine
from src.host_ui import (
    BG_CREAM,
    INK_DARK,
    _draw_shadow_card,
    draw_cute_avatar,
    get_scale_factor,
    hex_to_rgb,
)
from src.state import PLAYER_COLORS, PLAYER_SHAPES

TITLE = "FAMIGAME"

# Segundos desde el primer fotograma. La pausa inicial da tiempo a la TV a
# sincronizarse con el modo de vídeo del juego.
SOUND_AT = 1.0
DROP_TIME = 0.3
CHORD_AT = SOUND_AT + BOOT_CHORD_AT
REVEAL_TIME = 0.45
AVATARS_TIME = 0.5
EXIT_AT = CHORD_AT + 1.6
EXIT_TIME = 0.35
DURATION = EXIT_AT + EXIT_TIME


def _progress(t: float, start: float, duration: float) -> float:
    return max(0.0, min(1.0, (t - start) / duration))


def _ease_out_back(p: float) -> float:
    """Llega a 1 pasándose un poco, como un rebote."""
    q = p - 1.0
    return 1.0 + 2.7 * q**3 + 1.7 * q**2


class BootIntro:
    def __init__(
        self,
        size: tuple[int, int],
        sound_engine: SoundEngine,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        # Reloj monótono: la Pi corrige la hora por red durante el arranque.
        self._clock = clock
        self._sound_engine = sound_engine
        self._size = size
        self._started_at: float | None = None
        self._sound_played = False
        self._skipped = False
        self._scale = get_scale_factor(*size)
        self._tiles = self._build_tiles()
        self._avatars = self._build_avatars()
        # Sintetizarlo tarda en la Pi: que no pare la animación.
        sound_engine.get_sound("boot")

    @property
    def finished(self) -> bool:
        return self._skipped or (
            self._started_at is not None and self._clock() - self._started_at >= DURATION
        )

    def skip(self) -> None:
        """Se puede llamar desde el hilo del servidor."""
        self._skipped = True

    def _build_tiles(self) -> list[pygame.Surface]:
        s = self._scale
        width, height, shadow = int(112 * s), int(140 * s), int(7 * s)
        font = pygame.font.Font(None, int(150 * s))
        font.set_bold(True)
        tiles = []
        for i, letter in enumerate(TITLE):
            tile = pygame.Surface((width + shadow, height + shadow), pygame.SRCALPHA)
            card = pygame.Rect(0, 0, width, height)
            _draw_shadow_card(
                tile,
                card,
                fill=hex_to_rgb(PLAYER_COLORS[i]),
                radius=int(22 * s),
                shadow_offset=shadow,
                border_width=max(2, int(5 * s)),
            )
            glyph = font.render(letter, True, INK_DARK)
            glyph = glyph.subsurface(glyph.get_bounding_rect())
            tile.blit(glyph, glyph.get_rect(center=card.center))
            tiles.append(tile.convert_alpha())
        return tiles

    def _build_avatars(self) -> list[pygame.Surface]:
        radius = int(44 * self._scale)
        side = radius * 3
        avatars = []
        for shape, color in zip(PLAYER_SHAPES, PLAYER_COLORS):
            avatar = pygame.Surface((side, side), pygame.SRCALPHA)
            draw_cute_avatar(avatar, (side // 2, side // 2), radius, color, shape)
            avatars.append(avatar.convert_alpha())
        return avatars

    def render(self, screen: pygame.Surface) -> None:
        now = self._clock()
        if self._started_at is None:
            self._started_at = now
        t = now - self._started_at

        if t >= SOUND_AT and not self._sound_played:
            self._sound_played = True
            self._sound_engine.play("boot")

        self._draw_background(screen, t)
        exit_offset = int(self._size[1] * _progress(t, EXIT_AT, EXIT_TIME) ** 2)
        self._draw_title(screen, t, exit_offset)
        self._draw_avatars(screen, t, exit_offset)

    def _draw_background(self, screen: pygame.Surface, t: float) -> None:
        w, h = self._size
        reveal = _progress(t, CHORD_AT, REVEAL_TIME)
        if reveal >= 1.0:
            screen.fill(BG_CREAM)
            return
        screen.fill((0, 0, 0))
        if reveal > 0.0:
            radius = int(math.hypot(w, h) / 2 * reveal) + 1
            pygame.draw.circle(screen, BG_CREAM, (w // 2, h // 2), radius)

    def _draw_title(self, screen: pygame.Surface, t: float, exit_offset: int) -> None:
        w, h = self._size
        step = int(126 * self._scale)
        x = (w - step * (len(TITLE) - 1)) // 2
        rest_y = int(h * 0.42)
        for i, tile in enumerate(self._tiles):
            # Cada letra llega a su sitio cuando suena su nota.
            fall = _progress(t, SOUND_AT + i * BOOT_NOTE_STEP - DROP_TIME, DROP_TIME)
            if fall <= 0.0:
                continue
            start_y = -tile.get_height()
            y = start_y + (rest_y - start_y) * _ease_out_back(fall) - exit_offset
            screen.blit(tile, tile.get_rect(center=(x + i * step, int(y))))

    def _draw_avatars(self, screen: pygame.Surface, t: float, exit_offset: int) -> None:
        w, h = self._size
        step = int(130 * self._scale)
        x = (w - step * (len(self._avatars) - 1)) // 2
        rest_y = int(h * 0.7)
        for i, avatar in enumerate(self._avatars):
            rise = _progress(t, CHORD_AT + i * 0.05, AVATARS_TIME)
            if rise <= 0.0:
                continue
            start_y = h + avatar.get_height()
            y = start_y + (rest_y - start_y) * _ease_out_back(rise) + exit_offset
            screen.blit(avatar, avatar.get_rect(center=(x + i * step, int(y))))
