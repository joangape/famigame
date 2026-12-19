"""
Carrera de Memoria guarda una capa (fondo, cartel de la ronda y tarjetas, que casi no cambian). Debe verse igual al píxel que
dibujarlo a mano en cada fotograma (`scene_cache_enabled = False`), también cuando cambia un solo
campo de la clave.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import memory_race as mr
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=NAMES[(n - 1) % len(NAMES)], color=COLORS[(n - 1) % len(COLORS)],
        shape=PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)], connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, seed: int = 1, size=(1280, 720)) -> mr.MemoryRaceMinigame:
    pygame.init()
    return mr.MemoryRaceMinigame(
        players=[_player(i) for i in range(1, n + 1)], screen_size=size,
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(seed),
    )


def _shot(game, size, now: float, cached: bool) -> bytes:
    surface = pygame.Surface(size)
    surface.fill((1, 2, 3))  # lo que no se dibuja se nota
    game.scene_cache_enabled = cached
    try:
        game.render(surface, game.players, now)
    finally:
        game.scene_cache_enabled = True
    return pygame.image.tostring(surface, "RGB")


def assert_same(game, size=(1280, 720), now: float = 1.0) -> None:
    assert _shot(game, size, now, True) == _shot(game, size, now, False)


def _until(game, phase: str) -> None:
    for _ in range(5000):
        if game.phase == phase:
            return
        game.update(0.01)
    raise AssertionError(phase)


def _press(game, n: int, symbol: str) -> None:
    player = game.racers[f"p{n}"].player
    if symbol in mr.BUTTON_SIGNALS:
        game.handle_input(player, "press", button=symbol)
    else:
        game.handle_input(player, "direction_change", direction=symbol)
        game.handle_input(player, "direction_change", direction="none")


@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n, seed=n)
    rng = random.Random(7 + n)
    phases = set()
    dt = 1 / 30
    for frame in range(6000):
        if game.phase == "INPUT":
            for i in range(1, n + 1):
                racer = game.racers[f"p{i}"]
                if racer.alive and not game.completed(racer) and rng.random() < 0.06:
                    ok = rng.random() < 0.97
                    symbol = game.sequence[racer.progress] if ok else rng.choice(mr.SYMBOLS)
                    _press(game, i, symbol)
        if frame == 700 and n > 2:
            game.disconnect_player("p2")
        if frame == 1500 and n > 1:
            game.on_pause()
            assert_same(game, now=frame * dt)
            game.on_resume()
        game.update(dt)
        phases.add(game.phase)
        if frame % 2 == 0 or frame < 60:
            assert_same(game, now=frame * dt + 0.02)
        if game.is_finished():
            break
    assert phases == {"SHOWING", "INPUT", "RESULT"}


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (800, 800), (1000, 500),
                                  (400, 300), (240, 135), (1281, 721), (100, 60), (660, 372), (700, 500), (1100, 380)])
def test_sizes_are_identical(size):
    game = _game(5)
    for phase in ("SHOWING", "INPUT", "RESULT"):
        _until(game, phase)
        assert_same(game, size)
    game = _game(8)
    _until(game, "INPUT")
    for k in range(0, 40):
        game.update(0.1)
        assert_same(game, size)


def test_resolution_change_rebuilds():
    game = _game(4)
    _until(game, "INPUT")
    for size in [(1280, 720), (640, 360), (1280, 720), (1000, 700), (640, 360)]:
        assert_same(game, size)


def test_every_showing_step_and_gap():
    game = _game(3)
    for _ in range(6):
        game.sequence.append(game._rng.choice(mr.SYMBOLS))
    for symbol in mr.SYMBOLS:
        game.sequence[2] = symbol
        game.phase = "SHOWING"
        game._phase_start = game.elapsed - (mr.LEAD_TIME + 2 * (mr.SHOW_ON + mr.SHOW_OFF) + 0.1)
        assert_same(game)
    for k in range(0, 80):
        game._phase_start = game.elapsed - k * 0.1
        assert_same(game)


def test_input_bar_every_pixel():
    for n in (3, 8):
        game = _game(n)
        _until(game, "INPUT")
        for k in range(0, 700):
            game.update(0.005)
            assert_same(game)
            if game.phase != "INPUT":
                break


def test_blink_window():
    game = _game(3)
    for phase in ("SHOWING", "INPUT", "RESULT"):
        game.phase = phase
        for now in (0.0, 3.4, 3.5, 3.59, 3.61, 7.0, 7.2, 3.5):
            assert_same(game, now=now)


# --- cada campo de la clave, por separado ---------------------------------------------------------

def _change_each(mutate, phase: str = "INPUT", n: int = 3) -> None:
    game = _game(n)
    _until(game, phase)
    game.update(0.3)
    assert_same(game)
    mutate(game)
    assert_same(game)
    assert_same(game)


def test_round_and_sequence_change():
    def round_(g):
        g.round += 1

    def longer(g):
        g.sequence.append("up")

    def other_symbol(g):
        g.sequence[0] = "a" if g.sequence[0] != "a" else "b"

    def other_symbol_last(g):
        g.sequence[-1] = "left" if g.sequence[-1] != "left" else "right"

    for phase in ("SHOWING", "INPUT", "RESULT"):
        for mutate in (round_, longer, other_symbol, other_symbol_last):
            _change_each(mutate, phase)


def test_result_sequence_symbols_one_at_a_time():
    game = _game(3)
    for _ in range(4):
        game.sequence.append("up")
    game.phase = "RESULT"
    for i in range(len(game.sequence)):
        for symbol in mr.SYMBOLS:
            game.sequence[i] = symbol
            assert_same(game)


def test_player_fields_change():
    for phase in ("SHOWING", "INPUT", "RESULT"):
        _change_each(lambda g: setattr(g.racers["p2"].player, "name", "Otro nombre largo"), phase)
        _change_each(lambda g: setattr(g.racers["p2"].player, "name", "Ana1234567890"), phase)
        _change_each(lambda g: setattr(g.racers["p2"].player, "color", "#112233"), phase)
        for shape in PLAYER_SHAPES:
            _change_each(lambda g, shape=shape: setattr(g.racers["p2"].player, "shape", shape), phase)


def test_racer_fields_change_one_at_a_time():
    for phase in ("SHOWING", "INPUT", "RESULT"):
        for field, value in (("left", True), ("alive", False), ("cleared", 4), ("progress", 1)):
            _change_each(lambda g, f=field, v=value: setattr(g.racers["p2"], f, v), phase)
        # una tarjeta completada solo se ve fuera de SHOWING
        _change_each(lambda g: setattr(g.racers["p2"], "progress", len(g.sequence)), phase)
    game = _game(3)
    _until(game, "INPUT")
    assert_same(game)
    racer = game.racers["p2"]
    racer.alive = False
    assert_same(game)
    racer.cleared = game.round - 1       # sigue con casillas
    assert_same(game)
    racer.cleared = game.round - 3       # ya no las tiene
    assert_same(game)
    racer.progress = 1
    assert_same(game)
    racer.alive = True
    assert_same(game)
    racer.left = True
    assert_same(game)


def test_result_headline_fields():
    def nobody(g):
        for r in g.racers.values():
            r.alive = False

    def one(g):
        for r in list(g.racers.values())[1:]:
            r.alive = False

    def one_other_name(g):
        one(g)
        list(g.racers.values())[0].player.name = "Nombre larguísimo del ganador"

    def one_long_name(g):
        one(g)
        list(g.racers.values())[0].player.name = "Abcdefghijkl"

    def two_alive(g):
        list(g.racers.values())[2].alive = False

    for mutate in (nobody, one, one_other_name, one_long_name, two_alive):
        _change_each(mutate, "RESULT", 3)
        _change_each(mutate, "RESULT", 6)
    game = _game(3)
    _until(game, "RESULT")
    game.racers["p1"].player.name = "Abcdefghijk"
    for r in list(game.racers.values())[1:]:
        r.alive = False
    assert_same(game)
    game.racers["p1"].player.name = "Abcdefghijkl"
    assert_same(game)
    game.racers["p1"].player.name = "Abcdefghijklm"
    assert_same(game)
    game.racers["p1"].player.name = "Abcdefghijklm2"
    assert_same(game)


def test_single_player_result_does_not_count_as_decided():
    game = _game(1)
    _until(game, "RESULT")
    assert_same(game)
    game.racers["p1"].alive = False
    assert_same(game)


def test_phase_changes_with_equal_content():
    game = _game(3)
    _until(game, "INPUT")
    assert_same(game)
    game.phase = "RESULT"
    assert_same(game)
    game.phase = "SHOWING"
    assert_same(game)
    game.phase = "INPUT"
    assert_same(game)


def test_restart_uses_fresh_state():
    game = _game(3)
    _until(game, "RESULT")
    assert_same(game)
    game.init(game.players, (1280, 720))
    assert_same(game)
    _until(game, "RESULT")
    assert_same(game)


@pytest.mark.parametrize("sizes", [[(1280, 720), (1000, 720), (1280, 720), (1280, 500)],
                                   [(1280, 720), (1280, 722), (1282, 722), (1282, 720)]])
def test_one_dimension_changes(sizes):
    game = _game(4)
    for phase in ("SHOWING", "INPUT", "RESULT"):
        _until(game, phase)
        for size in sizes * 2:
            assert_same(game, size)


def test_cache_hit_does_not_redraw_cards():
    game = _game(3)
    _until(game, "RESULT")
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    frame = game._base
    game.render(surface, game.players, 1.0)
    assert game._base is frame
    calls = []
    original = game._render_racers
    game._render_racers = lambda *a, **k: calls.append(1) or original(*a, **k)
    game.render(surface, game.players, 1.0)
    assert not calls
    game.racers["p1"].progress = 1
    game.render(surface, game.players, 1.0)
    assert calls


def test_completed_card_depends_on_showing_phase_alone():
    """Una tarjeta completada es verde salvo mientras la tele enseña la secuencia."""
    game = _game(3)
    _until(game, "INPUT")
    game.racers["p2"].progress = len(game.sequence)
    for phase in ("INPUT", "SHOWING", "INPUT", "SHOWING", "RESULT", "SHOWING"):
        game.phase = phase
        assert_same(game)
