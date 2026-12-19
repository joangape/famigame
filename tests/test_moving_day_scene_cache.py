"""La Mudanza: el dibujo optimizado es idéntico, píxel a píxel, al de referencia."""

from __future__ import annotations

import math
import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import moving_day as md
from src.state import Player

_COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]


def _player(n: int) -> Player:
    return Player(id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8],
                  shape="circle", connected_at=float(n), last_ping_at=0.0)


def _game(n: int, house: md.HouseMap, cache: bool) -> md.MovingDayMinigame:
    game = md.MovingDayMinigame(players=[_player(i) for i in range(1, n + 1)],
                                sound_engine=SoundEngine(auto_init=False), rng=random.Random(3))
    game.scene_cache_enabled = cache
    game.load_map(house)
    return game


def _same(a: pygame.Surface, b: pygame.Surface) -> bool:
    return pygame.image.tobytes(a, "RGB") == pygame.image.tobytes(b, "RGB")


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (800, 800)])
def test_force_arrow_is_pixel_identical(size):
    pygame.init()
    rng = random.Random(7)
    ref, fast = _game(3, md.MAPS[0], False), _game(3, md.MAPS[0], True)
    for step in range(120):
        fx, fy = rng.choice([(1, 0), (0, 1), (-1, 0), (0, -1), (3, 1), (-2, 5), (1.3, -0.7)])
        force = md.FORCE * rng.choice([0.5, 1.0, 2.0, 7.0])
        x = rng.uniform(md.ARENA.left, md.ARENA.right)
        y = rng.uniform(md.ARENA.top, md.ARENA.bottom)
        if step % 3 == 0:  # también en el borde de la pantalla y fuera
            x, y = rng.choice([(5.0, 5.0), (1275.0, 715.0), (20.0, 700.0), (1290.0, 300.0)])
        for game in (ref, fast):
            game.piece.x, game.piece.y = x, y
            norm = math.hypot(fx, fy)
            game.net_force = (fx / norm * force, fy / norm * force)
        a, b = pygame.Surface(size), pygame.Surface(size)
        ref._render_force(a, min(size[0] / 1280, size[1] / 720), lambda px, py: (int(px * size[0] / 1280), int(py * size[1] / 720)))
        fast._render_force(b, min(size[0] / 1280, size[1] / 720), lambda px, py: (int(px * size[0] / 1280), int(py * size[1] / 720)))
        assert _same(a, b), (step, x, y, fx, fy, force)


def _scale_and_pt(size):
    s = min(size[0] / 1280.0, size[1] / 720.0)
    ox, oy = (size[0] - 1280 * s) / 2, (size[1] - 720 * s) / 2
    return s, (lambda x, y: (int(ox + x * s), int(oy + y * s)))


SIZES = [(1280, 720), (1920, 1080), (640, 360), (320, 180), (1000, 700), (1280, 800), (900, 400), (2560, 1440)]


def test_whole_frame_is_pixel_identical_in_many_states():
    pygame.init()
    rng = random.Random(11)
    for size in SIZES:
        for house in md.MAPS:
            n = rng.choice([2, 4, 8])
            ref, fast = _game(n, house, False), _game(n, house, True)
            for step in range(24):
                elapsed = rng.choice([0.0, 30.0, 80.0, 104.5, 105.0, 119.2])
                bumps = rng.choice([0, 1, 7, 12])
                progress_x = rng.uniform(md.ARENA.left + 50, md.ARENA.right - 50)
                for game in (ref, fast):
                    game.elapsed = elapsed
                    game.bumps = bumps
                    game.piece.x, game.piece.y = progress_x, md.ARENA.top + 200
                    game.heavy = step % 4 == 1
                    game.net_force = (md.FORCE * (step % 3), 0.0)
                    game.banner = 1.0 if step % 5 == 0 else 0.0
                a, b = pygame.Surface(size), pygame.Surface(size)
                ref.render(a, [], float(step))
                fast.render(b, [], float(step))
                assert _same(a, b), (size, house.name, step)
                b.fill((0, 0, 0))
                fast.render(b, [], float(step))  # segunda vez: desde la caché
                assert _same(a, b), (size, house.name, step, "cache hit")


def test_progress_bar_and_shelf_and_delivery():
    pygame.init()
    for size in SIZES[:4]:
        for house in md.MAPS:
            ref, fast = _game(3, house, False), _game(3, house, True)
            for game in (ref, fast):
                game.delivery_time = 10.0
                game.piece = md._make_shelf(house)
                game.piece.x, game.piece.y = game.truck.centerx - 300, game.truck.centery + 40
                game.elapsed = 14.9 * 7
            for _ in range(2):
                a, b = pygame.Surface(size), pygame.Surface(size)
                ref.render(a, [], 3.0)
                fast.render(b, [], 3.0)
                assert _same(a, b)
            for game in (ref, fast):
                game.celebration = 1.0
            a, b = pygame.Surface(size), pygame.Surface(size)
            ref.render(a, [], 3.0)
            fast.render(b, [], 3.0)
            assert _same(a, b)


# ---------------------------------------------------------------- simulación

def _reference_keep_off_furniture(self, m):
    piece = self.piece
    lx, ly = piece.local(m.x, m.y)
    dx, dy = md._push_out(lx, ly, md.PLAYER_RADIUS, -piece.length / 2, -piece.width / 2,
                          piece.length / 2, piece.width / 2)
    if dx or dy:
        wx, wy = piece.world((dx, dy), x=0.0, y=0.0)
        m.x += wx
        m.y += wy


def _reference_keep_off_walls(self, m):
    for _ in range(2):
        for left, top in list(md._walls_near(self.house, m.x, m.y, md.PLAYER_RADIUS)):
            dx, dy = md._push_out(m.x, m.y, md.PLAYER_RADIUS, left, top, left + md.CELL, top + md.CELL)
            m.x += dx
            m.y += dy
            if dx * m.vx < 0:
                m.vx = 0.0
            if dy * m.vy < 0:
                m.vy = 0.0


def _snapshot(game):
    return (
        [(m.x, m.y, m.vx, m.vy, m.holding) for m in game.movers.values()],
        (game.piece.x, game.piece.y, game.piece.angle, game.bumps, game.elapsed),
        dict(game.contributions),
    )


@pytest.mark.parametrize("house", md.MAPS, ids=lambda h: h.name)
@pytest.mark.parametrize("seed", [5, 6, 7])
def test_simulation_is_identical_to_the_reference(house, seed):
    """Las salidas rápidas de la física dan, bit a bit, lo mismo que las comprobaciones completas."""
    pygame.init()
    rng = random.Random(seed)
    ref, fast = _game(5, house, False), _game(5, house, True)
    ref._keep_off_furniture = _reference_keep_off_furniture.__get__(ref)
    ref._keep_off_walls = _reference_keep_off_walls.__get__(ref)
    directions = ["up", "down", "left", "right", "none"]
    for step in range(1500):
        if step % 5 == 0:
            n = rng.randint(1, 5)
            action = rng.choice(["dir", "dir", "press", "release"])
            d = rng.choice(directions)
            for game in (ref, fast):
                player = game.players[n - 1]
                if action == "dir":
                    game.handle_input(player, "direction_change", direction=d)
                else:
                    game.handle_input(player, action, button="a")
        for game in (ref, fast):
            game.update(1 / 60)
        assert _snapshot(ref) == _snapshot(fast), step


def test_one_game_across_many_window_sizes_and_progress_values():
    """La caché de sprites se reutiliza entre tamaños y valores seguidos de la barra."""
    pygame.init()
    ref, fast = _game(4, md.MAPS[1], False), _game(4, md.MAPS[1], True)
    sizes = [(w, int(w * 0.5625) + extra) for w in range(500, 1500, 37) for extra in (0, 40)]
    sizes += [(w, int(w * 0.5625)) for w in range(1000, 1013)]  # escalas casi iguales
    sizes += [(w, int(w * 0.5625) + 3) for w in range(150, 500, 11)]  # textos que no caben
    for i, size in enumerate(sizes):
        for game in (ref, fast):
            game.piece.x = md.ARENA.left + 80 + (i * 53) % 900
            game.elapsed = (i * 7.3) % 119
            game.bumps = i % 5
        a, b = pygame.Surface(size), pygame.Surface(size)
        ref.render(a, [], 1.0)
        fast.render(b, [], 1.0)
        assert _same(a, b), size
    # Los mismos tamaños otra vez: ahora desde la caché.
    for i, size in enumerate(sizes):
        for game in (ref, fast):
            game.piece.x = md.ARENA.left + 80 + (i * 53) % 900
            game.elapsed = (i * 7.3) % 119
            game.bumps = i % 5
        a, b = pygame.Surface(size), pygame.Surface(size)
        ref.render(a, [], 1.0)
        fast.render(b, [], 1.0)
        assert _same(a, b), size
