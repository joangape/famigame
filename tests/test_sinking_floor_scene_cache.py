"""Las capas en caché del suelo que se hunde no cambian ni un píxel respecto a dibujarlo todo."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import sinking_floor as sf
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

SIZES = [(1280, 720), (960, 540), (1920, 1080), (1000, 400), (640, 360)]


def _players(n: int) -> list[Player]:
    return [
        Player(
            id=f"p{i}", number=i, name=f"Jugador {i}",
            color=PLAYER_COLORS[(i - 1) % len(PLAYER_COLORS)],
            shape=PLAYER_SHAPES[(i - 1) % len(PLAYER_SHAPES)],
            connected_at=float(i), last_ping_at=0.0,
        )
        for i in range(1, n + 1)
    ]


def _game(cache: bool, n: int = 4) -> sf.SinkingFloorMinigame:
    game = sf.SinkingFloorMinigame(players=_players(n), sound_engine=SoundEngine(auto_init=False))
    game.scene_cache_enabled = cache
    return game


def _pair(n: int = 4):
    return _game(False, n), _game(True, n)


def _frame(game, size, now=1.0) -> bytes:
    screen = pygame.display.get_surface()
    if screen.get_size() != size:
        screen = pygame.display.set_mode(size)
    screen.fill((1, 2, 3))
    game.render(screen, game.players, now)
    return pygame.image.tobytes(screen, "RGB")


def _same(plain, cached, size, label="", now=1.0):
    assert _frame(cached, size, now) == _frame(plain, size, now), (size, label)


@pytest.fixture(autouse=True)
def _display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    yield
    pygame.quit()


def _drive(plain, cached, seconds, size, seed, step=0.05, every=4):
    """Juega lo mismo en las dos partidas y compara el dibujo cada `every` fotogramas."""
    dirs = ["up", "right", "down", "left", "none"]
    for frame in range(int(seconds / step)):
        for game in (plain, cached):
            for i, player in enumerate(game.players):
                if frame % 17 == 0:
                    game.handle_input(player, "direction", direction=dirs[(frame // 17 + i) % 5])
                if frame % 41 == i:
                    game.handle_input(player, "press", button="a")
            random.seed(seed + frame)
            game.update(step)
        if frame % every == 0:
            _same(plain, cached, size, f"fotograma {frame}", now=frame * step)
    return frame


@pytest.mark.parametrize("count", [2, 4, 8])
def test_a_whole_match_at_full_size(count):
    plain, cached = _pair(count)
    _drive(plain, cached, sf.MATCH_DURATION + 1, (1280, 720), seed=count)
    assert sum(t.state is sf.TileState.FALLEN for t in cached.tiles.values()) > 5


@pytest.mark.parametrize("size", SIZES[1:])
def test_collapse_at_other_sizes(size):
    plain, cached = _pair(4)
    for game in (plain, cached):
        game.elapsed = sf.COLLAPSE_START - 3.0
        game._collapse_at = game.elapsed + 1.0
    _drive(plain, cached, 14.0, size, seed=9, every=3)
    assert sum(t.state is sf.TileState.FALLEN for t in cached.tiles.values()) > 5


def test_every_tile_state_in_isolation():
    """Cada baldosa agrietada (con y sin temblor) o cayendo, en cualquier escala."""
    for size in SIZES:
        plain, cached = _pair(2)
        for cell, left, drop in (
            ((0, 0), sf.CRACK_TIME, None), ((5, 4), sf.CRACK_TIME * 0.7, None),
            ((6, 4), sf.CRACK_TIME * 0.45, None), ((7, 4), sf.CRACK_TIME * 0.39, None),
            ((8, 4), sf.CRACK_TIME * 0.05, None), ((15, 8), sf.CRACK_TIME * 0.2, None),
            ((3, 7), None, 0.0), ((4, 7), None, 0.2), ((5, 7), None, 0.34),
            ((6, 7), None, 0.7), ((7, 7), None, 1.2),
        ):
            for game in (plain, cached):
                tile = game.tiles[cell]
                if drop is None:
                    tile.state, tile.time_left = sf.TileState.CRACKED, left
                else:
                    tile.state, tile.fallen_at = sf.TileState.FALLEN, game.elapsed - drop
            _same(plain, cached, size, str(cell))


def test_one_tile_changes_at_a_time():
    """Una baldosa en cada estado, mirando el fotograma tras cada cambio."""
    plain, cached = _pair(2)
    size = (1280, 720)
    cell = (7, 3)
    _same(plain, cached, size, "intacta")
    for state, left in ((sf.TileState.CRACKED, 0.7), (sf.TileState.CRACKED, 0.2),
                        (sf.TileState.FALLEN, None)):
        for game in (plain, cached):
            game.tiles[cell].state = state
            game.tiles[cell].fallen_at = game.elapsed
            if left is not None:
                game.tiles[cell].time_left = left
        _same(plain, cached, size, str(state))
    for game in (plain, cached):
        game.elapsed += sf.TILE_DROP_ANIMATION * 0.5
    _same(plain, cached, size, "cayendo")
    for game in (plain, cached):
        game.elapsed += sf.TILE_DROP_ANIMATION
    _same(plain, cached, size, "caída del todo")
    for game in (plain, cached):
        game.elapsed += 1.0
    _same(plain, cached, size, "caída del todo, más tarde")


def test_a_carved_tile_that_comes_back_is_drawn_again():
    plain, cached = _pair(2)
    size = (1280, 720)
    for state in (sf.TileState.FALLEN, sf.TileState.INTACT, sf.TileState.FALLEN, sf.TileState.CRACKED):
        for game in (plain, cached):
            game.elapsed = 10.0
            game.tiles[(3, 3)].state = state
            game.tiles[(3, 3)].fallen_at = 0.0
            game.tiles[(3, 3)].time_left = 0.3
        _same(plain, cached, size, str(state))


def test_time_going_back_redraws_the_dropping_tile():
    plain, cached = _pair(2)
    for game in (plain, cached):
        game.tiles[(3, 3)].state = sf.TileState.FALLEN
        game.tiles[(3, 3)].fallen_at = 1.0
        game.elapsed = 5.0
    _same(plain, cached, (1280, 720), "ya caída")
    for game in (plain, cached):
        game.elapsed = 1.1
    _same(plain, cached, (1280, 720), "otra vez cayendo")


def test_restart_gets_a_fresh_floor():
    plain, cached = _pair(4)
    size = (1280, 720)
    _drive(plain, cached, 6.0, size, seed=3)
    for game in (plain, cached):
        game.elapsed = 100.0
        for tile in game.tiles.values():
            tile.state = sf.TileState.FALLEN
            tile.fallen_at = 0.0
    _same(plain, cached, size, "todo caído")
    for game in (plain, cached):
        game.init(game.players, game.screen_size)
    _same(plain, cached, size, "reiniciada")
    _drive(plain, cached, 3.0, size, seed=4)


def test_resolution_changes_between_frames():
    plain, cached = _pair(4)
    for size in (SIZES[0], SIZES[1], SIZES[0], SIZES[3], SIZES[2]):
        _drive(plain, cached, 1.0, size, seed=sum(size))


@pytest.mark.parametrize("size", [(1280, 720), (1000, 720), (1280, 500)])
def test_changing_only_one_dimension(size):
    """El alto o el ancho por separado también invalidan las capas."""
    plain, cached = _pair(4)
    _same(plain, cached, (1280, 720), "base")
    for game in (plain, cached):
        game.tiles[(2, 2)].state = sf.TileState.FALLEN
        game.tiles[(2, 2)].fallen_at = -10.0
    _same(plain, cached, size, "otra medida")
    _same(plain, cached, (1280, 720), "de vuelta")


def test_layers_are_reused_and_not_rebuilt_every_frame():
    cached = _game(True)
    screen = pygame.display.get_surface()
    cached.render(screen, cached.players, 0.0)
    void, floor = cached._void_layer[1], cached._floor_layer
    for _ in range(3):
        cached.render(screen, cached.players, 0.0)
    assert cached._void_layer[1] is void and cached._floor_layer is floor


def test_render_without_a_display():
    pygame.display.quit()
    plain, cached = _pair(3)
    for game in (plain, cached):
        game.tiles[(1, 1)].state = sf.TileState.CRACKED
        game.tiles[(1, 1)].time_left = 0.1
    a, b = pygame.Surface((1280, 720)), pygame.Surface((1280, 720))
    plain.render(a, plain.players, 0.0)
    cached.render(b, cached.players, 0.0)
    assert pygame.image.tobytes(a, "RGB") == pygame.image.tobytes(b, "RGB")


# ---------------------------------------------------------------- tarjetas y avisos (sprites)

# Los avatares parpadean cuando t % 3.6 > 3.45: T0 queda fuera de esa ventana y BLINK dentro.
T0 = 3.6 * 20 + 0.1
BLINK = T0 + 3.4
assert T0 % 3.6 < 3.45 and BLINK % 3.6 > 3.45


@pytest.mark.parametrize("size", SIZES)
def test_hud_blink_and_every_shape(size):
    plain, cached = _pair(8)
    for i, game in enumerate((plain, cached)):
        for n, shape in enumerate(PLAYER_SHAPES * 2):
            if n < len(game.players):
                game.players[n].shape = shape
                game.walkers[game.players[n].id].player = game.players[n]
    for now in (T0, BLINK, T0, BLINK + 0.1):
        _same(plain, cached, size, f"t={now}", now=now)


def test_each_hud_field_in_isolation():
    plain, cached = _pair(4)
    size = (1280, 720)
    _same(plain, cached, size, "base", now=T0)
    changes = {
        "nombre": lambda p: setattr(p, "name", "Otro nombre largo"),
        "color": lambda p: setattr(p, "color", "#123456"),
        "forma": lambda p: setattr(p, "shape", "star"),
    }
    for label, change in changes.items():
        for game in (plain, cached):
            change(game.walkers["p2"].player)
        _same(plain, cached, size, label, now=T0)
    for game in (plain, cached):  # un jugador se cae y otro se desconecta
        game.walkers["p3"].eliminated_at, game.walkers["p3"].fell = 1.0, True
    _same(plain, cached, size, "eliminado", now=T0)
    for game in (plain, cached):
        game.disconnect_player("p1")
    _same(plain, cached, size, "desconectado", now=T0)
    _same(plain, cached, size, "parpadeo", now=BLINK)


def test_jump_bar_and_timer_follow_the_game():
    plain, cached = _pair(3)
    size = (1280, 720)
    for elapsed in (0.0, 0.5, 1.4, 1.6, 12.3, 29.9, 30.0, 31.0, 32.4, 32.6, 45.0, 59.9, 61.0):
        for game in (plain, cached):
            game.elapsed = elapsed
            game.walkers["p1"].jump_ready_at = elapsed + 1.3
            game.walkers["p2"].jump_ready_at = elapsed + 0.4
        _same(plain, cached, size, f"{elapsed} s")


def test_sprite_cache_is_bounded():
    cached = _game(True, 8)
    screen = pygame.display.get_surface()
    for second in range(61):
        cached.elapsed = float(second)
        for walker in cached.walkers.values():  # nombres nuevos cada vez: tarjetas nuevas
            walker.player.name = f"J{second}"
        cached.render(screen, cached.players, T0 + (second % 2) * 3.4)
        assert len(cached._sprites) <= 96
