"""Las capas y sprites en caché de Esquiva la Bomba no cambian ni un píxel respecto a dibujarlo todo."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import bomb_dodge as bd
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


def _game(cache: bool, n: int = 4, size=(1280, 720)) -> bd.BombDodgeMinigame:
    game = bd.BombDodgeMinigame(
        players=_players(n), screen_size=size, sound_engine=SoundEngine(auto_init=False)
    )
    game.scene_cache_enabled = cache
    return game


def _pair(n: int = 4, size=(1280, 720)):
    return _game(False, n, size), _game(True, n, size)


def _eliminate_one_and_make_another_invulnerable(game) -> None:
    """Un jugador eliminado y otro en la fase apagada del parpadeo (con now=1.15)."""
    game.players_state["p2"].lives = 0
    game.players_state["p1"].invulnerable_until = 99.0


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


def _drive(plain, cached, seconds, size, every=3, step=0.05):
    """
    Juega lo mismo en las dos partidas (las bombas aparecen con la misma semilla) y compara el
    dibujo cada `every` fotogramas. De vez en cuando cae una bomba justo encima de un jugador.
    """
    dirs = ["up", "right", "down", "left", "up_left", "down_right", "none"]
    seen = {"bombs": 0, "blasts": 0, "shake": 0, "dead": 0}
    for frame in range(int(seconds / step)):
        for game in (plain, cached):
            random.seed(frame)
            for i, player in enumerate(game.players):
                if frame % 11 == 0:
                    game.handle_input(player, "direction", direction=dirs[(frame // 11 + i) % 7])
                if frame % 37 == i:
                    game.handle_input(player, "press", button="a")
            if frame % 19 == 4 and frame > 10:
                target = list(game.players_state.values())[(frame // 19) % len(game.players_state)]
                game.spawn_bomb(target.x, target.y, fall_duration=0.2)
            game.update(step)
        seen["bombs"] += bool([b for b in cached.bombs if not b.detonated])
        seen["blasts"] += bool([b for b in cached.bombs if b.detonated])
        seen["shake"] += cached.shake_trauma > 0
        seen["dead"] += any(s.lives <= 0 for s in cached.players_state.values())
        if frame % every == 0:
            _same(plain, cached, size, f"fotograma {frame}", now=frame * step)
    return seen


@pytest.mark.parametrize("count", [2, 4, 8])
def test_a_whole_match_at_full_size(count):
    plain, cached = _pair(count)
    seen = _drive(plain, cached, 45.0, (1280, 720), every=2)
    assert seen["bombs"] > 100 and seen["blasts"] > 50 and seen["shake"] > 100
    assert seen["dead"] > 0
    assert cached._backdrop is not None and cached._hud_sprites


@pytest.mark.parametrize("size", SIZES[1:])
def test_a_match_at_other_sizes(size):
    plain, cached = _pair(4, size)
    _drive(plain, cached, 14.0, size, every=3)


def test_the_screen_shake_at_every_offset():
    """Todos los desplazamientos de la arena (incluidos los que la sacan de la pantalla)."""
    plain, cached = _pair(4)
    for size in [(1280, 720), (640, 360), (1000, 400)]:
        for trauma in (1.0, 0.8, 0.5, 0.3, 0.1, 0.0):
            for k in range(60):
                _both(plain, cached, lambda g, t=trauma, k=k: (
                    setattr(g, "shake_trauma", t), setattr(g, "_shake_t", k * 0.37)))
                _same(plain, cached, size, f"trauma {trauma} t {k}")


def test_sizes_around_the_scale_where_sprites_start_to_be_used():
    for w in list(range(630, 700, 3)) + list(range(700, 1300, 61)):
        size = (w, int(w * 9 / 16))
        plain, cached = _pair(4, size)
        _same(plain, cached, size)
        _both(plain, cached, lambda g: g.players_state["p2"].__setattr__("lives", 0))
        _same(plain, cached, size, "eliminado", now=3.5)


def test_the_arena_partly_outside_the_screen():
    plain, cached = _pair(2)
    for rect in [(-40, -30, 880, 520), (500, 400, 880, 520), (-900, 10, 880, 520), (10, 800, 880, 520)]:
        for game in (plain, cached):
            game.arena_rect = pygame.Rect(rect)
            game.shake_trauma, game._shake_t = 1.0, 1.0
        _same(plain, cached, (1280, 720), f"arena {rect}")
        for game in (plain, cached):
            game.shake_trauma = 0.0
        _same(plain, cached, (1280, 720), f"arena {rect} sin shake")


def test_a_tiny_arena_falls_back_to_the_whole_sprite():
    plain, cached = _pair(2)
    for size in [(100, 60), (200, 120), (320, 180), (50, 30), (400, 225), (500, 281), (639, 359)]:
        _both(plain, cached, lambda g, s=size: g.init(g.players, s))
        for k in range(8):
            _both(plain, cached, lambda g, k=k: (
                setattr(g, "shake_trauma", 1.0), setattr(g, "_shake_t", k * 0.9)))
            _same(plain, cached, size, f"{size} {k}")


def test_the_avatars_blink_at_the_same_moments():
    plain, cached = _pair(4)
    for now in (0.0, 3.4, 3.44, 3.451, 3.5, 3.59, 3.61, 7.0, 7.05, 7.2, 7.25, 7.3, 10.8, 10.9, 100.37):
        _same(plain, cached, (1280, 720), now=now)
        for game in (plain, cached):
            game.players_state["p2"].lives = 0
        _same(plain, cached, (1280, 720), "eliminado", now=now)
        for game in (plain, cached):
            game.players_state["p2"].lives = 3


def test_each_life_count_dash_state_and_timer_value():
    plain, cached = _pair(4)
    for lives in (3, 2, 1, 0):
        for cooldown in (0.0, 1.5, 1.4, 1.0, 0.75, 0.3, 0.05, 0.01):
            for game in (plain, cached):
                for i, st in enumerate(game.players_state.values()):
                    st.lives = max(0, lives - (i % 2))
                    st.dash_cooldown_remaining = cooldown * (i + 1) / 4
            _same(plain, cached, (1280, 720), f"vidas {lives} dash {cooldown}")
    for elapsed in (0.0, 0.01, 0.99, 1.0, 1.01, 34.9, 35.0, 35.01, 35.5, 40.0, 44.5, 44.99, 45.0, 60.0):
        _both(plain, cached, lambda g, e=elapsed: setattr(g, "elapsed", e))
        _same(plain, cached, (1280, 720), f"tiempo {elapsed}")


def test_the_player_cards_change_one_field_at_a_time():
    plain, cached = _pair(4)
    size = (1280, 720)
    _same(plain, cached, size, "inicio")
    for field, value in [("lives", 2), ("lives", 1), ("dash_cooldown_remaining", 0.6),
                         ("dash_cooldown_remaining", 0.0), ("lives", 0), ("lives", 3)]:
        for game in (plain, cached):
            setattr(game.players_state["p3"], field, value)
        _same(plain, cached, size, f"{field}={value}")
        _same(plain, cached, size, f"{field}={value}", now=3.5)


def test_player_appearance_changes_one_field_at_a_time():
    plain, cached = _pair(4)
    size = (1280, 720)
    _same(plain, cached, size, "inicio")
    changes = [("name", "Otro nombre largo"), ("name", "Ana"), ("name", ""), ("name", "123456789"),
               ("name", "1234567890"), ("color", "#06D6A0"), ("color", "#118AB0"),
               ("shape", "square"), ("shape", "triangle"), ("shape", "star"), ("shape", "diamond"),
               ("shape", "drop"), ("shape", "circle")]
    for field, value in changes:
        for game in (plain, cached):
            setattr(game.players[1], field, value)
        _same(plain, cached, size, f"{field}={value}")
        _same(plain, cached, size, f"{field}={value}", now=3.5)
        for game in (plain, cached):
            game.players_state["p2"].lives = 0
        _same(plain, cached, size, f"{field}={value} eliminado")
        for game in (plain, cached):
            game.players_state["p2"].lives = 3
            game.players_state["p2"].invulnerable_until = 99.0
        _same(plain, cached, size, f"{field}={value} invulnerable", now=1.05)
        for game in (plain, cached):
            game.players_state["p2"].invulnerable_until = 0.0


def test_every_shape_and_color_at_many_positions():
    plain, cached = _pair(4)
    rng = random.Random(7)
    for shape in PLAYER_SHAPES:
        for color in PLAYER_COLORS:
            for game in (plain, cached):
                for p in game.players:
                    p.shape, p.color = shape, color
            for _ in range(6):
                x, y = rng.uniform(300, 900), rng.uniform(200, 600)
                for game in (plain, cached):
                    for k, st in enumerate(game.players_state.values()):
                        st.x, st.y = x + 61.37 * k, y + 0.5 * k
                        st.input_direction = "up" if k % 2 else "none"
                _same(plain, cached, (1280, 720), f"{shape} {color}", now=rng.uniform(0, 20))


def test_invulnerability_blink_phases_and_walking_bob():
    plain, cached = _pair(4)
    for now in [x * 0.013 for x in range(0, 400)]:
        for game in (plain, cached):
            for k, st in enumerate(game.players_state.values()):
                st.invulnerable_until = 3.0 if k < 2 else 0.0
                st.input_direction = "left" if k % 2 == 0 else "none"
        _same(plain, cached, (1280, 720), now=now)


def test_bombs_at_every_stage():
    plain, cached = _pair(4)
    for game in (plain, cached):
        for k in range(6):
            bomb = game.spawn_bomb(300 + 120 * k, 250 + 40 * (k % 3), fall_duration=1.4)
            bomb.elapsed = 0.25 * k
    for step in range(40):
        for game in (plain, cached):
            random.seed(step)  # las bombas que salen solas, las mismas en las dos partidas
            game.update(0.04)
        _same(plain, cached, (1280, 720), f"paso {step}", now=step * 0.04)


@pytest.mark.parametrize("count", [2, 4, 8])
def test_resolution_changes_on_the_same_game(count):
    plain, cached = _pair(count)
    _both(plain, cached, _eliminate_one_and_make_another_invulnerable)
    for size in SIZES + SIZES[::-1] + [(1280, 720)]:
        _same(plain, cached, size)
        _same(plain, cached, size, "parpadeo apagado", now=1.15)
        _both(plain, cached, lambda g: g.update(0.1))
        _same(plain, cached, size, "después de jugar")
        _both(plain, cached, lambda g: (setattr(g, "shake_trauma", 1.0), setattr(g, "_shake_t", 0.7)))
        _same(plain, cached, size, "con shake")


def test_card_width_and_scale_change_independently():
    plain, cached = _pair(8)
    for size in [(1280, 720), (1600, 720), (1300, 720), (1300, 730), (1300, 760), (1300, 800), (1280, 720)]:
        _same(plain, cached, size)


def test_scale_alone_changes_the_hud():
    plain, cached = _pair(2)
    for size in [(2000, 733), (1304, 2000), (2000, 733), (1302, 2000), (1303, 2000)]:
        _same(plain, cached, size)
    plain, cached = _pair(2)
    for h in range(700, 760):
        _same(plain, cached, (2000, h), f"h={h}")
    for w in range(1270, 1340):
        _same(plain, cached, (w, 2000), f"w={w}")


def test_the_arena_changes_with_the_game_init_size_alone():
    """La arena sale de screen_size en init(): con la misma pantalla, otro init da otra arena."""
    plain, cached = _pair(4)
    _same(plain, cached, (1280, 720))
    for size in [(1000, 700), (1280, 720), (1280, 700), (1100, 720)]:
        _both(plain, cached, lambda g, s=size: g.init(g.players, s))
        _both(plain, cached, _eliminate_one_and_make_another_invulnerable)
        _same(plain, cached, (1280, 720), f"init {size}")
        _same(plain, cached, (1280, 720), f"init {size} parpadeo apagado", now=1.15)


def test_restart_with_init():
    plain, cached = _pair(4)
    _drive(plain, cached, 6.0, (1280, 720), every=5)
    for game in (plain, cached):
        game.init(_players(3), (1280, 720))
    _same(plain, cached, (1280, 720), "tras reiniciar")


def test_the_sprite_cache_is_bounded():
    cached = _game(True, 4)
    screen = pygame.display.get_surface()
    for k in range(600):
        for p in cached.players:
            p.name = f"N{k}{p.id}"
        cached.render(screen, cached.players, 0.0)
        assert len(cached._hud_sprites) <= 200


def test_cache_off_keeps_no_surfaces():
    plain = _game(False, 4)
    plain.shake_trauma = 1.0
    _frame(plain, (1280, 720))
    assert plain._backdrop is None and plain._scene_layer is None and not plain._hud_sprites


def test_render_does_not_mutate_the_state():
    plain, cached = _pair(4)
    _drive(plain, cached, 3.0, (1280, 720), every=100)
    before = [(s.x, s.y, s.lives, s.dash_cooldown_remaining) for s in cached.players_state.values()]
    bombs = [(b.elapsed, b.detonated) for b in cached.bombs]
    for now in (0.0, 3.5, 9.0):
        _frame(cached, (1280, 720), now)
    assert before == [(s.x, s.y, s.lives, s.dash_cooldown_remaining) for s in cached.players_state.values()]
    assert bombs == [(b.elapsed, b.detonated) for b in cached.bombs]
