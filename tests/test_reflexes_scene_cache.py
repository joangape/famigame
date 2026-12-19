"""
Reflejos dibuja con una capa (fondo, tarjetas y cartel de la ronda) y con el fotograma entero en caché.
Todo debe verse igual al píxel que dibujarlo a mano en cada fotograma (`scene_cache_enabled = False`),
también cuando cambia un solo campo de cada clave.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import reflexes as rx
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, size=(1280, 720), seed: int = 1):
    pygame.init()
    return rx.ReflexesMinigame(
        players=players or [_player(i) for i in range(1, n + 1)], screen_size=size,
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
    """Dibuja con las cachés (la partida las conserva de la llamada anterior) y a mano, y compara."""
    assert _shot(game, size, now, True) == _shot(game, size, now, False)


def _until(game, phase: str) -> None:
    for _ in range(3000):
        if game.phase == phase:
            return
        game.update(0.01)
    raise AssertionError(phase)


def _press(game, n: int, entry: str | None = None) -> None:
    player = game.reactors[f"p{n}"].player
    entry = entry or game.signal
    if entry in rx.BUTTON_SIGNALS:
        game.handle_input(player, "press", button=entry)
    else:
        game.handle_input(player, "direction_change", direction=entry)


@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n, seed=n)
    rng = random.Random(7)
    phases = set()
    for frame in range(4000):
        for i in range(1, n + 1):
            if rng.random() < 0.01:
                _press(game, i, rng.choice(rx.SIGNALS + ("a",)) if rng.random() < 0.4 else None)
        if frame == 900 and n > 2:
            game.disconnect_player("p2")
        if frame == 1500 and n > 1:
            game.on_pause()
            game.on_resume()
        game.update(1 / 30)
        phases.add((game.phase, game.signal == rx.TRAP))
        if frame % 2 == 0 or frame < 40:
            assert_same(game, now=frame / 30 + 0.02)
        if game.is_finished():
            break
    assert {p for p, _ in phases} == {"WAITING", "SIGNAL", "RESULT"}
    assert ("RESULT", True) in phases


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (800, 800), (1000, 500),
                                  (400, 300), (240, 135), (1281, 721), (100, 60)])
def test_sizes_are_identical(size):
    game = _game(5)
    for phase in ("WAITING", "SIGNAL", "RESULT"):
        _until(game, phase)
        assert_same(game, size)
        for i in (1, 3):
            if phase == "SIGNAL":
                _press(game, i)
                assert_same(game, size)
    game = _game(8)
    _until(game, "SIGNAL")
    for i in range(1, 9):
        _press(game, i, "up" if i % 3 == 0 else None)
        assert_same(game, size)


def test_resolution_change_rebuilds():
    game = _game(4)
    _until(game, "RESULT")
    for size in [(1280, 720), (640, 360), (1280, 720), (1000, 700), (640, 360)]:
        assert_same(game, size)


def test_every_signal_and_lit_dot():
    game = _game(3)
    for signal in rx.SIGNALS + (rx.TRAP,):
        game.signal = signal
        game.phase = "SIGNAL"
        assert_same(game)
        game.phase = "RESULT"
        assert_same(game)
    game.phase = "WAITING"
    for k in range(12):
        game.elapsed = k * 0.2
        assert_same(game)


def test_blink_window():
    game = _game(3)
    for phase in ("WAITING", "SIGNAL", "RESULT"):
        game.phase = phase
        for now in (0.0, 3.4, 3.5, 3.59, 3.61, 7.0, 7.2, 3.5):
            assert_same(game, now=now)


# --- cada campo de las claves, por separado -------------------------------------------------------

def _change_each(mutate, phase: str = "SIGNAL", n: int = 3) -> None:
    game = _game(n)
    _until(game, phase)
    if phase == "RESULT":
        game.signal = "a"
    assert_same(game)
    mutate(game)
    assert_same(game)
    assert_same(game)


def test_round_changes():
    def mutate(game):
        game.round += 1
    _change_each(mutate, "WAITING")


def test_player_fields_change():
    for phase in ("WAITING", "SIGNAL", "RESULT"):
        _change_each(lambda g: setattr(g.reactors["p2"].player, "name", "Otro nombre largo"), phase)
        _change_each(lambda g: setattr(g.reactors["p2"].player, "name", "Ana1234567890"), phase)
        _change_each(lambda g: setattr(g.reactors["p2"].player, "color", "#112233"), phase)
        for shape in PLAYER_SHAPES:
            _change_each(lambda g, shape=shape: setattr(g.reactors["p2"].player, "shape", shape), phase)
        _change_each(lambda g: setattr(g.reactors["p2"], "connected", False), phase)
        _change_each(lambda g: setattr(g.reactors["p2"], "wins", 5), phase)


def test_answers_change():
    def right(g):
        g.answers["p2"] = rx.Answer(g.signal, 0.3)

    def wrong(g):
        g.answers["p2"] = rx.Answer("zzz", 0.3)

    def early(g):
        g.answers["p2"] = rx.Answer("a", None)

    for phase in ("SIGNAL", "RESULT", "WAITING"):
        for mutate in (right, wrong, early):
            _change_each(mutate, phase)


def test_result_table_fields_change():
    def winner(g):
        g.answers["p1"] = rx.Answer(g.signal, 0.25)
        g.answers["p2"] = rx.Answer(g.signal, 0.2)
        g.winner_id = "p2"

    def other_winner(g):
        winner(g)
        g.winner_id = "p1"

    def slower(g):
        winner(g)
        g.answers["p2"] = rx.Answer(g.signal, 0.31)

    def time_text(g):
        winner(g)
        g.answers["p2"] = rx.Answer(g.signal, 0.2004)

    def winner_name(g):
        winner(g)
        g.reactors["p2"].player.name = "Zacarías el Grande"

    def trap(g):
        winner(g)
        g.signal = rx.TRAP
        g.winner_id = None

    def nobody(g):
        winner(g)
        g.winner_id = None

    def disconnected(g):
        winner(g)
        g.reactors["p3"].connected = False

    def signal(g):
        winner(g)
        g.signal = "up"

    def order(g):
        winner(g)
        g.answers["p1"] = rx.Answer(g.signal, 0.19)

    for mutate in (winner, other_winner, slower, time_text, winner_name, trap, nobody, disconnected, signal,
                   order):
        _change_each(mutate, "RESULT", 3)
        _change_each(mutate, "RESULT", 6)


def test_result_row_fields_in_isolation():
    """Cada campo de una fila por separado, con los demás iguales."""
    game = _game(3)
    _until(game, "RESULT")
    game.signal = "a"
    game.winner_id = None
    game.answers = {}
    assert_same(game)
    game.reactors["p1"].player.color = "#010203"
    assert_same(game)
    game.reactors["p1"].player.shape = "star"
    assert_same(game)
    game.reactors["p1"].player.name = "Nuevo"
    assert_same(game)
    game.reactors["p1"].connected = False
    assert_same(game)
    game.reactors["p1"].connected = True
    game.winner_id = "p1"
    assert_same(game)


def test_phase_changes_with_equal_content():
    game = _game(3)
    _until(game, "SIGNAL")
    assert_same(game)
    game.phase = "RESULT"
    assert_same(game)
    game.phase = "SIGNAL"
    assert_same(game)
    game.phase = "WAITING"
    assert_same(game)


def test_restart_uses_fresh_state():
    game = _game(3)
    _until(game, "RESULT")
    assert_same(game)
    game.init(game.players, (1280, 720))
    assert_same(game)
    _until(game, "RESULT")
    assert_same(game)


def test_answer_changes_only_whether_it_is_out():
    """Contestó bien, mal o se adelantó: el jugador sigue «contestado» y solo cambia el color de la tarjeta."""
    for phase in ("SIGNAL", "RESULT"):
        game = _game(3)
        _until(game, phase)
        game.signal = "a"
        game.answers["p2"] = rx.Answer("a", 0.3)
        assert_same(game)
        game.answers["p2"] = rx.Answer("b", 0.3)
        assert_same(game)
        game.answers["p2"] = rx.Answer("a", 0.3)
        assert_same(game)
        game.answers["p2"] = rx.Answer("a", None)
        assert_same(game)


@pytest.mark.parametrize("sizes", [[(1280, 720), (1000, 720), (1280, 720), (1280, 500)],
                                   [(1280, 720), (1280, 722), (1282, 722), (1282, 720)]])
def test_one_dimension_changes(sizes):
    game = _game(4)
    for phase in ("SIGNAL", "RESULT"):
        _until(game, phase)
        for size in sizes * 2:
            assert_same(game, size)


def test_signal_changes_in_the_same_phase():
    for phase in ("SIGNAL", "RESULT"):
        game = _game(3)
        _until(game, phase)
        for signal in rx.SIGNALS + (rx.TRAP, "a"):
            game.signal = signal
            assert_same(game)


def test_result_table_fields_one_at_a_time():
    """Lo que solo cambia en la tabla (no en las tarjetas de arriba): nombres largos, ganador, textos."""
    game = _game(3)
    _until(game, "RESULT")
    game.signal = "a"
    game.reactors["p1"].player.name = "Abcdefghi1"
    game.reactors["p2"].player.name = "Abcdefghi2"
    game.answers = {"p1": rx.Answer("a", 0.2), "p2": rx.Answer("a", 0.3)}
    game.winner_id = "p1"
    assert_same(game)
    game.reactors["p1"].player.name = "Abcdefghi1XY"   # solo el décimo y siguientes
    assert_same(game)
    game.reactors["p1"].player.name = "Abcdefghi1Xz"
    assert_same(game)
    game.reactors["p1"].player.name = "Abcdefghi1XzQ"
    assert_same(game)
    game.winner_id = "p2"                               # cambia solo quién gana
    assert_same(game)
    game.winner_id = None
    assert_same(game)
    game.winner_id = "p1"
    assert_same(game)
    game.answers["p1"] = rx.Answer("a", 0.2001)         # mismo orden, mismo texto
    assert_same(game)
    game.answers["p1"] = rx.Answer("a", 0.2011)         # otro texto
    assert_same(game)
    game.answers["p1"] = rx.Answer("b", 0.2011)         # mismo texto de ms? no: «Fallo»
    assert_same(game)
    game.answers["p1"] = rx.Answer("b", None)
    assert_same(game)
    game.reactors["p1"].player.name = "Ana"
    game.winner_id = "p2"
    assert_same(game)


def test_loser_long_name_and_winner_flag_alone():
    game = _game(3)
    _until(game, "RESULT")
    game.signal = "a"
    game.reactors["p1"].player.name = "Igual"
    game.reactors["p2"].player.name = "Igual"
    game.answers = {"p1": rx.Answer("a", 0.2), "p2": rx.Answer("a", 0.2)}
    game.winner_id = "p1"
    assert_same(game)
    game.winner_id = "p2"                               # mismo nombre, mismo texto: cambia el amarillo
    assert_same(game)
    game.winner_id = "p1"
    assert_same(game)
    game.reactors["p3"].player.name = "Abcdefghi1"      # un perdedor: solo cambia lo que pasa del 9.º carácter
    assert_same(game)
    game.reactors["p3"].player.name = "Abcdefghi1X"
    assert_same(game)
    game.reactors["p3"].player.name = "Abcdefghi1Xy"
    assert_same(game)
