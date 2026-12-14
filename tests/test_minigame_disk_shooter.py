from __future__ import annotations

import asyncio

import pygame
import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.audio import SoundEngine
from src.minigames import disk_shooter as ds
from src.screen_manager import HostScreenManager, ScreenState
from src.server import create_app
from src.state import LobbyState, Player


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"J{n}", color="#FF5964", shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


@pytest.fixture
def game() -> ds.DiskShooterMinigame:
    return ds.DiskShooterMinigame(
        players=[_player(1), _player(2)], sound_engine=SoundEngine(auto_init=False)
    )


def _shoot(game, n: int) -> bool:
    return game.handle_input(_player(n), "press", button="a")


def _aim_disc(game, *numbers: int) -> ds.Disc:
    disc = game.spawn_disc(x=400.0, y=400.0, vx=0.0, vy=0.0, lifetime=4.0)
    for n in numbers:
        c = game.crosshairs[f"p{n}"]
        c.x, c.y = disc.x, disc.y
    return disc


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.05))):
        game.update(0.05)


def test_first_shot_takes_the_point(game):
    _aim_disc(game, 1, 2)
    _shoot(game, 2)
    _shoot(game, 1)
    assert game.crosshairs["p2"].hits == 1
    assert game.crosshairs["p1"].hits == 0
    assert game.discs == []
    assert len(game.pops) == 1


def test_miss_outside_radius(game):
    disc = _aim_disc(game, 1)
    game.crosshairs["p1"].x += disc.radius + 1
    _shoot(game, 1)
    assert game.crosshairs["p1"].hits == 0
    assert game.discs == [disc]
    assert game.drain_haptics() == []


def test_hit_queues_haptic_once(game):
    _aim_disc(game, 1)
    _shoot(game, 1)
    assert game.drain_haptics() == [("p1", ds.HIT_HAPTIC_PATTERN)]
    assert game.drain_haptics() == []


def test_cooldown_blocks_spam(game):
    assert _shoot(game, 1)
    assert not _shoot(game, 1)
    _run(game, ds.SHOT_COOLDOWN + 0.05)
    assert _shoot(game, 1)


def test_button_release_does_not_shoot(game):
    assert not game.handle_input(_player(1), "release", button="a")
    assert game.crosshairs["p1"].cooldown == 0.0


def test_crosshair_moves_and_stays_inside_arena(game):
    c = game.crosshairs["p1"]
    start = c.x
    game.handle_input(_player(1), "direction_change", direction="right")
    game.update(0.05)
    assert c.x > start
    _run(game, 6.0)
    assert c.x == game.arena_rect.right
    game.handle_input(_player(1), "direction_change", direction="none")
    game.update(0.05)
    assert c.x == game.arena_rect.right


def test_disc_shrinks_and_vanishes(game):
    disc = game.spawn_disc(x=400.0, y=400.0, vx=0.0, vy=0.0, lifetime=1.0)
    game.spawn_timer = 100.0
    _run(game, 0.5)
    assert disc.radius == pytest.approx(disc.initial_radius / 2)
    _run(game, 0.6)
    assert disc not in game.discs


def test_disc_bounces_off_wall(game):
    disc = game.spawn_disc(x=game.arena_rect.right - 41.0, y=400.0, vx=200.0, vy=0.0, lifetime=4.0)
    _run(game, 0.2)
    assert disc.vx < 0
    assert disc.x + disc.radius <= game.arena_rect.right


def test_match_ends_by_time_and_by_disc_limit(game):
    _run(game, ds.MATCH_DURATION + 1.0)
    assert game.is_finished()
    assert not _shoot(game, 1)

    game.init(game.players, game.screen_size)
    game.spawned = ds.MAX_DISCS
    assert game.is_finished()


def test_scores_rank_ties_and_zero(game):
    assert [s.round_score for s in game.get_scores()] == [0, 0]
    assert [s.rank for s in game.get_scores()] == [1, 1]
    game.crosshairs["p2"].hits = 5
    game.crosshairs["p1"].hits = 2
    assert [(s.player.id, s.round_score, s.rank) for s in game.get_scores()] == [
        ("p2", 100, 1),
        ("p1", 60, 2),
    ]


def test_disconnect_keeps_hits_and_ends_when_empty(game):
    game.crosshairs["p1"].hits = 3
    game.disconnect_player("p1")
    assert not _shoot(game, 1)
    assert not game.is_finished()
    assert game.get_scores()[0].player.id == "p1"
    game.disconnect_player("p2")
    assert game.is_finished()


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    pygame.init()
    players = [_player(n) for n in range(1, 9)]
    game = ds.DiskShooterMinigame(
        players=players, screen_size=size, sound_engine=SoundEngine(auto_init=False)
    )
    game.spawn_disc()
    _aim_disc(game, 1)
    _shoot(game, 1)
    game.disconnect_player("p8")
    game.render(pygame.Surface(size), players, 1.0)


def test_manager_forwards_haptics():
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    sent: list[tuple[str, list[int]]] = []
    manager.haptic_listener = lambda pid, pattern: sent.append((pid, pattern))

    manager.start_minigame(ds.DISK_SHOOTER_INFO, now=0.0)
    manager.start_game(now=0.0, players=[_player(1), _player(2)])
    _aim_disc(manager.active_game, 1)
    manager.handle_input(_player(1), "press", button="a")
    manager.update(0.016)
    assert sent == [("p1", ds.HIT_HAPTIC_PATTERN)]


@pytest.mark.asyncio
async def test_haptic_reaches_only_the_target_phone():
    state = LobbyState()
    async with TestClient(TestServer(create_app(state))) as client:
        first = await client.ws_connect("/ws")
        second = await client.ws_connect("/ws")
        ids = []
        for ws in (first, second):
            await ws.send_json({"type": "join"})
            msg = await ws.receive_json(timeout=2)
            ids.append(msg["player"]["id"])

        assert state.send_haptic(ids[1], [30, 40, 50])
        assert not state.send_haptic("nadie", [30])

        async def _next_haptic(ws):
            while True:
                msg = await ws.receive_json(timeout=2)
                if msg["type"] == "haptic":
                    return msg

        assert (await _next_haptic(second))["pattern"] == [30, 40, 50]
        with pytest.raises(asyncio.TimeoutError):
            while True:
                msg = await first.receive_json(timeout=0.3)
                assert msg["type"] != "haptic"
        await first.close()
        await second.close()
