from __future__ import annotations

import math
import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import hot_potato as hp
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 3, seed: int = 1) -> hp.HotPotatoMinigame:
    return hp.HotPotatoMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(seed),
    )


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _place(game, n: int, x: float, y: float) -> hp.Runner:
    runner = game.runners[f"p{n}"]
    runner.x, runner.y = x, y
    return runner


def _apart(game, holder: int = 1, fuse: float = 15.0) -> None:
    """Jugadores en fila y bien separados, con la bomba en manos de `holder`."""
    for n in range(1, len(game.runners) + 1):
        _place(game, n, 200.0 + 110.0 * (n - 1), 300.0)
    game.holder_id = f"p{holder}"
    game.fuse_remaining = fuse


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


def _move(game, n: int, direction: str) -> None:
    assert game.handle_input(_player(n), "direction_change", direction=direction)


@pytest.mark.parametrize("seed", range(5))
def test_round_starts_with_one_holder_and_hidden_fuse_in_range(seed):
    game = _game(8, seed)
    assert game.holder_id in game.runners
    assert hp.FUSE_MIN <= game.fuse_remaining <= hp.FUSE_MAX
    runners = list(game.runners.values())
    for i, a in enumerate(runners):
        for b in runners[i + 1:]:
            assert math.hypot(a.x - b.x, a.y - b.y) > 4 * hp.PLAYER_RADIUS


def test_holder_runs_ten_percent_faster():
    game = _game()
    _apart(game)
    _move(game, 1, "down")
    _move(game, 2, "down")
    _run(game, 0.5)
    holder, other = game.runners["p1"], game.runners["p2"]
    assert other.y - 300 == pytest.approx(hp.MOVE_SPEED * 0.5)
    assert holder.y - 300 == pytest.approx(hp.MOVE_SPEED * 0.55)


def test_touching_passes_the_bomb_with_immunity():
    game = _game()
    _apart(game)
    _move(game, 1, "right")
    _run(game, 0.35)  # a 242 px/s alcanza a quien está a 110 px
    assert game.holder_id == "p2"
    giver = game.runners["p1"]
    assert game.immune(giver)
    assert ("p1", "bump") in game.drain_sounds()
    # Sigue empujando, pero no se la pueden devolver hasta que acabe la inmunidad.
    _move(game, 2, "left")
    _run(game, hp.IMMUNITY_TIME - 0.15)
    assert game.holder_id == "p2"
    _run(game, 0.25)
    assert game.holder_id == "p1"


def test_players_resting_against_each_other_do_not_ping_pong():
    game = _game()
    _apart(game)
    _place(game, 2, 200.0 + 2 * hp.PLAYER_RADIUS - 1, 300.0)
    _run(game, 0.02)
    assert game.holder_id == "p2"
    _run(game, 3.0)
    assert game.holder_id == "p2"


def test_contact_between_players_without_bomb_does_not_move_it():
    game = _game()
    _apart(game)
    _move(game, 3, "left")
    _run(game, 0.5)
    assert game.holder_id == "p1"
    assert game.runners["p2"].x < 310  # empujado


def test_dash_has_cooldown_and_passes_the_bomb():
    game = _game()
    _apart(game)
    _move(game, 1, "right")
    _move(game, 1, "none")  # quieto, el dash sale hacia donde miraba
    start = game.runners["p1"].x
    assert _press(game, 1)
    assert not _press(game, 1)
    _run(game, hp.DASH_TIME + 0.05)
    assert game.holder_id == "p2"
    assert game.runners["p1"].x > start + 50
    _run(game, hp.DASH_COOLDOWN)
    assert _press(game, 1)
    assert not _press(game, 1, "b")


def test_head_on_dashes_do_not_cross():
    game = _game()
    _apart(game, holder=3)
    _move(game, 1, "right")
    _move(game, 2, "left")
    _press(game, 1)
    _press(game, 2)
    for _ in range(4):
        game.update(0.05)
    assert game.runners["p1"].x < game.runners["p2"].x


def test_holder_vibrates_once_per_second():
    game = _game()
    _apart(game)
    game._pulse_at = 0.0
    _run(game, 2.5)
    assert game.drain_haptics() == [("p1", hp.PULSE_HAPTIC)] * 3
    assert game.drain_haptics() == []


def test_explosion_eliminates_holder_then_break_and_new_round():
    game = _game()
    _apart(game, holder=2, fuse=0.5)
    _run(game, 0.45)
    game.drain_haptics()
    _move(game, 1, "down")
    _run(game, 0.1)
    loser = game.runners["p2"]
    assert not loser.alive and loser.exploded and game.blasted is loser
    assert game.holder_id is None and not game.is_finished()
    assert ("p2", hp.BLAST_HAPTIC) in game.drain_haptics()
    assert ("p2", "hit") in game.drain_sounds()
    y = game.runners["p1"].y
    assert not _press(game, 1) and not _press(game, 2)
    _run(game, hp.ROUND_BREAK - 0.2)
    assert game.holder_id is None and game.runners["p1"].y == y
    _run(game, 0.3)
    assert game.holder_id in ("p1", "p3") and game.blasted is None
    assert game.fuse_remaining > hp.FUSE_MIN - 1


def test_last_alive_wins_and_scores_follow_elimination_order():
    game = _game(5)
    order = []
    while not game.is_finished():
        if game.holder_id is not None:
            order.append(game.holder_id)
            game.fuse_remaining = 0.005
        game.update(0.05)
    assert len(order) == 4
    scores = game.get_scores()
    winner = next(p for p in game.runners if p not in order)
    assert [s.player.id for s in scores] == [winner, *reversed(order)]
    assert [s.round_score for s in scores] == [100, 60, 40, 20, 0]
    assert [s.rank for s in scores] == [1, 2, 3, 4, 5]
    assert not _press(game, int(winner[1:]))


def test_holder_disconnect_passes_bomb_to_nearest_keeping_fuse():
    game = _game(4)
    _apart(game, holder=3, fuse=7.0)
    _place(game, 2, 420.0, 600.0)
    game.disconnect_player("p3")
    assert game.holder_id == "p4" and game.fuse_remaining == 7.0
    assert not game.runners["p3"].exploded
    game.disconnect_player("p3")
    game.disconnect_player("desconocido")
    assert game.holder_id == "p4"


def test_disconnect_down_to_one_player_finishes():
    game = _game(3)
    _apart(game)
    game.disconnect_player("p2")
    assert game.holder_id == "p1" and not game.is_finished()
    game.disconnect_player("p1")
    assert game.holder_id is None and game.is_finished()
    # Las dos desconexiones ocurren en el mismo instante: empatan.
    assert [(s.player.id, s.rank) for s in game.get_scores()][0] == ("p3", 1)
    assert [s.rank for s in game.get_scores()] == [1, 2, 2]
    game.update(0.05)
    game.render(pygame.Surface((1280, 720)), game.players, 0.0)
    game.disconnect_player("p3")
    assert game.is_finished()


def test_disconnect_during_break():
    game = _game(3)
    _apart(game, fuse=0.01)
    game.update(0.02)
    game.disconnect_player("p1")  # ya eliminado: no cambia nada
    game.disconnect_player("p2")
    assert not game.is_finished()
    _run(game, hp.ROUND_BREAK)
    assert game.is_finished()
    assert [s.player.id for s in game.get_scores()] == ["p3", "p2", "p1"]


def test_players_stay_inside_arena():
    game = _game()
    _apart(game)
    _move(game, 1, "left")
    _press(game, 1)
    _run(game, 1.0)
    assert game.runners["p1"].x == hp.ARENA.left + hp.PLAYER_RADIUS


def test_unknown_input_is_ignored():
    game = _game()
    assert not game.handle_input(_player(1), "direction_change", direction="diagonal")
    assert not game.handle_input(_player(9), "press", button="a")
    assert not game.handle_input(_player(1), "release", button="a")


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    pygame.init()
    game = _game(8)
    screen = pygame.Surface(size)
    _apart(game, fuse=1.0)
    _place(game, 1, hp.ARENA.left + 30, hp.ARENA.top + 30)
    _place(game, 2, 900.0, hp.ARENA.bottom - 25)
    game.disconnect_player("p3")
    _press(game, 4)
    game.render(screen, game.players, 0.0)
    _run(game, 1.4)
    game.render(screen, game.players, 1.0)
    assert game.blasted is not None
    scale = size[0] / 1280
    center = screen.get_at((int((hp.ARENA.centerx - 60) * scale), int(hp.ARENA.centery * scale)))
    assert center[:3] != hp.FLOOR_COLOR
