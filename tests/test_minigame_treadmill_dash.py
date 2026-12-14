from __future__ import annotations

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import treadmill_dash as td
from src.state import Player


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"J{n}", color="#FF5964", shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


@pytest.fixture
def game() -> td.TreadmillDashMinigame:
    g = td.TreadmillDashMinigame(
        players=[_player(1), _player(2)], sound_engine=SoundEngine(auto_init=False)
    )
    _clear(g)
    return g


def _clear(game) -> None:
    game.obstacles = []
    game.spawn_timer = -1000.0


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.02))):
        game.update(0.02)


def _press(game, n: int, button: str) -> bool:
    return game.handle_input(_player(n), "press", button=button)


def test_runner_gains_on_the_belt(game):
    _run(game, 1.0)
    assert game.runners["p1"].x == pytest.approx(td.START_X + td.RUN_SPEED - td.BELT_SPEED)


@pytest.mark.parametrize("kind,dodge", [(td.LOW, "a"), (td.HIGH, "b")])
def test_right_move_dodges_and_wrong_move_trips(game, kind, dodge):
    wrong = "b" if dodge == "a" else "a"
    game.spawn_obstacle(kind, x=td.START_X + 75)
    _run(game, 0.1)
    _press(game, 1, dodge)
    _press(game, 2, wrong)
    _run(game, 0.6)
    assert game.runners["p1"].trips == 0
    assert game.runners["p2"].trips == 1
    assert game.drain_haptics() == [("p2", td.TRIP_HAPTIC_PATTERN)]
    assert game.drain_sounds() == [("p2", "hit")]


def test_dpad_up_and_down_also_work(game):
    assert game.handle_input(_player(1), "direction_change", direction="up")
    assert game.handle_input(_player(2), "direction_change", direction="down")
    assert game.runners["p1"].jump_time > 0
    assert game.runners["p2"].duck_time > 0


def test_cannot_chain_moves_until_landing(game):
    assert _press(game, 1, "a")
    assert not _press(game, 1, "a")
    assert not _press(game, 1, "b")
    _run(game, td.JUMP_DURATION + 0.05)
    assert _press(game, 1, "b")


def test_stunned_runner_is_dragged_back_to_the_wall_at_most(game):
    runner = game.runners["p1"]
    runner.x = td.START_X + 50
    runner.stun_time = td.STUN_DURATION
    assert not _press(game, 1, "a")
    _run(game, td.STUN_DURATION)
    assert runner.x == td.START_X


def test_first_to_the_finish_wins(game):
    game.runners["p2"].x = td.FINISH_X - 0.5
    game.runners["p1"].x = 700.0
    _run(game, 0.04)
    assert game.is_finished()
    assert [(s.player.id, s.round_score, s.rank) for s in game.get_scores()] == [
        ("p2", 100, 1),
        ("p1", 60, 2),
    ]


def test_time_limit_ranks_by_distance_with_ties(game):
    game.elapsed = td.MATCH_DURATION
    assert game.is_finished()
    assert [s.rank for s in game.get_scores()] == [1, 1]
    game.runners["p2"].x = 500.0
    assert game.get_scores()[0].player.id == "p2"


def test_disconnect_goes_last_without_points(game):
    game.runners["p1"].x = 900.0
    game.disconnect_player("p1")
    assert not game.is_finished()
    assert [(s.player.id, s.round_score) for s in game.get_scores()] == [("p2", 100), ("p1", 0)]
    game.disconnect_player("p2")
    assert game.is_finished()


def test_clean_race_fits_in_the_time_limit(game):
    while not game.is_finished():
        game.update(0.05)
    assert game.runners["p1"].finished
    assert game.elapsed < td.MATCH_DURATION


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    pygame.init()
    players = [_player(n) for n in range(1, 9)]
    game = td.TreadmillDashMinigame(
        players=players, screen_size=size, sound_engine=SoundEngine(auto_init=False)
    )
    game.spawn_obstacle(td.HIGH, x=300.0)
    _press(game, 1, "a")
    _press(game, 2, "b")
    game.runners["p3"].stun_time = 0.5
    game.disconnect_player("p8")
    game.update(0.05)
    game.render(pygame.Surface(size), players, 1.0)
