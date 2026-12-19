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


def _scale(w: int) -> tuple[int, int]:
    return w, int(w * 0.5625)


def test_every_shape_at_many_scales_including_awkward_radii():
    """Radios 25 y 50 (estrella y gota con vértices casi enteros) y tamaños pequeños."""
    pygame.init()
    ref, fast = _pair(6)
    rng = random.Random(9)
    for w in list(range(200, 2700, 17)) + [1454, 1455, 1456, 2909, 2910]:
        size = _scale(w)
        for game in (ref, fast):
            for painter in game.painters.values():
                painter.x = rng.uniform(150, 1100) if game is ref else painter.x
        for painter_ref, painter_fast in zip(ref.painters.values(), fast.painters.values()):
            painter_fast.x, painter_fast.y = painter_ref.x, painter_ref.y
        a, b = pygame.Surface(size), pygame.Surface(size)
        for now in (0.0, 3.5):
            ref.render(a, ref.players, now)
            fast.render(b, fast.players, now)
            assert _same(a, b), (w, now)


def test_avatar_fields_change_in_isolation():
    """Color, forma, parpadeo, conexión y posición cambian de uno en uno sobre la misma caché."""
    pygame.init()
    ref, fast = _pair(3)
    size = (1280, 720)

    def check(tag):
        a, b = pygame.Surface(size), pygame.Surface(size)
        ref.render(a, ref.players, now[0])
        fast.render(b, fast.players, now[0])
        assert _same(a, b), tag

    now = [0.0]
    check("inicial")
    for idx in range(3):
        for field, values in (("color", ["#112233", "#FFFFFF", "#FF5964"]),
                              ("shape", ["star", "drop", "triangle", "square", "diamond", "circle"]),
                              ("name", ["Zoe", "Una persona muy larga", "X"])):
            for value in values:
                for game in (ref, fast):
                    setattr(game.players[idx], field, value)
                check((idx, field, value))
        for t in (3.5, 0.0, 3.46, 3.44, 7.1, 7.2):
            now[0] = t
            check((idx, t))
    for game in (ref, fast):
        game.disconnect_player("p2")
    check("desconectado")
    for game in (ref, fast):
        game.painters["p1"].x, game.painters["p1"].y = pf.ARENA.left + 22, pf.ARENA.top + 22
        game.painters["p3"].x, game.painters["p3"].y = pf.ARENA.right - 22, pf.ARENA.bottom - 22
    check("esquinas")
