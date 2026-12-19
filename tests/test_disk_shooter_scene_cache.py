"""
Los discos dibujan con una capa (fondo y arena) y sprites en caché (tarjetas del marcador, cartel del
tiempo y placas de las retículas). Todo debe verse igual al píxel que dibujarlo a mano en cada
fotograma (`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import disk_shooter as ds
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]
DIRS = ["up", "down", "left", "right", "none"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, size=(1280, 720)) -> ds.DiskShooterMinigame:
    pygame.init()
    return ds.DiskShooterMinigame(
        players=players or [_player(i) for i in range(1, n + 1)],
        screen_size=size, sound_engine=SoundEngine(auto_init=False),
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
    assert _shot(game, size, now, True) == _shot(game, size, now, False)


def _bot_step(game, rng: random.Random) -> None:
    for c in list(game.crosshairs.values()):
        if rng.random() < 0.08:
            game.handle_input(c.player, "direction_change", direction=rng.choice(DIRS))
        if rng.random() < 0.06:
            if game.discs and rng.random() < 0.7:  # puntería de bot: salta sobre un disco
                disc = rng.choice(game.discs)
                c.x, c.y = disc.x, disc.y
            game.handle_input(c.player, "press", button="a")


@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n)
    random.seed(n)
    rng = random.Random(7)
    pops = False
    for frame in range(3000):
        _bot_step(game, rng)
        if frame == 300 and n > 2:
            game.disconnect_player("p2")
        game.update(1 / 20)
        pops = pops or bool(game.pops)
        if frame % 3 == 0 or frame < 30:
            assert_same(game, now=frame / 20 + 0.02)
        if game.is_finished():
            break
    assert_same(game, now=game.elapsed)
    assert pops
    assert game.is_finished()


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400), (200, 120), (60, 700)])
@pytest.mark.parametrize("n", [2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n, size=size)
    random.seed(size[0] + n)
    rng = random.Random(size[0] + n)
    for frame in range(160):
        _bot_step(game, rng)
        if frame == 60:
            game.disconnect_player("p2")
        game.update(1 / 10)
        if frame % 8 == 0:
            assert_same(game, size, now=frame / 10)
            assert_same(game, now=frame / 10)  # la pantalla no coincide con la arena del juego


def test_time_pill_texts_and_colours():
    game = _game(3)
    for elapsed in (0.0, 0.4, 1.0, 20.0, 34.9, 35.0, 35.1, 44.9, 45.0):
        game.elapsed = elapsed
        for spawned in (0, 1, 9, 10, 35):
            game.spawned = spawned
            assert_same(game)
            assert_same(game, (640, 360))


def test_hits_change_only_the_scoreboard_card():
    game = _game(4)
    assert_same(game)
    for hits in (1, 2, 9, 10, 99, 100):
        game.crosshairs["p2"].hits = hits
        assert_same(game)
        assert_same(game, (700, 400))


def test_connection_state_and_colour_of_the_card():
    game = _game(3)
    assert_same(game)
    game.disconnect_player("p2")
    assert_same(game)
    assert_same(game, (900, 500))


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_with_blink_and_recoil(shape):
    for connected in (True, False):
        for now in (0.0, 3.5, 3.44, 3.46, 3.6, 7.2):
            game = _game(players=[_player(1, shape=shape), _player(2), _player(3)])
            if not connected:
                game.disconnect_player("p1")
            game.crosshairs["p2"].recoil = ds.RECOIL_DURATION * 0.7
            assert_same(game, now=now)
            assert_same(game, (640, 360), now=now)
            assert_same(game, (1000, 560), now=now)


def test_player_fields_change_one_at_a_time():
    base = dict(color="#FF5964", shape="circle", name="Ana")
    game = _game(players=[_player(1, **base), _player(2)])
    assert_same(game)
    changes = [dict(color="#38B6FF"), dict(shape="square"), dict(shape="star"), dict(name="Luis"),
               dict(name="Marta con nombre largo"), dict(color="#8D99AE")]
    for change in changes:
        player = _player(1, **{**base, **change})
        game.players[0] = player
        game.crosshairs["p1"].player = player
        assert_same(game)
        assert_same(game, (640, 360))
    # el número va en la placa (mismo id, otro número)
    game.crosshairs["p1"].player = Player(id="p1", number=7, name="Ana", color="#FF5964", shape="circle",
                                          connected_at=1.0, last_ping_at=0.0)
    assert_same(game)
    game.crosshairs["p1"].player = Player(id="p1", number=3, name="Ana", color="#FF5964", shape="circle",
                                          connected_at=1.0, last_ping_at=0.0)
    assert_same(game)
    # el mismo id con otro color en la placa
    game.crosshairs["p1"].player = _player(1, color="#7AE582")
    assert_same(game)


def test_tag_at_every_edge_of_the_arena():
    game = _game(8)
    arena = game.arena_rect
    spots = [(arena.left, arena.top), (arena.right, arena.top), (arena.left, arena.bottom),
             (arena.right, arena.bottom), (arena.centerx, arena.bottom), (arena.left, arena.centery),
             (arena.right, arena.centery), (arena.centerx, arena.top)]
    for i, (x, y) in enumerate(spots, 1):
        c = game.crosshairs[f"p{i}"]
        c.x, c.y = float(x), float(y)
    for recoil in (0.0, 0.5, ds.RECOIL_DURATION):
        for c in game.crosshairs.values():
            c.recoil = recoil
        assert_same(game)
        assert_same(game, (700, 400))
        assert_same(game, (1280, 740))


def test_discs_and_pops_over_everything():
    game = _game(4)
    for i in range(12):
        game.spawn_disc(x=300.0 + 70 * i, y=260.0 + 30 * (i % 5), vx=0.0, vy=0.0, lifetime=4.0)
        game.discs[-1].age = 0.3 * (i % 7)
    for c in game.crosshairs.values():
        c.x, c.y = game.discs[3].x, game.discs[3].y
    game.handle_input(_player(1), "press", button="a")
    for _ in range(25):
        assert_same(game)
        assert_same(game, (900, 500))
        game.update(0.02)


def test_restart_rebuilds_the_arena_layer():
    game = _game(4)
    assert_same(game)
    game.init([_player(i) for i in range(1, 3)], (1000, 600))
    assert_same(game, (1000, 600))
    assert_same(game, (1280, 720))
    game.init([_player(i) for i in range(1, 6)], (1280, 720))
    assert_same(game)


def test_arena_change_alone_invalidates_the_layer():
    game = _game(4)
    assert_same(game)
    game.arena_rect = pygame.Rect(40, 170, 1180, 500)
    assert_same(game)


def test_sprites_are_really_used():
    game = _game(4)
    assert_same(game)
    assert any(v is not None for v in game._tags.values())
    assert any(v is not None for v in game._hud_cards.values())
    assert any(v is not None for v in game._pills.values())
    assert game._scene is not None


@pytest.mark.parametrize("axis", ["width", "height", "both"])
def test_every_size_changes_the_caches(axis):
    """Cada tamaño por separado: ancho (tarjetas y capa), alto (escala) y los dos a la vez."""
    game = _game(4)
    sizes = []
    for step in range(0, 40):
        if axis == "width":
            sizes.append((1100 + 9 * step, 720))
        elif axis == "height":
            sizes.append((1900, 400 + 8 * step))
        else:
            sizes.append((700 + 13 * step, 400 + 7 * step))
    for i, size in enumerate(sizes):
        assert_same(game, size, now=i * 0.7)


@pytest.mark.parametrize("n", [4, 8])
def test_scale_changes_one_pixel_at_a_time(n):
    """Escalas casi iguales (el tamaño de la tarjeta puede no cambiar); tamaños de tarjeta que cambian con el ancho."""
    game = _game(n)
    for i, h in enumerate(range(560, 740, 3)):
        assert_same(game, (2000, h), now=i * 0.4)
    for i, w in enumerate(range(520, 1500, 17)):
        assert_same(game, (w, 720), now=i * 0.4)


@pytest.mark.parametrize("shape", ["star", "drop"])
@pytest.mark.parametrize("width", [2133, 2134, 2240, 3600, 3601, 4000])
def test_avatars_whose_radius_truncates_vertices_are_drawn_by_hand(shape, width):
    """Radio 25 (escala 1,67 en la tarjeta, 2,78 en la placa): la estrella y la gota truncan según la posición."""
    game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3, shape=shape)],
                 size=(width, width * 9 // 16))
    rng = random.Random(width)
    for i in range(12):
        for c in game.crosshairs.values():
            c.x = rng.uniform(game.arena_rect.left, game.arena_rect.right)
            c.y = rng.uniform(game.arena_rect.top, game.arena_rect.bottom)
        assert_same(game, (width, width * 9 // 16), now=i * 0.9)


def test_every_height_one_by_one_around_the_thresholds_of_the_pill():
    """El cartel mide lo mismo en escalas distintas y cambian el borde, la sombra o la letra: clave con la escala."""
    game = _game(3)
    for h in range(200, 420):
        assert_same(game, (2000, h), now=0.5)
