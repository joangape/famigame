"""
Serpientes dibuja con una capa (fondo y rastros) a la que solo se añaden las celdas nuevas, y con
sprites en caché (tarjetas de los jugadores y carteles). Todo debe verse igual al píxel que dibujarlo
a mano en cada fotograma (`scene_cache_enabled = False`), también cuando cambia un solo campo de la
clave de cada caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import snakes as sn
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None) -> sn.SnakesMinigame:
    pygame.init()
    return sn.SnakesMinigame(
        players=players or [_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False)
    )


def _shot(game, size: tuple[int, int], now: float, cached: bool) -> bytes:
    surface = pygame.Surface(size)
    surface.fill((1, 2, 3))  # lo que no se dibuja se nota
    game.scene_cache_enabled = cached
    try:
        game.render(surface, game.players, now)
    finally:
        game.scene_cache_enabled = True
    return pygame.image.tostring(surface, "RGB")


def assert_same(game, size: tuple[int, int] = (1280, 720), now: float = 1.0) -> None:
    """Dibuja con las cachés (la partida las conserva de la llamada anterior) y a mano, y compara."""
    cached = _shot(game, size, now, True)
    reference = _shot(game, size, now, False)
    assert cached == reference


def _bot_step(game, rng: random.Random) -> None:
    for snake in game.snakes.values():
        roll = rng.random()
        if roll < 0.08:
            game.handle_input(snake.player, "direction", direction=rng.choice(list(sn.DIRECTIONS)))
        elif roll < 0.10:
            game.handle_input(snake.player, "press", button="a")
        elif roll < 0.12:
            game.handle_input(snake.player, "press", button="b")


def _run(game, frames: int, seed: int, size=(1280, 720), every: int = 1, dt: float = 1 / 60) -> int:
    rng = random.Random(seed)
    crashes = 0
    for frame in range(frames):
        _bot_step(game, rng)
        game.update(dt)
        if frame % every == 0:
            assert_same(game, size, now=frame * dt)
        crashes = sum(1 for s in game.snakes.values() if s.crash_cell is not None)
    return crashes


# --- Partidas enteras ---------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n)
    crashes = _run(game, 700, seed=n, every=2)
    assert crashes >= 1


def test_many_games_with_long_trails_and_restart():
    for seed in range(3):
        game = _game(8)
        _run(game, 500, seed=seed + 20, every=5)
        game.init(game.players, game.screen_size)  # reinicio: la capa se vuelve a hacer
        _run(game, 200, seed=seed + 40, every=5)


@pytest.mark.parametrize("size", [(640, 360), (853, 480), (896, 504), (960, 540), (1280, 800), (1920, 1080), (800, 600), (400, 225)])
def test_other_sizes(size):
    game = _game(4)
    _run(game, 300, seed=3, size=size, every=7)


def test_resize_midgame():
    game = _game(4)
    _run(game, 150, seed=4, every=10)
    assert_same(game, (640, 360))
    assert_same(game, (1280, 720))


def test_pause_and_disconnect():
    game = _game(4)
    _run(game, 120, seed=5, every=10)
    game.on_pause()
    assert_same(game)
    game.on_resume()
    game.disconnect_player("p2")
    assert_same(game)
    _run(game, 60, seed=6, every=10)


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
@pytest.mark.parametrize("now", [0.0, 1.0, 3.5, 3.5999, 7.2 + 3.5])
def test_every_shape_alive_and_out(shape, now):
    players = [_player(1, shape=shape), _player(2, shape=shape, color="#FFFFFF"), _player(3), _player(4)]
    game = _game(players=players)
    game.elapsed = sn.START_DELAY
    assert_same(game, now=now)
    game.disconnect_player("p1")
    assert_same(game, now=now)


def test_speedup_pill_and_big_elapsed():
    game = _game(4)
    game.elapsed = sn.SPEEDUP_START + 5
    assert_same(game)
    game.elapsed = 123.4
    assert_same(game)


# --- Cada campo de la clave, cambiado por separado ----------------------------------------------------


def _warm(game, size=(1280, 720), now: float = 1.0) -> None:
    game.elapsed = sn.START_DELAY
    _shot(game, size, now, True)  # llena las cachés


def test_card_key_name():
    game = _game(4)
    _warm(game)
    game.snakes["p1"].player.name = "Otro"
    assert_same(game)


def test_card_key_color():
    game = _game(4)
    _warm(game)
    game.snakes["p1"].player.color = "#123456"
    assert_same(game)


def test_card_key_shape():
    game = _game(4)
    _warm(game)
    game.snakes["p1"].player.shape = "triangle" if game.snakes["p1"].player.shape != "triangle" else "diamond"
    assert_same(game)


def test_card_key_alive():
    game = _game(4)
    _warm(game)
    game.disconnect_player("p1")
    assert_same(game)


def test_card_key_blink():
    game = _game(4)
    _warm(game, now=1.0)
    assert_same(game, now=3.5)
    assert_same(game, now=1.0)


def test_card_key_size_and_scale():
    game = _game(4)
    _warm(game)
    assert_same(game, (1000, 720))  # misma escala, tarjetas más estrechas
    assert_same(game, (640, 360))


def test_card_key_player_count():
    game = _game(4)
    _warm(game)
    game.players = game.players[:2]
    for pid in ("p3", "p4"):
        del game.snakes[pid]
    assert_same(game)


def test_pill_key_text_and_fill():
    game = _game(4)
    _warm(game)
    game.elapsed = 5.0
    assert_same(game)
    game.elapsed = sn.SPEEDUP_START
    assert_same(game)  # sale el cartel de «Más rápido» (otro color y texto)
    game.disconnect_player("p1")
    assert_same(game)  # cambia «Quedan N»


def test_sprite_cache_is_bounded():
    game = _game(4)
    _warm(game)
    for seconds in range(300):
        game.elapsed = float(seconds)
        _shot(game, (1280, 720), 1.0, True)
    assert len(game._sprites) <= 96


def test_cache_off_keeps_no_scene():
    game = _game(4)
    _shot(game, (1280, 720), 1.0, False)
    assert game._scene is None and not game._sprites


def test_card_key_width_only():
    game = _game(8)
    _warm(game, (640, 360))
    assert_same(game, (1280, 360))  # misma escala, tarjetas más anchas
    game = _game(8)
    _warm(game, (896, 504))
    assert_same(game, (1280, 504))  # lo mismo con escala de sprites


@pytest.mark.parametrize("first, second", [
    ((609, 342), (615, 345)), ((615, 345), (609, 342)), ((400, 225), (403, 227)), ((606, 340), (609, 342)),
    ((900, 504), (902, 719)), ((902, 719), (900, 504)), ((907, 510), (1299, 511)),
])
def test_scale_changes_with_same_sizes(first, second):
    """Escalas distintas que dan las mismas medidas enteras: todo lo demás que depende de la escala cambia."""
    game = _game(4)
    _warm(game, first)
    assert_same(game, second)
    game.elapsed = sn.SPEEDUP_START
    assert_same(game, first)
