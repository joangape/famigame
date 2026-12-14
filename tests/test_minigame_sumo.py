from __future__ import annotations

import math

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import sumo
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]
CX, CY = sumo.CENTER


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 3) -> sumo.SumoMinigame:
    return sumo.SumoMinigame(
        players=[_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False),
    )


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _place(game, n: int, dx: float, dy: float = 0.0) -> sumo.Wrestler:
    """Coloca al jugador quieto, en coordenadas relativas al centro del ring."""
    w = game.wrestlers[f"p{n}"]
    w.x, w.y, w.vx, w.vy = CX + dx, CY + dy, 0.0, 0.0
    return w


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


def _move(game, n: int, direction: str) -> None:
    assert game.handle_input(_player(n), "direction_change", direction=direction)


def _duel(gap: float = 80.0):
    """p1 a la izquierda y p2 a su derecha; p3 apartado para que la partida siga."""
    game = _game()
    a = _place(game, 1, -gap)
    b = _place(game, 2, 0.0)
    _place(game, 3, 0.0, 200.0)
    a.facing = "right"
    return game, a, b


def test_players_start_apart_inside_the_ring_facing_the_center():
    game = _game(8)
    wrestlers = list(game.wrestlers.values())
    for i, w in enumerate(wrestlers):
        assert math.hypot(w.x - CX, w.y - CY) == pytest.approx(sumo.SPAWN_RADIUS)
        dx, dy = sumo.DIRECTIONS[w.facing]
        assert dx * (CX - w.x) + dy * (CY - w.y) > 0
        for other in wrestlers[i + 1:]:
            assert math.hypot(w.x - other.x, w.y - other.y) > 4 * sumo.PLAYER_RADIUS


def test_movement_has_inertia():
    game = _game()
    w = _place(game, 1, -100.0)
    _move(game, 1, "right")
    game.update(0.05)
    assert 0 < w.vx < sumo.PLAYER_MAX_SPEED
    _run(game, 0.4)
    assert w.vx == pytest.approx(sumo.PLAYER_MAX_SPEED)
    _move(game, 1, "none")
    x = w.x
    _run(game, 0.3)
    assert w.x > x + 20 and 0 < w.vx < sumo.PLAYER_MAX_SPEED / 2


def test_charge_has_cooldown_and_goes_the_last_direction():
    game = _game()
    w = _place(game, 1, 0.0, -100.0)
    _move(game, 1, "down")
    _move(game, 1, "none")
    assert _press(game, 1)
    assert not _press(game, 1)
    assert w.vy == sumo.CHARGE_SPEED and w.vx == 0
    game.update(0.05)
    assert game.charging(w) and w.trail
    _run(game, sumo.CHARGE_COOLDOWN)
    assert not w.trail
    assert _press(game, 1)


def test_holding_a_direction_does_not_cut_the_charge():
    game = _game()
    w = _place(game, 1, -200.0)
    _move(game, 1, "right")
    _press(game, 1)
    _run(game, 0.05)
    assert w.vx > sumo.PLAYER_MAX_SPEED * 2
    _run(game, 0.5)
    assert w.vx <= sumo.PLAYER_MAX_SPEED + 1e-6


def test_charge_transfers_momentum_to_the_target():
    game, a, b = _duel()
    _press(game, 1)
    _run(game, 0.2)
    assert b.vx > a.vx and b.x > CX + 40
    assert {("p1", "bump"), ("p2", "bump")} <= set(game.drain_sounds())


def test_faster_player_pushes_harder():
    game, a, b = _duel(2 * sumo.PLAYER_RADIUS + 1)
    a.vx, b.vx = 500.0, -100.0
    _run(game, 0.02)
    assert b.vx > -a.vx and b.vx > 400  # el rápido domina el choque


def test_planted_player_resists_a_charge():
    pushed = {}
    for planted in (False, True):
        game, a, b = _duel()
        if planted:
            assert _press(game, 2, "b")
        _press(game, 1)
        _run(game, 0.5)
        pushed[planted] = b.x - CX
    assert pushed[True] < pushed[False] / 3
    assert a.x < CX - 2 * sumo.PLAYER_RADIUS  # el atacante sale rebotado


def test_planted_player_cannot_move_or_charge():
    game = _game()
    w = _place(game, 1, 0.0)
    _move(game, 1, "right")
    assert _press(game, 1, "b")
    assert game.mass(w) == sumo.PLAYER_MASS * 3
    assert not _press(game, 1)
    _run(game, sumo.PLANT_TIME - 0.05)
    assert w.x == CX
    _run(game, 0.2)
    assert game.mass(w) == sumo.PLAYER_MASS and w.x > CX
    assert not _press(game, 1, "b")
    _move(game, 1, "none")
    _run(game, sumo.PLANT_COOLDOWN - sumo.PLANT_TIME)
    assert _press(game, 1, "b")


def test_head_on_charges_do_not_cross():
    game, a, b = _duel(120.0)
    b.facing = "left"
    _press(game, 1)
    _press(game, 2)
    for _ in range(4):
        game.update(0.05)
        assert a.x < b.x


def test_falling_out_eliminates_with_long_vibration():
    game = _game()
    w = _place(game, 1, -(sumo.RING_RADIUS - 2))
    _move(game, 1, "left")
    _run(game, 0.2)
    assert not w.alive and w.fell and not game.is_finished()
    assert game.drain_haptics() == [("p1", sumo.FALL_HAPTIC)]
    assert ("p1", "hit") in game.drain_sounds()
    assert not _press(game, 1)


def test_ring_shrinks_after_thirty_seconds():
    game = _game()
    _run(game, 1.0)
    assert game.ring_radius == sumo.RING_RADIUS
    game.elapsed = sumo.SHRINK_START
    _run(game, 2.0)
    assert game.ring_radius == pytest.approx(sumo.RING_RADIUS - 2 * sumo.SHRINK_SPEED)


def test_shrinking_ring_always_ends_the_game():
    game = _game(8)
    for _ in range(1500):
        game.update(0.05)
    assert game.is_finished()


def test_last_inside_wins_after_the_fall_animation():
    game = _game(5)
    order = [3, 1, 5, 2]
    for n in order:
        _place(game, n, sumo.RING_RADIUS + 5)
        game.update(0.02)
    assert not game.is_finished()
    winner = game.wrestlers["p4"]
    assert not _press(game, 4)
    x = winner.x
    _run(game, sumo.FALL_ANIMATION)
    assert game.is_finished() and winner.alive and winner.x == x
    scores = game.get_scores()
    assert [s.player.id for s in scores] == ["p4", "p2", "p5", "p1", "p3"]
    assert [s.round_score for s in scores] == [100, 60, 40, 20, 0]
    assert [s.rank for s in scores] == [1, 2, 3, 4, 5]


def test_simultaneous_falls_tie():
    game = _game(3)
    _place(game, 1, -sumo.RING_RADIUS - 5)
    _place(game, 2, sumo.RING_RADIUS + 5)
    game.update(0.02)
    assert [s.rank for s in game.get_scores()] == [1, 2, 2]


def test_disconnect_mid_game():
    game = _game(3)
    game.disconnect_player("p2")
    game.disconnect_player("p2")
    game.disconnect_player("desconocido")
    assert not game.wrestlers["p2"].alive and not game.is_finished()
    assert not _press(game, 2)
    game.update(0.05)
    game.disconnect_player("p1")
    assert game.is_finished()
    game.update(0.05)
    game.disconnect_player("p3")
    game.render(pygame.Surface((1280, 720)), game.players, 0.0)
    assert [s.player.id for s in game.get_scores()] == ["p3", "p1", "p2"]
    assert game.drain_haptics() == []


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
    _press(game, 1)
    _press(game, 2, "b")
    _run(game, 0.1)
    game.render(screen, game.players, 0.0)
    game.disconnect_player("p3")
    _place(game, 4, sumo.RING_RADIUS + 5)
    game.elapsed = sumo.SHRINK_START + 1.0
    game.update(0.05)
    game.render(screen, game.players, 1.0)
    scale = size[0] / 1280
    assert screen.get_at((int((CX + 40) * scale), int(CY * scale)))[:3] == sumo.RING_INNER_COLOR
    game.elapsed = 999.0
    game.update(0.05)
    game.render(screen, game.players, 2.0)
