from __future__ import annotations

import math

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import sinking_floor as sf
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 2) -> sf.SinkingFloorMinigame:
    return sf.SinkingFloorMinigame(
        players=[_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False)
    )


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _place(game, n: int, col: int, row: int) -> sf.Walker:
    walker = game.walkers[f"p{n}"]
    walker.x, walker.y = sf.tile_center((col, row))
    return walker


def _hole(game, col: int, row: int) -> None:
    game.tiles[(col, row)].state = sf.TileState.FALLEN


def _started(n: int = 2) -> sf.SinkingFloorMinigame:
    """Partida pasada la gracia inicial, con los jugadores en baldosas intactas."""
    game = _game(n)
    game.elapsed = sf.GRACE_TIME
    return game


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


def _move(game, n: int, direction: str) -> None:
    assert game.handle_input(_player(n), "direction_change", direction=direction)


@pytest.mark.parametrize("n", [1, 2, 5, 8])
def test_players_start_apart_on_tile_centers(n):
    walkers = list(_game(n).walkers.values())
    assert len(walkers) == n
    for i, a in enumerate(walkers):
        assert (a.x, a.y) == sf.tile_center(sf.tile_at(a.x, a.y))
        for b in walkers[i + 1:]:
            assert math.hypot(a.x - b.x, a.y - b.y) >= 2 * sf.TILE


def test_grace_time_then_tile_cracks_and_falls_after_delay():
    game = _game()
    walker = _place(game, 1, 2, 2)
    _run(game, sf.GRACE_TIME - 0.1)
    assert game.tiles[(2, 2)].state is sf.TileState.INTACT
    _run(game, 0.2)
    assert game.tiles[(2, 2)].state is sf.TileState.CRACKED
    _run(game, sf.CRACK_TIME - 0.2)
    assert walker.alive
    _run(game, 0.2)
    assert game.tiles[(2, 2)].state is sf.TileState.FALLEN
    assert not walker.alive and walker.fell
    assert ("p1", sf.FALL_HAPTIC) in game.drain_haptics()
    assert ("p1", "hit") in game.drain_sounds()
    assert game.drain_haptics() == [] and game.drain_sounds() == []


def test_moving_leaves_a_trail_of_cracked_tiles():
    game = _started()
    _place(game, 1, 1, 1)
    _move(game, 1, "right")
    _run(game, 0.7)
    assert all(game.tiles[(c, 1)].state is not sf.TileState.INTACT for c in (1, 2, 3))
    assert game.walkers["p1"].alive


def test_jump_crosses_a_one_tile_hole():
    game = _started()
    walker = _place(game, 1, 2, 2)
    _hole(game, 3, 2)
    walker.x += sf.TILE / 2 - 4  # justo antes del borde
    _move(game, 1, "right")
    assert _press(game, 1)
    _move(game, 1, "none")  # soltar en el aire no corta el salto
    _run(game, sf.JUMP_TIME + 0.02)
    assert walker.alive
    assert sf.tile_at(walker.x, walker.y) == (4, 2)


def test_walking_into_a_hole_eliminates():
    game = _started()
    walker = _place(game, 1, 2, 2)
    _hole(game, 3, 2)
    _move(game, 1, "right")
    _run(game, 0.4)
    assert not walker.alive


def test_jump_has_cooldown_and_hole_underneath_waits_for_landing():
    game = _started()
    walker = _place(game, 1, 2, 2)
    assert _press(game, 1)
    assert not _press(game, 1)
    _hole(game, 2, 2)
    _run(game, sf.JUMP_TIME - 0.05)
    assert walker.alive and game.airborne(walker)
    _run(game, 0.1)
    assert not walker.alive
    other = _game()
    assert _press(other, 1)
    _run(other, sf.JUMP_COOLDOWN + 0.02)
    assert _press(other, 1)
    assert not _press(other, 1, "b")


def test_players_can_push_each_other_into_a_hole_and_bump_once():
    game = _started(3)
    pusher, victim = _place(game, 1, 2, 2), _place(game, 2, 3, 2)
    _hole(game, 4, 2)
    _move(game, 1, "right")
    _run(game, 0.6)
    assert not victim.alive and pusher.alive
    assert [s for s in game.drain_sounds() if s[1] == "bump"] == [("p1", "bump"), ("p2", "bump")]


def test_jumping_player_passes_over_others():
    game = _started(3)
    jumper, other = _place(game, 1, 2, 2), _place(game, 2, 3, 2)
    x = other.x
    jumper.x += 10
    _move(game, 1, "right")
    _press(game, 1)
    _run(game, 0.3)
    assert other.x == x and jumper.x > x


def test_players_stay_inside_arena():
    game = _game()
    for direction in ("left", "up"):
        _move(game, 1, direction)
        _run(game, 1.0)
        walker = game.walkers["p1"]
        walker.airborne_until = 0.0
    assert walker.x >= sf.ARENA.left + sf.PLAYER_RADIUS
    assert walker.y >= sf.ARENA.top + sf.PLAYER_RADIUS


def test_floor_collapses_from_the_edges_after_30_seconds():
    game = _game()
    for walker in game.walkers.values():
        walker.airborne_until = 1e9  # que no pisen ni caigan
    game.elapsed = sf.COLLAPSE_START - 0.02
    game._advance_tiles(0.0)
    assert all(t.state is sf.TileState.INTACT for t in game.tiles.values())
    _run(game, 5.0)
    broken = [c for c, t in game.tiles.items() if t.state is not sf.TileState.INTACT]
    assert 18 <= len(broken) <= 23
    assert all(sf._ring(c) == 0 for c in broken)
    _run(game, 20.0)
    assert game.tiles[(0, 0)].state is sf.TileState.FALLEN
    assert game.tiles[(8, 4)].state is sf.TileState.INTACT


def test_last_standing_wins_after_fall_animation_and_cannot_fall():
    game = _started()
    loser, winner = _place(game, 1, 2, 2), _place(game, 2, 8, 2)
    _hole(game, 2, 2)
    game.update(0.01)
    assert not loser.alive and not game.is_finished()
    _hole(game, 8, 2)
    _run(game, sf.FALL_ANIMATION + 0.02)
    assert game.is_finished() and winner.alive
    scores = game.get_scores()
    assert [(s.player.id, s.rank, s.round_score) for s in scores] == [("p2", 1, 100), ("p1", 2, 60)]


def test_scores_follow_elimination_order_with_ties():
    game = _started(6)
    for n in range(1, 7):
        _place(game, n, 2 * n, 2)
    for fallers in ((1,), (2, 3), (4,)):
        for n in fallers:
            _hole(game, 2 * n, 2)
        game.update(0.01)
    game.elapsed = sf.MATCH_DURATION
    assert game.is_finished()
    ranks = {s.player.id: (s.rank, s.round_score) for s in game.get_scores()}
    assert ranks == {
        "p5": (1, 100), "p6": (1, 100), "p4": (3, 40),
        "p2": (4, 20), "p3": (4, 20), "p1": (6, 0),
    }


def test_match_ends_at_sixty_seconds():
    game = _game()
    game.elapsed = sf.MATCH_DURATION - 0.02
    assert not game.is_finished()
    game.update(0.05)
    assert game.is_finished()
    assert {s.rank for s in game.get_scores()} == {1}
    assert not _press(game, 1)


def test_disconnect_mid_game():
    game = _game(3)
    game.disconnect_player("p1")
    game.disconnect_player("p1")
    game.disconnect_player("desconocido")
    assert not game.is_finished()
    assert not _press(game, 1)
    _run(game, 0.1)
    game.disconnect_player("p2")
    assert game.is_finished()
    assert [s.player.id for s in game.get_scores()] == ["p3", "p2", "p1"]
    assert game.drain_haptics() == []
    game.render(pygame.Surface((1280, 720)), game.players, 0.0)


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
    game.render(screen, game.players, 0.0)
    game.elapsed = sf.COLLAPSE_START
    _press(game, 1)
    _hole(game, *sf.tile_at(game.walkers["p2"].x, game.walkers["p2"].y))
    game.disconnect_player("p3")
    _run(game, 0.2)
    game.render(screen, game.players, 1.0)
    assert not game.walkers["p2"].alive
    scale = size[0] / 1280
    void = screen.get_at((int((sf.ARENA.left + 2) * scale), int((sf.ARENA.top + 2) * scale)))
    assert void[:3] != (0, 0, 0)
