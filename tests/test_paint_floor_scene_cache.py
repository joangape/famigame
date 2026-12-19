"""Pintar el Suelo: el dibujo con caché es idéntico, píxel a píxel, al de referencia."""

from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import paint_floor as pf
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]
_SHAPES = ["circle", "square", "triangle", "star", "diamond", "drop"]
SIZES = [(1280, 720), (1920, 1080), (640, 360), (320, 180), (1000, 700), (1280, 800),
         (900, 400), (2560, 1440), (777, 555)]


def _player(n: int) -> Player:
    return Player(id=f"p{n}", number=n, name=f"Jugador {n}" if n % 2 else f"Ana{n}",
                  color=_COLORS[(n - 1) % 8], shape=_SHAPES[(n - 1) % len(_SHAPES)],
                  connected_at=float(n), last_ping_at=0.0)


def _pair(n: int):
    games = []
    for cache in (False, True):
        game = pf.PaintFloorMinigame(players=[_player(i) for i in range(1, n + 1)],
                                     sound_engine=SoundEngine(auto_init=False))
        game.scene_cache_enabled = cache
        games.append(game)
    return games


def _same(a: pygame.Surface, b: pygame.Surface) -> bool:
    return pygame.image.tobytes(a, "RGB") == pygame.image.tobytes(b, "RGB")


def _drive(ref, fast, rng, steps, size, check_every=1):
    dirs = ["up", "down", "left", "right", "none"]
    screens = (pygame.Surface(size), pygame.Surface(size))
    for step in range(steps):
        n = rng.randint(1, len(ref.players))
        action = rng.random()
        for game in (ref, fast):
            player = game.players[n - 1]
            if action < 0.5:
                game.handle_input(player, "direction_change", direction=dirs[(step + n) % 5])
            elif action < 0.6:
                game.handle_input(player, "press", button="a")
            elif action < 0.7:
                game.handle_input(player, "press", button="b")
            elif action < 0.702:
                game.disconnect_player(player.id)
            game.update(1 / 60)
        if step % check_every == 0:
            for game, surf in zip((ref, fast), screens):
                surf.fill((1, 2, 3))
                game.render(surf, game.players, step / 60)
            assert _same(*screens), (size, step)
    assert ref.owner == fast.owner


@pytest.mark.parametrize("size", SIZES)
def test_whole_game_is_pixel_identical(size):
    pygame.init()
    rng = random.Random(size[0])
    n = rng.choice([2, 4, 8])
    ref, fast = _pair(n)
    _drive(ref, fast, rng, 260, size, check_every=3)


@pytest.mark.parametrize("n", [1, 2, 8])
def test_full_match_with_all_player_counts(n):
    pygame.init()
    ref, fast = _pair(n)
    _drive(ref, fast, random.Random(n), 3700, (1280, 720), check_every=37)


def test_one_game_across_window_sizes():
    pygame.init()
    ref, fast = _pair(4)
    rng = random.Random(5)
    for i, size in enumerate(SIZES + SIZES[::-1] + [(1280, 720)]):
        _drive(ref, fast, rng, 40, size, check_every=7)
