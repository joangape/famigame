"""Dibujo de los símbolos del mando (flechas, A y B), común a varios minijuegos."""

from __future__ import annotations

import math
from typing import Callable

import pygame

from src.host_ui import ACCENT_CORAL, ACCENT_MINT, CARD_WHITE, INK_DARK

BUTTON_SIGNALS: tuple[str, ...] = ("a", "b")
ARROW_SIGNALS: tuple[str, ...] = ("up", "down", "left", "right")

ARROW_BLUE = (56, 189, 248)
ARROW_ANGLES: dict[str, float] = {
    "right": 0.0,
    "down": math.pi / 2,
    "left": math.pi,
    "up": -math.pi / 2,
}


def draw_pad_symbol(
    screen: pygame.Surface,
    symbol: str,
    center: tuple[int, int],
    radius: float,
    font: Callable[[int], pygame.font.Font],
) -> None:
    """Flecha o botón dentro de un círculo de `radius` píxeles. `font(tamaño)` da la letra."""
    cx, cy = center
    border = max(2, int(radius * 0.06))
    fill = {"a": ACCENT_CORAL, "b": ACCENT_MINT}.get(symbol, ARROW_BLUE)
    pygame.draw.circle(screen, fill, center, int(radius))
    pygame.draw.circle(screen, INK_DARK, center, int(radius), border)
    if symbol in BUTTON_SIGNALS:
        surf = font(int(radius * 1.3)).render(symbol.upper(), True, INK_DARK)
        screen.blit(surf, surf.get_rect(center=(cx, cy + int(radius * 0.04))))
        return
    angle = ARROW_ANGLES[symbol]
    cos, sin = math.cos(angle), math.sin(angle)
    shape = [(-0.65, -0.22), (0.02, -0.22), (0.02, -0.56), (0.68, 0.0),
             (0.02, 0.56), (0.02, 0.22), (-0.65, 0.22)]
    points = [(cx + (x * cos - y * sin) * radius, cy + (x * sin + y * cos) * radius)
              for x, y in shape]
    pygame.draw.polygon(screen, CARD_WHITE, points)
    pygame.draw.polygon(screen, INK_DARK, points, border)
