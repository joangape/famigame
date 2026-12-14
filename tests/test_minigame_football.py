from __future__ import annotations

import math

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import football as fb
from src.state import Player


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"J{n}", color="#FF5964", shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4) -> fb.FootballMinigame:
    return fb.FootballMinigame(
        players=[_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False)
    )


@pytest.fixture
def game() -> fb.FootballMinigame:
    g = _game(4)
    g.set_teams(["p1", "p2"], ["p3", "p4"])
    return g


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.02))):
        game.update(0.02)


def _park_others(game, *keep: str) -> None:
    """Aparta del juego a los que no intervienen en la prueba."""
    for i, f in enumerate(game.footballers.values()):
        if f.player.id not in keep:
            f.x, f.y = fb.FIELD.centerx - 90 + 60 * i, fb.FIELD.bottom - 30


def _speed(obj) -> float:
    return math.hypot(obj.vx, obj.vy)


@pytest.mark.parametrize("n", [2, 3, 5, 8])
def test_random_teams_differ_by_at_most_one(n):
    g = _game(n)
    sizes = sorted(
        sum(1 for f in g.footballers.values() if f.team == t) for t in (fb.LEFT, fb.RIGHT)
    )
    assert sizes == [n // 2, n - n // 2]
    assert set(g.footballers) == {f"p{i}" for i in range(1, n + 1)}


def test_teams_change_between_matches():
    seen = set()
    for _ in range(30):
        g = _game(4)
        seen.add(frozenset(pid for pid, f in g.footballers.items() if f.team == fb.LEFT))
    assert len(seen) > 1


def test_kickoff_puts_each_team_on_its_half(game):
    for f in game.footballers.values():
        assert (f.x < fb.FIELD.centerx) == (f.team == fb.LEFT)
    assert (game.ball.x, game.ball.y) == fb.FIELD.center


def test_player_accelerates_to_max_speed_and_brakes(game):
    _park_others(game, "p1")
    f = game.footballers["p1"]
    f.x, f.y = 300.0, 250.0
    game.handle_input(_player(1), "direction_change", direction="right")
    game.update(0.05)
    assert 0 < f.vx < fb.PLAYER_MAX_SPEED
    _run(game, 1.0)
    assert _speed(f) == pytest.approx(fb.PLAYER_MAX_SPEED)
    game.handle_input(_player(1), "direction_change", direction="none")
    _run(game, 1.0)
    assert _speed(f) < 1.0


def test_players_never_overlap(game):
    a, b = game.footballers["p1"], game.footballers["p3"]
    a.x, a.y = 400.0, 400.0
    b.x, b.y = 470.0, 400.0
    game.handle_input(_player(1), "direction_change", direction="right")
    game.handle_input(_player(3), "direction_change", direction="left")
    for _ in range(100):
        game.update(0.02)
        assert math.hypot(a.x - b.x, a.y - b.y) >= 2 * fb.PLAYER_RADIUS - 0.01


def test_players_stay_on_the_field(game):
    f = game.footballers["p1"]
    game.handle_input(_player(1), "direction_change", direction="left")
    _run(game, 4.0)
    assert f.x == fb.FIELD.left + fb.PLAYER_RADIUS


def test_ball_bounces_off_side_wall_and_loses_some_speed(game):
    _park_others(game)
    game.ball.x, game.ball.y, game.ball.vx, game.ball.vy = 500.0, fb.FIELD.top + 40, 0.0, -600.0
    _run(game, 0.2)
    assert game.ball.vy > 0
    assert game.ball.y >= fb.FIELD.top + fb.BALL_RADIUS
    assert _speed(game.ball) < 600.0


def test_ball_rolls_to_a_stop(game):
    _park_others(game)
    game.ball.vx = 300.0
    _run(game, 4.0)
    assert _speed(game.ball) == 0.0


def test_fast_ball_does_not_tunnel_through_walls(game):
    _park_others(game)
    game.ball.x, game.ball.y = 600.0, fb.FIELD.bottom - 20
    game.ball.vy = fb.BALL_MAX_SPEED
    game.update(0.05)
    assert game.ball.y <= fb.FIELD.bottom - fb.BALL_RADIUS


def test_running_into_the_ball_pushes_it(game):
    _park_others(game, "p1")
    f = game.footballers["p1"]
    f.x, f.y = game.ball.x - 60, game.ball.y
    game.handle_input(_player(1), "direction_change", direction="right")
    _run(game, 0.5)
    assert game.ball.vx > 0
    assert game.ball.x - f.x >= fb.PLAYER_RADIUS + fb.BALL_RADIUS - 0.01


def test_kick_only_inside_the_impact_zone_and_same_for_everyone(game):
    _park_others(game, "p1", "p3")
    kicker, other = game.footballers["p1"], game.footballers["p3"]

    kicker.x, kicker.y = game.ball.x - (fb.KICK_RADIUS + 5), game.ball.y
    assert game.handle_input(_player(1), "press", button="a")
    assert _speed(game.ball) == 0.0  # fuera de la zona: chut al aire

    _run(game, fb.KICK_COOLDOWN + 0.05)
    kicker.x = game.ball.x - (fb.KICK_RADIUS - 1)
    game.handle_input(_player(1), "press", button="a")
    assert game.ball.vx == pytest.approx(fb.KICK_SPEED)
    assert game.drain_haptics() == [("p1", fb.KICK_HAPTIC)]
    assert not game.handle_input(_player(1), "press", button="a")  # recarga

    game.ball.x, game.ball.y, game.ball.vx = 600.0, 400.0, 0.0
    other.x, other.y = 600.0, 400.0 - (fb.KICK_RADIUS - 1)
    game.handle_input(_player(3), "press", button="a")
    assert game.ball.vy == pytest.approx(fb.KICK_SPEED)


def _shoot_into(game, side: str) -> None:
    _park_others(game)
    line = fb.FIELD.left if side == fb.LEFT else fb.FIELD.right
    direction = -1 if side == fb.LEFT else 1
    game.ball.x, game.ball.y = line - direction * 80, fb.FIELD.centery
    game.ball.vx, game.ball.vy = direction * 700.0, 0.0
    _run(game, 0.4)


def test_goal_counts_for_the_attacking_team(game):
    _shoot_into(game, fb.LEFT)
    assert game.goals == {fb.LEFT: 0, fb.RIGHT: 1}
    assert game.celebration > 0
    assert {pid for pid, _ in game.drain_haptics()} == {"p3", "p4"}


def test_ball_outside_the_mouth_bounces_without_goal(game):
    _park_others(game)
    game.ball.x, game.ball.y = fb.FIELD.left + 80, fb.FIELD.top + 40
    game.ball.vx = -700.0
    _run(game, 0.4)
    assert game.goals == {fb.LEFT: 0, fb.RIGHT: 0}
    assert game.ball.vx > 0


def test_kickoff_after_celebration(game):
    _shoot_into(game, fb.RIGHT)
    _run(game, fb.CELEBRATION_TIME + 0.1)
    assert game.celebration == 0.0
    assert (game.ball.x, game.ball.y) == fb.FIELD.center
    assert not game.is_finished()


def test_first_to_three_wins(game):
    for _ in range(fb.GOALS_TO_WIN):
        _shoot_into(game, fb.RIGHT)
        assert game.celebration > 0
        _run(game, fb.CELEBRATION_TIME + 0.1)
    assert game.is_finished()
    assert game.winner() == fb.LEFT
    assert [(s.player.id, s.round_score, s.rank) for s in game.get_scores()] == [
        ("p1", fb.WIN_POINTS, 1), ("p2", fb.WIN_POINTS, 1),
        ("p3", fb.LOSE_POINTS, 3), ("p4", fb.LOSE_POINTS, 3),
    ]


def test_team_without_players_loses(game):
    game.disconnect_player("p3")
    assert not game.is_finished()
    game.disconnect_player("p4")
    assert game.is_finished()
    assert game.winner() == fb.LEFT
    scores = {s.player.id: s.round_score for s in game.get_scores()}
    assert scores == {"p1": fb.WIN_POINTS, "p2": fb.WIN_POINTS, "p3": 0, "p4": 0}


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players_and_goal_banner(size):
    pygame.init()
    players = [_player(n) for n in range(1, 9)]
    g = fb.FootballMinigame(players=players, screen_size=size, sound_engine=SoundEngine(auto_init=False))
    g.disconnect_player("p8")
    g.update(0.05)
    g.render(pygame.Surface(size), players, 1.0)
    g._score(fb.LEFT)
    g.render(pygame.Surface(size), players, 1.0)
