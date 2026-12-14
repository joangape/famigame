from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import catcher as ct
from src.state import Player

_COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 2, *drops: tuple[float, float, str]) -> ct.CatcherMinigame:
    """Partida con semilla; si se dan objetos, sustituyen a la lluvia."""
    game = ct.CatcherMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False),
        rng=random.Random(7),
    )
    if drops:
        game.rain = [ct.Drop(t, pos, kind, ct.SPEED_START) for t, pos, kind in drops]
    return game


def _wait(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _move(game, n: int, direction: str) -> bool:
    return game.handle_input(_player(n), "direction_change", direction=direction)


# Tiempo de sobra para que un objeto soltado en t=0 llegue a la cesta y al suelo.
FALL = ct._fall_time(ct.SPEED_START) + 0.05


def test_rain_is_reproducible_and_speeds_up():
    rain = ct.build_rain(random.Random(3))
    assert rain == ct.build_rain(random.Random(3))
    assert rain != ct.build_rain(random.Random(4))
    gaps = [b.time - a.time for a, b in zip(rain, rain[1:])]
    assert all(b < a for a, b in zip(gaps, gaps[1:]))
    assert all(b.speed > a.speed for a, b in zip(rain, rain[1:]))
    assert all(ct.POS_MIN <= d.pos <= ct.POS_MAX for d in rain)
    assert all(d.y(ct.DURATION) >= ct.GROUND_Y for d in rain)
    kinds = [d.kind for d in rain]
    assert kinds.count(ct.FRUIT) > kinds.count(ct.BOMB) > kinds.count(ct.GOLDEN) > 0


def test_fall_accelerates():
    drop = ct.Drop(1.0, 0.5, ct.FRUIT, 100.0)
    steps = [drop.y(t + 0.5) - drop.y(t) for t in (1.0, 1.5, 2.0)]
    assert steps[0] < steps[1] < steps[2]


def test_basket_moves_left_and_right_inside_its_lane():
    game = _game(2, (100.0, 0.5, ct.FRUIT))
    basket = game.baskets["p1"]
    assert basket.x == 0.5
    _move(game, 1, "left")
    _wait(game, 0.1)
    assert basket.x == pytest.approx(0.5 - 0.1 * ct.BASKET_SPEED)
    _wait(game, 2.0)
    assert basket.x == pytest.approx(ct.BASKET_REL / 2)
    _move(game, 1, "right")
    _wait(game, 2.0)
    assert basket.x == pytest.approx(1 - ct.BASKET_REL / 2)
    assert game.baskets["p2"].x == 0.5


@pytest.mark.parametrize("release", ["none", "up", "down"])
def test_releasing_the_dpad_stops_the_basket(release):
    game = _game(2, (100.0, 0.5, ct.FRUIT))
    _move(game, 1, "left")
    _wait(game, 0.1)
    assert _move(game, 1, release)
    x = game.baskets["p1"].x
    _wait(game, 0.5)
    assert game.baskets["p1"].x == x
    assert not game.handle_input(_player(1), "press", button="a")


@pytest.mark.parametrize("kind,points", [(ct.FRUIT, 1), (ct.GOLDEN, 3), (ct.BOMB, -2)])
def test_every_lane_gets_the_same_item_and_it_counts_once(kind, points):
    game = _game(8, (0.0, 0.5, kind))
    _wait(game, FALL)
    assert [b.points for b in game.baskets.values()] == [points] * 8
    assert all(caught == {0} for caught in game.caught.values())


def test_missed_item_does_not_count():
    game = _game(2, (0.0, ct.POS_MAX, ct.FRUIT))
    _move(game, 1, "left")
    _move(game, 2, "right")
    _wait(game, FALL)
    assert game.baskets["p1"].points == 0
    assert game.baskets["p2"].points == 1
    assert game.live_drops() == []


@pytest.mark.parametrize("dt", [0.001, 0.016, 0.05, 1.0])
def test_fast_items_are_not_skipped(dt):
    game = _game(2)
    game.rain = [ct.Drop(0.0, 0.5, ct.FRUIT, 1500.0)]
    for _ in range(int(1.0 / min(dt, 0.05))):
        game.update(dt)
    assert game.baskets["p1"].points == 1


def test_phone_feedback():
    game = _game(2, (0.0, 0.5, ct.FRUIT))
    _wait(game, FALL)
    assert game.drain_haptics() == [] and game.drain_sounds() == []

    game = _game(2, (0.0, 0.5, ct.GOLDEN))
    _wait(game, FALL)
    assert game.drain_haptics() == [("p1", ct.GOLDEN_HAPTIC), ("p2", ct.GOLDEN_HAPTIC)]
    assert game.drain_haptics() == [] and game.drain_sounds() == []

    game = _game(2, (0.0, 0.5, ct.BOMB))
    _wait(game, FALL)
    assert game.drain_sounds() == [("p1", "hit"), ("p2", "hit")]
    assert game.drain_sounds() == [] and game.drain_haptics() == []


def test_bomb_stuns_for_one_second():
    game = _game(2, (0.0, 0.5, ct.BOMB), (0.3, 0.5, ct.FRUIT))
    basket = game.baskets["p1"]
    while basket.points == 0:
        game.update(0.01)
    hit_at = game.elapsed
    assert _move(game, 1, "left")  # se guarda para cuando se le pase
    _wait(game, ct.STUN_TIME - 0.05)
    assert basket.x == 0.5 and basket.points == -2  # la fruta le pasa de largo
    _wait(game, 0.25)
    assert game.elapsed > hit_at + ct.STUN_TIME
    assert basket.x < 0.5


def test_finishes_after_45_seconds_and_freezes():
    game = _game()
    _wait(game, ct.DURATION - 0.5)
    assert not game.is_finished()
    _wait(game, 0.6)
    assert game.is_finished()
    elapsed = game.elapsed
    game.update(0.05)
    assert game.elapsed == elapsed
    assert not _move(game, 1, "left")


def test_scores_by_points_with_ties():
    game = _game(6)
    for n, points in enumerate((4, 9, 4, -2, 1, 0), start=1):
        game.baskets[f"p{n}"].points = points
    scores = [(s.player.id, s.rank, s.round_score) for s in game.get_scores()]
    assert scores == [
        ("p2", 1, 100), ("p1", 2, 60), ("p3", 2, 60), ("p5", 4, 20), ("p6", 5, 0), ("p4", 6, 0),
    ]


def test_disconnected_player_ranks_last_and_can_come_back():
    game = _game(3, (0.0, 0.5, ct.GOLDEN), (3.0, 0.5, ct.FRUIT))
    _wait(game, FALL)
    game.disconnect_player("p1")
    game.disconnect_player("p1")
    game.disconnect_player("desconocido")
    assert not game.is_finished()
    last = game.get_scores()[-1]
    assert (last.player.id, last.rank, last.round_score) == ("p1", 3, 0)

    _wait(game, 1.0)
    assert _move(game, 1, "none")
    _wait(game, 3.0)
    assert game.baskets["p1"].points == 4
    assert game.get_scores()[0].round_score == 100


def test_disconnected_basket_stops_collecting():
    game = _game(3, (0.0, 0.5, ct.FRUIT))
    _move(game, 1, "left")
    game.disconnect_player("p1")
    _wait(game, FALL)
    assert (game.baskets["p1"].x, game.baskets["p1"].points) == (0.5, 0)


def test_ends_when_only_one_player_remains():
    game = _game(3)
    game.disconnect_player("p2")
    game.disconnect_player("p3")
    assert game.is_finished()
    assert game.get_scores()[0].player.id == "p1"


@pytest.mark.parametrize("n", [1, 2, 8, 16])
def test_lanes_fit_the_screen(n):
    game = _game(n)
    assert game.lane_left(0) >= 0
    assert game.lane_left(n - 1) + game.lane_width <= 1280
    assert ct.POS_MIN * game.lane_width >= game.item_radius


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    game = _game(8, (0.0, 0.2, ct.FRUIT), (0.4, 0.5, ct.GOLDEN), (0.8, 0.8, ct.BOMB),
                 (0.0, 0.5, ct.BOMB))
    game.rain.sort(key=lambda d: d.time)
    screen = pygame.Surface(size)
    game.render(screen, game.players, 0.0)
    _wait(game, FALL)
    game.disconnect_player("p8")
    game.render(screen, game.players, FALL)
    game.elapsed = ct.DURATION
    game.render(screen, game.players, ct.DURATION)
