from __future__ import annotations

import math
import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import king_of_the_hill as koth
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]
ZONE = (640.0, 400.0)


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 3, seed: int = 1) -> koth.KingOfTheHillMinigame:
    """Zona fija en el centro y todos los jugadores lejos de ella."""
    game = koth.KingOfTheHillMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False),
        rng=random.Random(seed),
    )
    game.zone = ZONE
    for i in range(n):
        _place(game, i + 1, -420.0 + 110.0 * i, 240.0)
    return game


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _place(game, n: int, dx: float, dy: float = 0.0) -> koth.Contender:
    """Coloca al jugador quieto, en coordenadas relativas al centro de la zona."""
    c = game.contenders[f"p{n}"]
    c.x, c.y, c.vx, c.vy = game.zone[0] + dx, game.zone[1] + dy, 0.0, 0.0
    return c


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


def _move(game, n: int, direction: str) -> None:
    assert game.handle_input(_player(n), "direction_change", direction=direction)


def _inside(zone, c) -> bool:
    return math.hypot(c.x - zone[0], c.y - zone[1]) <= koth.ZONE_RADIUS


@pytest.mark.parametrize("seed", range(20))
def test_zones_stay_inside_and_nobody_starts_on_the_first(seed):
    game = koth.KingOfTheHillMinigame(
        players=[_player(i) for i in range(1, 9)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(seed),
    )
    assert not game.occupants()
    zones = [game.zone]
    for _ in range(7):
        zones.append(game.next_zone)
        game.elapsed = game.zone_moves_at - 0.001
        game.update(0.01)
        assert game.zone == zones[-1]
    area = koth.ARENA.inflate(-2 * koth.ZONE_RADIUS + 2, -2 * koth.ZONE_RADIUS + 2)
    assert all(area.collidepoint(z) for z in zones)
    assert all(math.dist(a, b) >= koth.ZONE_MIN_JUMP for a, b in zip(zones, zones[1:]))


def test_zone_moves_every_eight_seconds_with_warning():
    game = _game()
    following = game.next_zone
    _run(game, koth.ZONE_PERIOD - koth.ZONE_WARNING - 0.1)
    assert not game.warning
    _run(game, 0.2)
    assert game.warning and game.zone == ZONE
    _run(game, koth.ZONE_WARNING)
    assert game.zone == following and not game.warning


def test_only_a_lone_player_scores_and_feels_it_each_second():
    game = _game()
    king = _place(game, 1, 0.0)
    _run(game, 2.5)
    assert king.held == pytest.approx(2.5) and king.points == 2
    assert game.drain_haptics() == [("p1", koth.SCORE_HAPTIC)] * 2
    _place(game, 2, 60.0)
    _run(game, 2.0)
    assert king.held == pytest.approx(2.5)
    assert game.contenders["p2"].held == 0.0
    assert game.drain_haptics() == []
    _place(game, 2, 0.0, 240.0)
    _run(game, 1.0)
    assert king.points == 3


def test_push_throws_a_touching_rival_out_and_both_phones_bump():
    game = _game()
    a = _place(game, 1, 2 * koth.PLAYER_RADIUS)
    b = _place(game, 2, 4 * koth.PLAYER_RADIUS)
    game.update(0.01)
    game.drain_sounds()
    _run(game, 0.5)
    assert game.drain_sounds() == []  # pegados sin moverse no suenan más
    a.facing = "right"
    assert _press(game, 1)
    _run(game, 0.3)
    assert _inside(ZONE, a) and not _inside(ZONE, b)
    assert game.drain_sounds() == [("p1", "bump"), ("p2", "bump")]


def test_push_has_a_cooldown():
    game = _game()
    assert _press(game, 1)
    assert not _press(game, 1)
    _run(game, koth.PUSH_COOLDOWN - 0.05)
    assert not _press(game, 1)
    _run(game, 0.1)
    assert _press(game, 1)


def test_players_cannot_leave_the_arena():
    game = _game()
    c = _place(game, 1, 0.0)
    for direction, edge in (("left", "left"), ("up", "top"), ("right", "right"), ("down", "bottom")):
        _move(game, 1, direction)
        _press(game, 1)
        _run(game, 5.0)
        value = c.x if edge in ("left", "right") else c.y
        sign = 1 if edge in ("left", "top") else -1
        assert value == getattr(koth.ARENA, edge) + sign * koth.PLAYER_RADIUS


def test_first_to_twenty_wins_at_once():
    game = _game()
    king = _place(game, 1, 0.0)
    king.held = koth.TARGET_POINTS - 0.5
    game.contenders["p2"].held = 7.0
    _run(game, 0.45)
    assert not game.is_finished()
    _run(game, 0.2)
    assert game.is_finished() and king.points == koth.TARGET_POINTS
    elapsed = game.elapsed
    game.update(0.05)
    assert game.elapsed == elapsed and not _press(game, 1)
    scores = game.get_scores()
    assert [s.player.id for s in scores] == ["p1", "p2", "p3"]
    assert [s.round_score for s in scores] == [100, 60, 0]


def test_time_limit_ranks_by_accumulated_time():
    game = _game(5)
    for n, held in ((1, 3.2), (2, 9.0), (3, 3.9), (4, 3.2), (5, 1.0)):
        game.contenders[f"p{n}"].held = held
    game.elapsed = koth.MATCH_DURATION - 0.02
    assert not game.is_finished()
    game.update(0.05)
    assert game.is_finished()
    scores = game.get_scores()
    assert [s.player.id for s in scores] == ["p2", "p3", "p1", "p4", "p5"]
    assert [s.rank for s in scores] == [1, 2, 3, 3, 5]
    assert [s.round_score for s in scores] == [100, 60, 40, 40, 0]


def test_disconnect_mid_game():
    game = _game(3)
    king = _place(game, 1, 0.0)
    rival = _place(game, 2, 60.0)
    rival.held = 5.0
    game.disconnect_player("p2")
    game.disconnect_player("p2")
    game.disconnect_player("desconocido")
    assert not _press(game, 2)
    _run(game, 1.0)
    assert king.held == pytest.approx(1.0)  # el ausente ya no disputa la zona
    assert not game.is_finished()
    scores = game.get_scores()
    assert [s.player.id for s in scores] == ["p1", "p3", "p2"]
    assert [s.round_score for s in scores] == [100, 0, 0]
    game.disconnect_player("p1")
    game.disconnect_player("p3")
    assert game.is_finished()
    game.update(0.05)
    game.render(pygame.Surface((1280, 720)), game.players, 0.0)


def test_unknown_input_is_ignored():
    game = _game()
    assert not game.handle_input(_player(1), "direction_change", direction="diagonal")
    assert not game.handle_input(_player(9), "press", button="a")
    assert not game.handle_input(_player(1), "release", button="a")
    assert not _press(game, 1, "b")


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    pygame.init()
    game = _game(8)
    screen = pygame.Surface(size)
    scale = size[0] / 1280
    probe = (int((ZONE[0] + 40) * scale), int((ZONE[1] + 40) * scale))

    def zone_pixel():
        game.render(screen, game.players, 0.0)
        return screen.get_at(probe)[:3]

    free = zone_pixel()
    _place(game, 1, -40.0)
    owned = zone_pixel()
    _place(game, 2, 0.0, -50.0)
    contested = zone_pixel()
    assert len({free, owned, contested}) == 3
    _press(game, 1)
    game.disconnect_player("p3")
    game.elapsed = game.zone_moves_at - 1.0
    game.update(0.05)
    game.render(screen, game.players, 1.0)
    game.elapsed = 999.0
    game.render(screen, game.players, 2.0)
