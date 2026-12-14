from __future__ import annotations

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import snakes as sn
from src.state import Player

_COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 2) -> sn.SnakesMinigame:
    """Partida con la espera inicial ya pasada."""
    game = sn.SnakesMinigame(
        players=[_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False)
    )
    game.elapsed = sn.START_DELAY
    return game


def _place(game, n: int, col: int, row: int, heading: str) -> sn.Snake:
    """Mueve una cabeza, limpiando la celda de salida."""
    snake = game.snakes[f"p{n}"]
    game.owner[snake.row][snake.col] = None
    snake.col, snake.row, snake.heading = col, row, heading
    game._set_owner(col, row, f"p{n}")
    return snake


def _steps(game, count: int) -> None:
    """Avanza pasos de rejilla completos (dos ticks cada uno)."""
    target = game.ticks + 2 * count
    while game.ticks < target and not game.is_finished() and not game._decided():
        game.update(0.001)


def _wait(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _turn(game, n: int, direction: str) -> bool:
    return game.handle_input(_player(n), "direction_change", direction=direction)


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


@pytest.mark.parametrize("n", [1, 2, 8, 12, 16])
def test_spawns_on_the_border_looking_inwards(n):
    game = _game(n)
    cells = set()
    for snake in game.snakes.values():
        assert snake.col in (0, sn.COLS - 1) or snake.row in (0, sn.ROWS - 1)
        dx, dy = sn.DIRECTIONS[snake.heading]
        assert sn._inside(snake.col + dx, snake.row + dy)
        assert game.owner[snake.row][snake.col] == snake.player.id
        cells.add((snake.col, snake.row))
    assert len(cells) == n


def test_nobody_moves_during_start_delay_then_twelve_steps_per_second():
    game = _game()
    game.elapsed = 0.0
    snake = game.snakes["p1"]
    _wait(game, sn.START_DELAY - 0.01)
    assert (snake.col, snake.row) == (0, 9)
    _wait(game, 1.01)
    assert snake.col in (11, 12)


def test_trail_is_permanent_and_releasing_dpad_does_not_stop():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    assert _turn(game, 1, "none")
    _steps(game, 4)
    assert (snake.col, snake.row) == (9, 5)
    assert all(game.owner[5][col] == "p1" for col in range(5, 10))


def test_cannot_reverse():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    assert not _turn(game, 1, "left")
    assert not _turn(game, 1, "diagonal")
    _steps(game, 1)
    assert (snake.col, snake.row, snake.heading) == (6, 5, "right")


def test_quick_turns_between_steps_are_buffered():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    assert _turn(game, 1, "down")
    assert _turn(game, 1, "left")
    _steps(game, 1)
    assert (snake.col, snake.row) == (5, 6)
    _steps(game, 1)
    assert (snake.col, snake.row) == (4, 6)
    assert snake.alive


@pytest.mark.parametrize("presses,expected", [
    (("up", "down"), ["down"]),  # se arrepiente antes del paso: vale la última
    (("up", "right"), ["up", "right"]),
    (("up", "left", "down"), ["up", "left"]),  # lleno y la nueva no vale
    (("up", "left", "right"), ["up", "right"]),  # lleno: sustituye a la segunda
    (("up", "left", "up"), ["up"]),
])
def test_turn_buffer(presses, expected):
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    for direction in presses:
        _turn(game, 1, direction)
    assert snake.turns == expected


@pytest.mark.parametrize("col,row,heading", [
    (sn.COLS - 1, 5, "right"), (0, 5, "left"), (5, 0, "up"), (5, sn.ROWS - 1, "down"),
])
def test_hitting_the_border_eliminates(col, row, heading):
    game = _game(3)
    snake = _place(game, 1, col, row, heading)
    _steps(game, 1)
    assert not snake.alive
    assert snake.crash_cell == (col, row)
    assert game.drain_haptics() == [("p1", sn.CRASH_HAPTIC)]
    assert game.drain_sounds() == [("p1", "hit")]
    assert game.drain_haptics() == [] and game.drain_sounds() == []


@pytest.mark.parametrize("owner", ["p1", "p2"])
def test_hitting_any_trail_eliminates(owner):
    game = _game(3)
    snake = _place(game, 1, 5, 5, "right")
    game._set_owner(6, 5, owner)
    _steps(game, 1)
    assert not snake.alive
    assert game.owner[5][6] == owner


def test_head_on_in_the_same_cell_eliminates_both_tied():
    game = _game(3)
    a = _place(game, 1, 10, 10, "right")
    b = _place(game, 2, 12, 10, "left")
    _steps(game, 1)
    assert not a.alive and not b.alive
    assert game.owner[10][11] is None
    ranks = {s.player.id: (s.rank, s.round_score) for s in game.get_scores()}
    assert ranks == {"p3": (1, 100), "p1": (2, 60), "p2": (2, 60)}


def test_adjacent_heads_swapping_both_die():
    game = _game()
    _place(game, 1, 10, 10, "right")
    _place(game, 2, 11, 10, "left")
    _steps(game, 1)
    assert not game._alive()
    assert [(s.rank, s.round_score) for s in game.get_scores()] == [(1, 100), (1, 100)]


def test_turbo_doubles_speed_for_one_second():
    game = _game()
    fast = _place(game, 1, 2, 5, "right")
    slow = _place(game, 2, 2, 20, "right")
    assert _press(game, 1)
    assert not _press(game, 1)
    _wait(game, 1.0)
    assert slow.col - 2 in (11, 12)
    assert fast.col - 2 in (22, 23, 24)
    before_fast, before_slow = fast.col, slow.col
    _wait(game, 0.5)
    assert fast.col - before_fast in (slow.col - before_slow - 1, slow.col - before_slow,
                                      slow.col - before_slow + 1)
    _wait(game, sn.TURBO_COOLDOWN - 1.5 + 0.02)
    assert _press(game, 1)


def test_turbo_does_not_skip_collisions():
    game = _game()
    snake = _place(game, 1, 2, 5, "right")
    for row in range(3, 8):
        game._set_owner(9, row, "p2")
    _press(game, 1)
    _wait(game, 1.0)
    assert not snake.alive and snake.col == 8


def test_jump_clears_a_single_cell_trail():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    game._set_owner(8, 5, "p2")
    assert _press(game, 1, "b")
    _steps(game, 3)
    assert snake.alive and (snake.col, snake.row) == (9, 5)
    assert game.owner[5][8] == "p2" and not game.jumping(snake)
    assert not _press(game, 1, "b")


def test_jump_does_not_clear_a_two_cell_trail():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    game._set_owner(6, 5, "p2")
    game._set_owner(7, 5, "p2")
    _press(game, 1, "b")
    _steps(game, 1)
    assert not snake.alive


def test_jump_does_not_clear_the_border():
    game = _game()
    snake = _place(game, 1, sn.COLS - 1, 5, "right")
    _press(game, 1, "b")
    _steps(game, 1)
    assert not snake.alive


def test_unused_jump_expires_and_recharges():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    _press(game, 1, "b")
    _wait(game, sn.JUMP_WINDOW + 0.05)
    assert not game.jumping(snake)
    game._set_owner(snake.col + 1, 5, "p2")
    _steps(game, 1)
    assert not snake.alive

    game = _game()
    _place(game, 1, 5, 5, "right")
    _press(game, 1, "b")
    game.elapsed += sn.JUMP_COOLDOWN
    assert _press(game, 1, "b")


def test_last_survivor_wins_after_crash_animation():
    game = _game()
    _place(game, 1, sn.COLS - 1, 5, "right")
    winner = _place(game, 2, 5, 20, "right")
    _steps(game, 1)
    assert not game.is_finished()
    position = (winner.col, winner.row)
    assert not _turn(game, 2, "up")
    _wait(game, sn.CRASH_ANIMATION + 0.02)
    assert game.is_finished()
    assert (winner.col, winner.row) == position
    assert [s.player.id for s in game.get_scores()] == ["p2", "p1"]


def test_points_by_elimination_order():
    game = _game(5)
    for n in range(1, 6):
        _place(game, n, sn.COLS - 1 - n, 3 * n, "right")
    _wait(game, 1.5)
    assert game.is_finished()
    scores = [(s.player.id, s.rank, s.round_score) for s in game.get_scores()]
    assert scores == [("p5", 1, 100), ("p4", 2, 60), ("p3", 3, 40), ("p2", 4, 20), ("p1", 5, 0)]


def test_match_ends_even_if_nobody_touches_anything():
    game = _game(8)
    _wait(game, 10.0)
    assert game.is_finished()


def test_speed_grows_after_ninety_seconds():
    assert sn.step_rate(0) == sn.step_rate(sn.SPEEDUP_START) == sn.STEP_RATE
    assert sn.step_rate(sn.SPEEDUP_START + 10) > sn.STEP_RATE
    assert sn.step_rate(10_000) == sn.MAX_STEP_RATE
    game = _game()
    game.elapsed = sn.SPEEDUP_START + 20
    snake = _place(game, 1, 2, 5, "right")
    _wait(game, 1.0)
    assert snake.col - 2 > 15


def test_pause_ignores_turns_and_buttons():
    game = _game()
    snake = _place(game, 1, 5, 5, "right")
    game.on_pause()
    assert not _turn(game, 1, "up")
    assert not _press(game, 1)
    assert not _press(game, 1, "b")
    assert snake.turns == []
    game.on_resume()
    assert _turn(game, 1, "up")


def test_disconnect_leaves_trail_and_ends_match():
    game = _game(3)
    snake = _place(game, 1, 5, 5, "right")
    _steps(game, 2)
    game.disconnect_player("p1")
    game.disconnect_player("p1")
    game.disconnect_player("desconocido")
    assert not snake.alive and game.owner[5][6] == "p1"
    assert not _press(game, 1)
    assert game.drain_haptics() == []
    _steps(game, 2)
    game.render(pygame.Surface((1280, 720)), game.players, 0.0)
    game.disconnect_player("p2")
    assert game.is_finished()
    assert [s.player.id for s in game.get_scores()] == ["p3", "p2", "p1"]
    game.disconnect_player("p3")  # ya decidida: no cambia el resultado
    assert game.snakes["p3"].alive


def test_unknown_input_is_ignored():
    game = _game()
    assert not game.handle_input(_player(9), "press", button="a")
    assert not game.handle_input(_player(1), "release", button="a")


def _pixel(screen, col: int, row: int) -> tuple[int, int, int]:
    scale = screen.get_width() / 1280
    x = sn.ARENA.left + (col + 0.5) * sn.CELL
    y = sn.ARENA.top + (row + 0.5) * sn.CELL
    return tuple(screen.get_at((int(x * scale), int(y * scale))))[:3]


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players_redraws_new_trail(size):
    pygame.init()
    game = _game(8)
    screen = pygame.Surface(size)
    game.render(screen, game.players, 0.0)
    assert _pixel(screen, 32, 18) == sn.FLOOR_COLOR
    for n in range(1, 9):
        _press(game, n, "a")
        _press(game, n, "b")
    game.disconnect_player("p3")
    _steps(game, 3)
    # Una celda nueva cuando el fondo ya estaba en caché.
    game._set_owner(32, 18, "p2")
    game.render(screen, game.players, 1.0)
    assert _pixel(screen, 32, 18) == sn._trail_color(_COLORS[1])
    assert not game._dirty
    # Cambio de resolución a mitad de partida y animación de choques.
    _wait(game, 10.0)
    other = pygame.Surface((1920, 1080) if size[0] == 1280 else (1280, 720))
    game.render(other, game.players, 1.0)
    assert _pixel(other, 32, 18) == sn._trail_color(_COLORS[1])
