from __future__ import annotations

import math
import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import tank_battle as tb
from src.state import Player


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"J{n}", color="#FF5964", shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 2, walls: set | None = None) -> tb.TankBattleMinigame:
    g = tb.TankBattleMinigame(
        players=[_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False)
    )
    g.set_map(set() if walls is None else walls)
    return g


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.02))):
        game.update(0.02)


def _place(game, n: int, x: float, y: float, angle: float = 0.0) -> tb.Tank:
    tank = game.tanks[f"p{n}"]
    tank.x, tank.y, tank.angle = x, y, angle
    return tank


def _cell_center(c: int, r: int) -> tuple[float, float]:
    return tb.ARENA.left + (c + 0.5) * tb.CELL, tb.ARENA.top + (r + 0.5) * tb.CELL


@pytest.mark.parametrize("seed", range(40))
def test_generated_map_coverage_and_connectivity(seed):
    walls = tb.generate_walls(random.Random(seed))
    coverage = len(walls) / (tb.COLS * tb.ROWS)
    assert tb.WALL_COVERAGE_MIN <= coverage <= tb.WALL_COVERAGE_MAX + 0.005
    assert tb.free_cells_connected(walls)


def test_each_match_gets_a_new_map():
    maps = {frozenset(tb.TankBattleMinigame(players=[_player(1), _player(2)],
                                            sound_engine=SoundEngine(auto_init=False)).walls)
            for _ in range(5)}
    assert len(maps) > 1


@pytest.mark.parametrize("seed", range(10))
def test_spawns_are_clear_and_apart(seed):
    random.seed(seed)
    g = tb.TankBattleMinigame(players=[_player(i) for i in range(1, 9)],
                              sound_engine=SoundEngine(auto_init=False))
    tanks = list(g.tanks.values())
    for t in tanks:
        assert not g._wall_at(t.x, t.y)
    gaps = [math.hypot(a.x - b.x, a.y - b.y) for i, a in enumerate(tanks) for b in tanks[i + 1:]]
    assert min(gaps) > 3 * tb.CELL


def test_tank_controls_turn_then_drive(game=None):
    g = _game()
    t = _place(g, 1, 400.0, 400.0, 0.0)
    g.handle_input(_player(1), "direction_change", direction="up")
    _run(g, 1.0)
    assert t.x == pytest.approx(400.0 + tb.FORWARD_SPEED)
    g.handle_input(_player(1), "direction_change", direction="right")
    _run(g, math.radians(90) / tb.TURN_SPEED)
    assert t.angle == pytest.approx(math.pi / 2, abs=0.05)
    g.handle_input(_player(1), "direction_change", direction="down")
    _run(g, 1.0)
    assert t.y == pytest.approx(400.0 - tb.REVERSE_SPEED, abs=3)


def test_walls_and_tanks_block_movement():
    wall = {(10, r) for r in range(4, 9)}
    g = _game(walls=wall)
    t = _place(g, 1, *_cell_center(7, 6))
    _place(g, 2, 1100.0, 650.0)
    g.handle_input(_player(1), "direction_change", direction="up")
    _run(g, 2.0)
    assert t.x <= tb.ARENA.left + 10 * tb.CELL - tb.TANK_RADIUS + 0.01

    other = _place(g, 2, t.x - 60, t.y, 0.0)
    t.angle = math.pi
    for _ in range(100):
        g.update(0.02)
        assert math.hypot(t.x - other.x, t.y - other.y) >= 2 * tb.TANK_RADIUS - 0.01


def test_bullet_rate_and_damage():
    g = _game()
    _place(g, 1, 300.0, 400.0, 0.0)
    target = _place(g, 2, 600.0, 400.0, math.pi)
    g.handle_input(_player(1), "press", button="a")
    _run(g, 1.0)
    g.handle_input(_player(1), "release", button="a")
    fired = 1 + int(1.0 / tb.BULLET.cooldown)
    _run(g, 1.0)
    assert tb.MAX_HEALTH - target.health in (fired - 1, fired)
    assert ("p2", tb.HIT_HAPTIC) in g.drain_haptics()


def test_missile_is_slow_strong_and_has_cooldown():
    g = _game()
    _place(g, 1, 300.0, 400.0, 0.0)
    target = _place(g, 2, 600.0, 400.0, math.pi)
    g.handle_input(_player(1), "press", button="b")
    g.handle_input(_player(1), "release", button="b")
    g.handle_input(_player(1), "press", button="b")  # todavía recargando
    g.handle_input(_player(1), "release", button="b")
    assert len(g.shots) == 1
    _run(g, 0.5)
    assert target.health == tb.MAX_HEALTH  # aún en vuelo
    _run(g, 1.0)
    assert target.health == tb.MAX_HEALTH - tb.MISSILE.damage


@pytest.mark.parametrize("button", ["a", "b"])
def test_walls_stop_shots_and_are_not_damaged(button):
    wall = {(12, r) for r in range(4, 9)}
    g = _game(walls=wall)
    _place(g, 1, *_cell_center(8, 6), 0.0)
    target = _place(g, 2, *_cell_center(16, 6), math.pi)
    g.handle_input(_player(1), "press", button=button)
    _run(g, 3.0)
    assert target.health == tb.MAX_HEALTH
    assert g.walls == wall


def test_shots_do_not_hit_their_owner():
    g = _game()
    shooter = _place(g, 1, 400.0, 400.0, 0.0)
    _place(g, 2, 1100.0, 650.0)
    g.handle_input(_player(1), "press", button="a")
    _run(g, 2.0)
    assert shooter.health == tb.MAX_HEALTH


def test_last_tank_standing_wins_and_ranks_by_elimination():
    g = _game(3)
    for n, x in ((1, 200.0), (2, 600.0), (3, 1000.0)):
        _place(g, n, x, 400.0)
    g.tanks["p2"].health = 1
    g._damage(g.tanks["p2"], tb.BULLET)
    assert ("p2", tb.DESTROYED_HAPTIC) in g.drain_haptics()
    assert not g.handle_input(_player(2), "press", button="a")
    _run(g, 0.1)
    g.disconnect_player("p3")
    assert g.is_finished()
    assert [(s.player.id, s.round_score, s.rank) for s in g.get_scores()] == [
        ("p1", 100, 1), ("p3", 60, 2), ("p2", 40, 3),
    ]


def test_simultaneous_destruction_ties():
    g = _game(3)
    g.disconnect_player("p2")
    g.disconnect_player("p3")
    ranks = {s.player.id: s.rank for s in g.get_scores()}
    assert ranks == {"p1": 1, "p2": 2, "p3": 2}


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_eight_players(size):
    pygame.init()
    players = [_player(n) for n in range(1, 9)]
    g = tb.TankBattleMinigame(players=players, screen_size=size, sound_engine=SoundEngine(auto_init=False))
    g.handle_input(players[0], "press", button="a")
    g.handle_input(players[1], "press", button="b")
    g.disconnect_player("p8")
    _run(g, 0.3)
    g.render(pygame.Surface(size), players, 1.0)


def test_spawns_never_crowd_on_many_maps():
    g = _game(8)
    for seed in range(600):
        g.set_map(tb.generate_walls(random.Random(seed)))
        tanks = list(g.tanks.values())
        gaps = [math.hypot(a.x - b.x, a.y - b.y) for i, a in enumerate(tanks) for b in tanks[i + 1:]]
        assert min(gaps) > 3 * tb.CELL, seed
