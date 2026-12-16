"""Las capas y sprites en caché del sumo no cambian ni un píxel respecto a dibujarlo todo."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import sumo
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

SIZES = [(1280, 720), (960, 540), (1920, 1080), (1000, 400), (640, 360), (1600, 720), (400, 300)]
DIRS = ["up", "right", "down", "left", "none"]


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


def _game(cache: bool, n: int = 4) -> sumo.SumoMinigame:
    game = sumo.SumoMinigame(players=_players(n), sound_engine=SoundEngine(auto_init=False))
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


def _drive(plain, cached, seconds, size, every=3, step=0.05, start=0.0):
    """Juega lo mismo en las dos partidas y compara el dibujo cada `every` fotogramas."""
    _both(plain, cached, lambda g: setattr(g, "elapsed", start))
    seen = {"planted": 0, "charging": 0, "out": 0, "shrinking": 0, "trail": 0, "fall": 0}
    for frame in range(int(seconds / step)):
        for game in (plain, cached):
            for i, player in enumerate(game.players):
                if frame % 11 == 0:
                    game.handle_input(player, "direction", direction=DIRS[(frame // 11 + i) % 5])
                if frame % 37 == i:
                    game.handle_input(player, "press", button="a")
                if frame % 53 == i + 5:
                    game.handle_input(player, "press", button="b")
            game.update(step)
        w = list(cached.wrestlers.values())
        seen["planted"] += any(cached.planted(x) for x in w)
        seen["charging"] += any(cached.charging(x) for x in w)
        seen["out"] += any(not x.alive for x in w)
        seen["shrinking"] += cached.elapsed > sumo.SHRINK_START
        seen["trail"] += any(x.trail for x in w)
        seen["fall"] += any(x.fell and cached.elapsed - x.eliminated_at < sumo.FALL_ANIMATION for x in w)
        if frame % every == 0:
            _same(plain, cached, size, f"fotograma {frame}", now=frame * step)
    return seen


@pytest.mark.parametrize("count", [2, 4, 8])
def test_a_whole_match_at_full_size(count):
    plain, cached = _pair(count)
    seen = _drive(plain, cached, 30.0, (1280, 720), every=1, step=0.04)
    assert seen["planted"] > 5 and seen["charging"] > 5 and seen["trail"] > 5
    assert seen["out"] > 0 and seen["fall"] > 0
    assert cached._backdrop is not None and cached._sprites


@pytest.mark.parametrize("count", [2, 4, 8])
def test_the_late_game_with_the_ring_shrinking(count):
    plain, cached = _pair(count)
    seen = _drive(plain, cached, 40.0, (1280, 720), every=1, step=0.05, start=29.0)
    assert seen["shrinking"] > 400 and seen["out"] > 0


@pytest.mark.parametrize("size", SIZES[1:])
def test_a_match_at_other_sizes(size):
    plain, cached = _pair(4)
    _drive(plain, cached, 12.0, size, every=2, step=0.04)
    _drive(plain, cached, 14.0, size, every=2, step=0.1, start=29.0)


def test_every_ring_radius_and_blink_phase():
    """Cada radio (hasta que desaparece) y las dos fases del parpadeo de las franjas."""
    plain, cached = _pair(4)
    for size in [(1280, 720), (640, 360), (1000, 400), (1920, 1080)]:
        e = 29.5
        while e < 100.0:
            _both(plain, cached, lambda g, e=e: setattr(g, "elapsed", e))
            _same(plain, cached, size, f"elapsed {e:.3f}")
            e += 0.0373


def test_the_ring_after_the_match_is_decided():
    plain, cached = _pair(3)
    for e in (31.0, 35.2, 41.0):
        _both(plain, cached, lambda g, e=e: (setattr(g, "elapsed", e), setattr(g, "_decided_at", e - 0.3)))
        _same(plain, cached, (1280, 720), f"decidida {e}")
        _both(plain, cached, lambda g, e=e: setattr(g, "_decided_at", None))
        _same(plain, cached, (1280, 720), f"sin decidir {e}")


def test_the_ring_grows_back_and_changes_size_between_frames():
    plain, cached = _pair(4)
    for e in (60.0, 5.0, 45.0, 44.9, 20.0, 30.2, 29.0, 90.0, 0.0, 33.0, 33.1, 33.2):
        _both(plain, cached, lambda g, e=e: setattr(g, "elapsed", e))
        for size in [(1280, 720), (1000, 400)]:
            _same(plain, cached, size, f"elapsed {e}")


def test_the_ring_follows_a_resolution_change_in_every_state():
    plain, cached = _pair(4)
    for e in (0.0, 31.0, 31.1, 35.0, 60.0):
        _both(plain, cached, lambda g, e=e: setattr(g, "elapsed", e))
        for size in SIZES + SIZES[::-1]:
            _same(plain, cached, size, f"elapsed {e}")


def test_the_avatars_blink_at_the_same_moments():
    plain, cached = _pair(4)
    for now in (0.0, 3.4, 3.44, 3.451, 3.5, 3.59, 3.61, 7.0, 7.05, 7.2, 7.25, 7.3, 10.8, 10.9, 100.37):
        _same(plain, cached, (1280, 720), now=now)
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("eliminated_at", 0.5))
        _same(plain, cached, (1280, 720), "fuera", now=now)
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("eliminated_at", None))


def test_planting_and_charging_one_at_a_time():
    plain, cached = _pair(4)
    size = (1280, 720)
    _same(plain, cached, size, "inicio")
    for field, value in [("plant_until", 99.0), ("plant_until", 0.0), ("charge_until", 99.0),
                         ("charge_until", 0.0), ("plant_ready_at", 1.4), ("plant_ready_at", 0.0),
                         ("charge_ready_at", 0.75), ("charge_ready_at", 0.001), ("charge_ready_at", 0.0),
                         ("charge_ready_at", 1.5), ("plant_ready_at", 2.5), ("plant_ready_at", 1e-18),
                         ("plant_ready_at", 0.0)]:
        _both(plain, cached, lambda g: setattr(g.wrestlers["p3"], field, value))
        _same(plain, cached, size, f"{field}={value}")
        _same(plain, cached, size, f"{field}={value}", now=3.5)


def test_every_cooldown_value_on_every_card():
    plain, cached = _pair(8)
    for k in range(0, 61):
        for game in (plain, cached):
            game.elapsed = 5.0 + k * 0.05
            for i, w in enumerate(game.wrestlers.values()):
                w.charge_ready_at = 5.0 + (i * 0.2) % 1.5 + 1e-9 * i
                w.plant_ready_at = 5.0 + (i * 0.5) % 2.5
        _same(plain, cached, (1280, 720), f"k={k}")
        _same(plain, cached, (960, 540), f"k={k}")


def test_player_appearance_changes_one_field_at_a_time():
    plain, cached = _pair(4)
    size = (1280, 720)
    _same(plain, cached, size, "inicio")
    changes = [("name", "Otro nombre largo"), ("name", "Ana"), ("name", ""), ("name", "123456789"),
               ("name", "1234567890"), ("name", "12345678X"), ("name", "123456789X"),
               ("name", "WWWWWWWWWWWW"), ("name", "iiiiiiiiii"), ("color", "#06D6A0"), ("color", "#118AB0"),
               ("shape", "square"), ("shape", "triangle"), ("shape", "star"), ("shape", "diamond"),
               ("shape", "drop"), ("shape", "circle")]
    for field, value in changes:
        _both(plain, cached, lambda g: setattr(g.players[1], field, value))
        for count_out in (False, True):
            for game in (plain, cached):
                game.wrestlers["p2"].eliminated_at = 0.5 if count_out else None
                game.wrestlers["p2"].plant_until = 99.0 if count_out else 0.0
            _same(plain, cached, size, f"{field}={value} {count_out}")
            _same(plain, cached, size, f"{field}={value} {count_out}", now=3.5)
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("plant_until", 99.0))
        _same(plain, cached, size, f"{field}={value} plantado")
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("plant_until", 0.0))


def test_every_shape_color_and_position():
    plain, cached = _pair(4)
    import random
    rng = random.Random(7)
    for shape in PLAYER_SHAPES:
        for color in PLAYER_COLORS:
            for game in (plain, cached):
                for p in game.players:
                    p.shape, p.color = shape, color
            for _ in range(4):
                x, y = rng.uniform(300, 900), rng.uniform(200, 600)
                for game in (plain, cached):
                    for k, w in enumerate(game.wrestlers.values()):
                        w.x, w.y = x + 61.37 * k, y + 0.5 * k
                        w.plant_until = 99.0 if k % 2 else 0.0
                _same(plain, cached, (1280, 720), f"{shape} {color}", now=rng.uniform(0, 20))


def test_wrestlers_partly_outside_the_screen():
    plain, cached = _pair(4)
    for size in [(1280, 720), (640, 360)]:
        for x, y in [(-20, -20), (1290, 730), (5, 700), (1275, 10), (640, -30), (640, 760)]:
            for game in (plain, cached):
                for k, w in enumerate(game.wrestlers.values()):
                    w.x, w.y = x + 3 * k, y
                    w.plant_until = 99.0 if k % 2 else 0.0
            _same(plain, cached, size, f"{x},{y}")


def test_sidebar_texts_and_the_eliminated_counter():
    plain, cached = _pair(8)
    for count in range(0, 8):
        for i, w in enumerate(cached.wrestlers.values()):
            _both(plain, cached, lambda g, i=i: list(g.wrestlers.values())[i].__setattr__(
                "eliminated_at", 0.5 if i < count else None))
        for e in (0.0, 0.4, 1.0, 14.5, 28.9, 29.0, 29.01, 29.99, 30.0, 30.01, 45.0):
            _both(plain, cached, lambda g, e=e: setattr(g, "elapsed", e))
            _same(plain, cached, (1280, 720), f"{count} fuera, t={e}")


def test_card_width_and_scale_change_independently():
    plain, cached = _pair(8)
    for size in [(1280, 720), (1600, 720), (1300, 720), (1300, 730), (1300, 760), (1300, 800), (1280, 720)]:
        _same(plain, cached, size)


def test_scale_alone_changes_the_hud():
    plain, cached = _pair(2)
    for size in [(2000, 733), (1304, 2000), (2000, 733), (1302, 2000), (1303, 2000)]:
        _same(plain, cached, size)
    plain, cached = _pair(2)
    for h in range(300, 330):
        _same(plain, cached, (2000, h), f"h={h}")
    for w in range(1270, 1340, 3):
        _same(plain, cached, (w, 2000), f"w={w}")


def test_sizes_around_the_scale_where_sprites_start_to_be_used():
    for w in list(range(630, 700, 3)) + list(range(700, 1300, 61)):
        size = (w, int(w * 9 / 16))
        plain, cached = _pair(4)
        _same(plain, cached, size)
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("eliminated_at", 0.5))
        _same(plain, cached, size, "fuera", now=3.5)


def test_restart_with_init():
    plain, cached = _pair(4)
    _drive(plain, cached, 33.0, (1280, 720), every=7, start=0.0, step=0.1)
    for game in (plain, cached):
        game.init(_players(3), (1280, 720))
    _same(plain, cached, (1280, 720), "tras reiniciar")
    _drive(plain, cached, 6.0, (1280, 720), every=3)


def test_the_sprite_cache_is_bounded():
    cached = _game(True, 4)
    screen = pygame.display.get_surface()
    for k in range(600):
        for p in cached.players:
            p.name = f"N{k}{p.id}"
        cached.render(screen, cached.players, 0.0)
        assert len(cached._sprites) <= 200


def test_cache_off_keeps_no_surfaces():
    plain = _game(False, 4)
    _frame(plain, (1280, 720))
    assert plain._backdrop is None and plain._scene is None and not plain._sprites


def test_render_does_not_mutate_the_state():
    plain, cached = _pair(4)
    _drive(plain, cached, 3.0, (1280, 720), every=100)
    snap = lambda g: [(w.x, w.y, w.vx, w.vy, w.eliminated_at, list(w.trail)) for w in g.wrestlers.values()]
    before, elapsed = snap(cached), cached.elapsed
    for now in (0.0, 3.5, 9.0):
        _frame(cached, (1280, 720), now)
    assert before == snap(cached) and elapsed == cached.elapsed


def test_wrestlers_at_the_edge_of_the_ring_at_every_angle():
    """Abajo la placa del nombre puede salirse de la pantalla: se dibuja a mano, igual que antes."""
    import math
    plain, cached = _pair(4)
    for size in [(1280, 720), (1000, 400), (640, 360), (1920, 1080)]:
        for deg in range(0, 360, 7):
            for game in (plain, cached):
                for k, w in enumerate(game.wrestlers.values()):
                    a = math.radians(deg + 90 * k)
                    w.x, w.y = sumo.CENTER[0] + 289.5 * math.cos(a), sumo.CENTER[1] + 289.5 * math.sin(a)
                    w.plant_until = 99.0 if k % 2 else 0.0
            _same(plain, cached, size, f"{deg} grados")


def test_tiny_screens_are_drawn_by_hand():
    """Con escalas diminutas el texto (de tamaño mínimo) se sale de las cajas: no se usan sprites."""
    plain, cached = _pair(8)
    for size in [(100, 60), (200, 120), (320, 180), (50, 30), (400, 225), (500, 281), (639, 359)]:
        _same(plain, cached, size)
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("eliminated_at", 0.5))
        _same(plain, cached, size, "fuera", now=3.5)
        _both(plain, cached, lambda g: g.wrestlers["p2"].__setattr__("eliminated_at", None))
        _both(plain, cached, lambda g: setattr(g, "elapsed", 31.0))
        _same(plain, cached, size, "ring encogiendo")
        _both(plain, cached, lambda g: setattr(g, "elapsed", 0.0))
