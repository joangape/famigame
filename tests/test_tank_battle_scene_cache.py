"""Las capas y sprites en caché de la pelea de tanques no cambian ni un píxel respecto a dibujarlo todo."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import tank_battle as tb
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

SIZES = [(1280, 720), (960, 540), (1920, 1080), (1000, 400), (640, 360), (1600, 720)]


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


def _game(cache: bool, n: int = 4, seed: int = 3) -> tb.TankBattleMinigame:
    game = tb.TankBattleMinigame(players=_players(n), sound_engine=SoundEngine(auto_init=False))
    game.scene_cache_enabled = cache
    game.set_map(tb.generate_walls(random.Random(seed)))
    return game


def _pair(n: int = 4, seed: int = 3):
    return _game(False, n, seed), _game(True, n, seed)


def _frame(game, size, now=1.0) -> bytes:
    screen = pygame.display.get_surface()
    if screen.get_size() != size:
        screen = pygame.display.set_mode(size)
    screen.fill((1, 2, 3))
    game.render(screen, game.players, now)
    return pygame.image.tobytes(screen, "RGB")


def _same(plain, cached, size, label="", now=1.0):
    assert _frame(cached, size, now) == _frame(plain, size, now), (size, label, now)


def _both(plain, cached, fn):
    for game in (plain, cached):
        fn(game)


@pytest.fixture(autouse=True)
def _display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    yield
    pygame.quit()


def _drive(plain, cached, seconds, size, every=3, step=0.05, hurt=True):
    """
    Juega lo mismo en las dos partidas y compara el dibujo cada `every` fotogramas. Con `hurt`,
    los tanques reciben daño de vez en cuando (los bots no apuntan) hasta caer, uno a uno.
    """
    dirs = ["up", "right", "down", "left", "up", "none"]
    seen = {"shots": 0, "blasts": 0}
    for frame in range(int(seconds / step)):
        for game in (plain, cached):
            ids = list(game.tanks)
            if hurt and frame % 23 == 5 and len(ids) > 2 and frame > 20:
                game._damage(game.tanks[ids[(frame // 23) % (len(ids) - 1) + 1]],
                             tb.MISSILE if frame % 2 else tb.BULLET)
            for i, player in enumerate(game.players):
                if frame % 13 == 0:
                    game.handle_input(player, "direction", direction=dirs[(frame // 13 + i) % 6])
                if frame % 7 == i % 7:
                    game.handle_input(player, "press", button="a" if frame % 3 else "b")
                elif frame % 7 == (i + 3) % 7:
                    game.handle_input(player, "release", button="a")
            game.update(step)
        seen["shots"] += bool(cached.shots)
        seen["blasts"] += bool(cached.blasts)
        if frame % every == 0:
            _same(plain, cached, size, f"fotograma {frame}", now=frame * step)
    return seen


@pytest.mark.parametrize("count", [2, 4, 8])
def test_a_whole_match_at_full_size(count):
    plain, cached = _pair(count)
    # Más largo que cualquier partida real: caen tanques, hay disparos, explosiones y parpadeos.
    seen = _drive(plain, cached, 40.0, (1280, 720), every=2)
    assert seen["shots"] > 20 and seen["blasts"] > 5
    assert any(t.health < tb.MAX_HEALTH for t in cached.tanks.values())
    if count > 2:
        assert any(not t.alive for t in cached.tanks.values())
    assert cached._hud_cards and cached._avatars and cached._scene_layer is not None


@pytest.mark.parametrize("size", SIZES[1:])
def test_a_match_at_other_sizes(size):
    plain, cached = _pair(4)
    _drive(plain, cached, 12.0, size, every=3)


def test_the_avatars_blink_at_the_same_moments():
    plain, cached = _pair(4)
    for now in (0.0, 3.4, 3.44, 3.451, 3.5, 3.59, 3.61, 7.0, 7.05, 7.2, 7.25, 7.3, 10.8, 10.9, 100.37):
        _same(plain, cached, (1280, 720), now=now)


def test_each_health_value_and_each_destroyed_state():
    plain, cached = _pair(4)
    for health in list(range(tb.MAX_HEALTH, -1, -1)) + [5]:
        for i, tank_id in enumerate(("p1", "p2", "p3", "p4")):
            for game in (plain, cached):
                game.tanks[tank_id].health = max(0, health - i) if i else health
        _same(plain, cached, (1280, 720), f"vida {health}")
    for tank_id in ("p2", "p3"):
        for game in (plain, cached):
            game.tanks[tank_id].destroyed_at = 1.0
        _same(plain, cached, (1280, 720), f"{tank_id} destruido")
    for game in (plain, cached):
        game.tanks["p2"].health = 7  # destruido con la vida que quedaba: sigue contando las barras
    _same(plain, cached, (1280, 720), "destruido con vida")
    for game in (plain, cached):
        game.tanks["p2"].destroyed_at = None  # revive
    _same(plain, cached, (1280, 720), "revive")


def test_hit_flash_and_aim_do_not_leave_stale_sprites():
    plain, cached = _pair(2)
    for k in range(40):
        for game in (plain, cached):
            tank = game.tanks["p1"]
            tank.angle = k * 0.4
            tank.hit_flash = 0.1 if k % 3 == 0 else 0.0
            tank.x += 7.3
        _same(plain, cached, (1280, 720), f"giro {k}", now=k * 0.37)


def test_player_appearance_changes_one_field_at_a_time():
    plain, cached = _pair(4)
    size = (1280, 720)
    _same(plain, cached, size, "inicio")
    changes = [("name", "Otro nombre largo"), ("name", "Ana"), ("color", "#06D6A0"), ("color", "#118AB0"),
               ("shape", "square"), ("shape", "triangle"), ("shape", "star"), ("shape", "diamond"),
               ("shape", "drop"), ("shape", "circle")]
    for field, value in changes:
        for game in (plain, cached):
            setattr(game.tanks["p2"].player, field, value)
        _same(plain, cached, size, f"{field}={value}")
        _same(plain, cached, size, f"{field}={value}", now=3.5)


def test_every_shape_and_color():
    plain, cached = _pair(4)
    for shape in PLAYER_SHAPES:
        for color in PLAYER_COLORS:
            for game in (plain, cached):
                for tank in game.tanks.values():
                    tank.player.shape, tank.player.color = shape, color
            _same(plain, cached, (1280, 720), f"{shape} {color}")


@pytest.mark.parametrize("count", [2, 4, 8])
def test_resolution_changes_on_the_same_game(count):
    plain, cached = _pair(count)
    for size in SIZES + SIZES[::-1] + [(1280, 720)]:
        _same(plain, cached, size)
        _both(plain, cached, lambda g: g.update(0.1))
        _same(plain, cached, size, "después de jugar")


def test_card_width_and_scale_change_independently():
    """Con la misma escala el ancho de la tarjeta cambia con la anchura; con el mismo ancho, con la escala."""
    plain, cached = _pair(8)
    for size in [(1280, 720), (1600, 720), (1300, 720), (1300, 730), (1300, 760), (1300, 800), (1280, 720)]:
        _same(plain, cached, size)


def test_a_new_map_replaces_the_cached_walls():
    plain, cached = _pair(4)
    _same(plain, cached, (1280, 720))
    for seed in (4, 5, 6):
        walls = tb.generate_walls(random.Random(seed))
        _both(plain, cached, lambda g, w=walls: g.set_map(w))
        _same(plain, cached, (1280, 720), f"mapa {seed}")
    _both(plain, cached, lambda g: g.set_map(set()))
    _same(plain, cached, (1280, 720), "sin paredes")


def test_one_wall_changes_at_a_time():
    plain, cached = _pair(2)
    for cell in [(3, 3), (10, 7), (3, 4), (20, 2), (3, 3)]:
        for game in (plain, cached):
            game.walls = (set(game.walls) | {cell}) if cell not in game.walls else (set(game.walls) - {cell})
        _same(plain, cached, (1280, 720), str(cell))


def test_restart_with_init():
    plain, cached = _pair(4)
    _drive(plain, cached, 6.0, (1280, 720), every=5)
    for game in (plain, cached):
        game.init(_players(3), (1280, 720))
    walls = tb.generate_walls(random.Random(11))
    _both(plain, cached, lambda g: g.set_map(walls))
    _same(plain, cached, (1280, 720), "tras reiniciar")


def test_the_card_cache_is_bounded():
    cached = _game(True, 4)
    screen = pygame.display.get_surface()
    for k in range(600):
        for tank in cached.tanks.values():
            tank.health = k % 11
            tank.player.name = f"N{k}"
        cached.render(screen, cached.players, 0.0)
        assert len(cached._hud_cards) <= 200


def test_cache_off_keeps_no_surfaces():
    plain = _game(False, 4)
    _frame(plain, (1280, 720))
    assert plain._scene_layer is None and not plain._hud_cards and not plain._avatars


def test_render_does_not_mutate_the_state():
    plain, cached = _pair(4)
    _drive(plain, cached, 3.0, (1280, 720), every=100)
    before = [(t.x, t.y, t.angle, t.health) for t in cached.tanks.values()]
    for now in (0.0, 3.5, 9.0):
        _frame(cached, (1280, 720), now)
    assert before == [(t.x, t.y, t.angle, t.health) for t in cached.tanks.values()]


def test_scale_alone_changes_the_cards():
    """
    Dos escalas con la misma altura y anchura de tarjeta pueden diferir en otras medidas
    (int(56 * s) cambia entre 1,0178 y 1,0180 sin que cambie int(58 * s)): la escala va en la clave.
    """
    plain, cached = _pair(2)
    for size in [(2000, 733), (1304, 2000), (2000, 733), (1302, 2000), (1303, 2000)]:
        _same(plain, cached, size)
    plain, cached = _pair(2)
    for h in range(700, 760):
        _same(plain, cached, (2000, h), f"h={h}")
    for w in range(1270, 1340):
        _same(plain, cached, (w, 2000), f"w={w}")
