from __future__ import annotations

import math

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import paint_floor as pf
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 2) -> pf.PaintFloorMinigame:
    return pf.PaintFloorMinigame(
        players=[_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False)
    )


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _place(game, n: int, col: int, row: int) -> pf.Painter:
    painter = game.painters[f"p{n}"]
    painter.x, painter.y = pf.cell_center((col, row))
    return painter


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


def _move(game, n: int, direction: str) -> None:
    assert game.handle_input(_player(n), "direction_change", direction=direction)


def _recount(game) -> None:
    """Los contadores incrementales deben coincidir con la rejilla."""
    for player_id, count in game.counts.items():
        assert count == sum(row.count(player_id) for row in game.owner)


@pytest.mark.parametrize("n", [1, 2, 5, 8])
def test_players_start_apart_inside_arena_with_clean_floor(n):
    game = _game(n)
    painters = list(game.painters.values())
    assert len(painters) == n
    assert all(owner is None for row in game.owner for owner in row)
    for i, a in enumerate(painters):
        assert pf.ARENA.collidepoint(a.x, a.y)
        for b in painters[i + 1:]:
            assert math.hypot(a.x - b.x, a.y - b.y) > 4 * pf.PLAYER_RADIUS


def test_paints_every_cell_touched_by_the_circle():
    game = _game()
    _place(game, 1, 5, 5)
    game.update(0.01)
    # La del centro y sus cuatro vecinas; la esquina de las diagonales queda a 22,6.
    for col, row in ((5, 5), (4, 5), (6, 5), (5, 4), (5, 6)):
        assert game.owner[row][col] == "p1"
    assert game.owner[4][4] is None and game.owner[5][7] is None
    assert game.counts["p1"] == 5
    game.painters["p1"].x += pf.CELL / 2  # entre dos celdas se pisan más
    game.update(0.001)
    assert game.counts["p1"] > 5
    assert game.percentage("p1") == pytest.approx(100 * game.counts["p1"] / 576)


def test_steals_cells_and_keeps_counters():
    game = _game()
    _place(game, 2, 25, 15)
    _place(game, 1, 5, 5)
    _move(game, 1, "right")
    _run(game, 1.0)
    before = game.counts["p1"]
    _move(game, 1, "none")
    _place(game, 1, 25, 2)
    _place(game, 2, 5, 5)
    game.update(0.01)
    assert game.owner[5][5] == "p2"
    assert game.counts["p1"] < before + 5
    _recount(game)


def test_shared_cell_goes_to_the_closest_without_flickering():
    game = _game()
    first, second = _place(game, 1, 5, 5), _place(game, 2, 5, 5)
    first.x -= 10
    second.x += 10
    game.update(0.01)
    assert game.owner[5][4] == "p1" and game.owner[5][6] == "p2"
    middle = game.owner[5][5]
    game._dirty.clear()
    _run(game, 0.5)
    assert game.owner[5][5] == middle and not game._dirty
    _recount(game)


def test_paint_bomb_radius_haptic_and_cooldown():
    game = _game()
    _place(game, 1, 10, 8)
    assert _press(game, 1)
    for col, row in ((10, 8), (13, 8), (7, 8), (10, 11), (12, 10)):
        assert game.owner[row][col] == "p1"
    assert game.owner[8][14] is None and game.owner[11][13] is None
    assert game.counts["p1"] == 29
    assert game.drain_haptics() == [("p1", pf.BOMB_HAPTIC)]
    assert game.drain_haptics() == []
    assert not _press(game, 1)
    _run(game, pf.BOMB_COOLDOWN + 0.02)
    assert _press(game, 1)
    _recount(game)


def test_bomb_near_the_corner_stays_in_the_grid():
    game = _game()
    _place(game, 1, 0, 0)
    assert _press(game, 1)
    assert 0 < game.counts["p1"] < 29
    _recount(game)


def test_sprint_doubles_speed_and_has_cooldown():
    game = _game()
    painter = _place(game, 1, 2, 5)
    _move(game, 1, "right")
    assert _press(game, 1, "b")
    start = painter.x
    _run(game, 1.0)
    assert painter.x - start == pytest.approx(pf.MOVE_SPEED * pf.SPRINT_FACTOR, rel=0.02)
    assert not _press(game, 1, "b")
    _run(game, pf.SPRINT_TIME - 1.0 + 0.02)
    start = painter.x
    _run(game, 0.5)
    assert painter.x - start == pytest.approx(pf.MOVE_SPEED * 0.5, rel=0.02)
    _run(game, pf.SPRINT_COOLDOWN - pf.SPRINT_TIME)
    assert _press(game, 1, "b")


def test_sprint_leaves_no_gaps_at_low_frame_rate():
    game = _game()
    _place(game, 1, 2, 5)
    _move(game, 1, "right")
    _press(game, 1, "b")
    for _ in range(20):
        game.update(0.05)
    last = int((game.painters["p1"].x - pf.ARENA.left) // pf.CELL)
    assert all(game.owner[5][col] == "p1" for col in range(2, last + 1))


def test_players_stay_inside_and_do_not_collide():
    game = _game()
    first, second = _place(game, 1, 1, 1), _place(game, 2, 1, 1)
    for direction in ("left", "up"):
        _move(game, 1, direction)
        _run(game, 1.0)
    assert first.x == pf.ARENA.left + pf.PLAYER_RADIUS
    assert first.y == pf.ARENA.top + pf.PLAYER_RADIUS
    assert (second.x, second.y) == pf.cell_center((1, 1))


def test_scores_by_cells_with_ties():
    game = _game(5)
    for player_id, count in (("p1", 10), ("p2", 50), ("p3", 10), ("p4", 30), ("p5", 1)):
        game.counts[player_id] = count
    scores = {s.player.id: (s.rank, s.round_score) for s in game.get_scores()}
    assert scores == {
        "p2": (1, 100), "p4": (2, 60), "p1": (3, 40), "p3": (3, 40), "p5": (5, 0),
    }


def test_match_ends_at_sixty_seconds():
    game = _game()
    game.elapsed = pf.MATCH_DURATION - 0.02
    assert not game.is_finished()
    game.update(0.05)
    assert game.is_finished()
    assert not _press(game, 1)


def test_disconnect_keeps_paint_and_ranks_last_without_points():
    game = _game(3)
    _place(game, 1, 10, 8)
    _press(game, 1)
    game.drain_haptics()
    painted = game.counts["p1"]
    game.disconnect_player("p1")
    game.disconnect_player("p1")
    game.disconnect_player("desconocido")
    assert not _press(game, 1, "b")
    _run(game, 0.1)
    assert game.counts["p1"] == painted and not game.is_finished()
    scores = game.get_scores()
    assert (scores[-1].player.id, scores[-1].rank, scores[-1].round_score) == ("p1", 3, 0)
    game.disconnect_player("p2")
    assert not game.is_finished()
    assert [(s.rank, s.round_score) for s in game.get_scores()] == [(1, 100), (2, 0), (2, 0)]
    game.render(pygame.Surface((1280, 720)), game.players, 0.0)
    game.disconnect_player("p3")
    assert game.is_finished()


def test_unknown_input_is_ignored():
    game = _game()
    assert not game.handle_input(_player(1), "direction_change", direction="diagonal")
    assert not game.handle_input(_player(9), "press", button="a")
    assert not game.handle_input(_player(1), "release", button="a")


def _pixel(screen, col: int, row: int) -> tuple[int, int, int]:
    scale = screen.get_width() / 1280
    x, y = pf.cell_center((col, row))
    return tuple(screen.get_at((int(x * scale), int(y * scale))))[:3]


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players_redraws_changed_cells(size):
    pygame.init()
    game = _game(8)
    screen = pygame.Surface(size)
    game.render(screen, game.players, 0.0)
    assert _pixel(screen, 16, 9) == pf.FLOOR_COLOR
    for n in range(1, 9):
        _press(game, n, "a")
        _press(game, n, "b")
        _move(game, n, "up")
    game.disconnect_player("p3")
    _run(game, 0.1)
    game.render(screen, game.players, 1.0)
    # Una celda pintada cuando el suelo ya estaba en caché.
    game._set_owner(16, 9, "p2")
    game.render(screen, game.players, 1.0)
    assert _pixel(screen, 16, 9) == pf._paint_color(_COLORS[1])
    assert not game._dirty
    # Cambio de resolución a mitad de partida: la caché se rehace.
    other = pygame.Surface((1920, 1080) if size[0] == 1280 else (1280, 720))
    game.render(other, game.players, 1.0)
    assert _pixel(other, 16, 9) == pf._paint_color(_COLORS[1])
