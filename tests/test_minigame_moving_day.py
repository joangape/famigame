from __future__ import annotations

import math
import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import moving_day as md
from src.screen_manager import HostScreenManager, ScreenState
from src.state import LobbyState, Player

_COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]
DT = 1 / 60

# Los índices de las asas del sofá: 0-2 el lado de arriba, 3-5 el de abajo, 6 y 7 los extremos.
TOP_LEFT, TOP_MID, TOP_RIGHT, BOTTOM_LEFT, BOTTOM_MID, BOTTOM_RIGHT, BACK, FRONT = range(8)

# Sala grande sin estorbos para probar la física.
OPEN = md.HouseMap(
    name="Nave vacía",
    rows=tuple(
        "#" * 30 if r in (0, 13) else "#" + "." * 22 + "TTTTTT" + "#" if 1 <= r <= 5
        else "#" + "." * 28 + "#"
        for r in range(14)
    ),
    start=(12.0, 7.0, 0.0),
)


def _player(n: int) -> Player:
    return Player(id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8],
                  shape="circle", connected_at=float(n), last_ping_at=0.0)


def _game(n: int = 2, house: md.HouseMap = OPEN) -> md.MovingDayMinigame:
    game = md.MovingDayMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(3),
    )
    game.load_map(house)
    return game


def _press(game, n: int) -> None:
    game.handle_input(_player(n), "press", button="a")


def _release(game, n: int) -> None:
    game.handle_input(_player(n), "release", button="a")


def _move(game, n: int, direction: str) -> None:
    game.handle_input(_player(n), "direction_change", direction=direction)


def _grab(game, n: int, handle: int) -> md.Mover:
    """Lleva al jugador a un asa y pulsa [A]."""
    mover = game.movers[f"p{n}"]
    mover.x, mover.y = game.piece.world(game.piece.handles[handle].spot)
    _press(game, n)
    assert mover.holding == handle
    return mover


def _wait(game, seconds: float) -> None:
    for _ in range(int(round(seconds / DT))):
        game.update(DT)


def _place(game, col: float, row: float, degrees: float = 0.0) -> None:
    game.piece.x, game.piece.y = md.to_logical(col, row)
    game.piece.angle = math.radians(degrees)


def _pose(game) -> tuple[float, float, float]:
    return game.piece.x, game.piece.y, game.piece.angle


# ---------------------------------------------------------------- agarrar

def test_each_handle_takes_one_player():
    game = _game(2)
    _grab(game, 1, FRONT)
    other = game.movers["p2"]
    other.x, other.y = game.movers["p1"].x, game.movers["p1"].y
    _press(game, 2)
    assert other.holding != FRONT


def test_release_leaves_the_player_free():
    game = _game(2)
    mover = _grab(game, 1, TOP_MID)
    _release(game, 1)
    assert mover.holding is None
    x = mover.x
    _move(game, 1, "left")
    _wait(game, 0.3)
    assert mover.x < x - 20 and mover.holding is None


def test_cannot_grab_from_far_away_but_grabs_when_arriving_with_a_held():
    game = _game(2)
    mover = game.movers["p1"]
    mover.x, mover.y = game.piece.x + 200, game.piece.y
    _press(game, 1)
    assert mover.holding is None
    _move(game, 1, "left")
    _wait(game, 1.0)
    assert mover.holding == FRONT


def test_free_players_do_not_walk_through_the_sofa_or_walls():
    game = _game(2)
    mover = game.movers["p1"]
    mover.x, mover.y = game.piece.x, game.piece.y - 120
    _move(game, 1, "down")
    _wait(game, 1.5)
    assert mover.y <= game.piece.y - md.SOFA_WIDTH / 2 - md.PLAYER_RADIUS + 1
    _move(game, 1, "up")
    _wait(game, 4.0)
    assert mover.y == pytest.approx(md.ARENA.top + md.CELL + md.PLAYER_RADIUS, abs=1)


@pytest.mark.parametrize("house", md.MAPS, ids=lambda m: m.name)
def test_everybody_spawns_on_free_floor(house):
    game = _game(8, house)
    movers = list(game.movers.values())
    for i, m in enumerate(movers):
        assert not md.circle_hits_wall(house, m.x, m.y, md.PLAYER_RADIUS)
        lx, ly = game.piece.local(m.x, m.y)
        assert abs(lx) > md.SOFA_LENGTH / 2 or abs(ly) > md.SOFA_WIDTH / 2
        assert all(math.dist((m.x, m.y), (o.x, o.y)) >= 2 * md.PLAYER_RADIUS for o in movers[i + 1:])


# ---------------------------------------------------------------- peso

@pytest.mark.parametrize("players", [2, 3, 4, 5, 6, 8])
def test_one_player_cannot_move_it_and_half_the_group_can(players):
    handles = [TOP_LEFT, TOP_RIGHT, TOP_MID, BOTTOM_MID, BOTTOM_LEFT]
    alone = _game(players)
    _grab(alone, 1, FRONT)
    _move(alone, 1, "right")
    before = _pose(alone)
    _wait(alone, 1.0)
    assert _pose(alone) == before
    assert alone.heavy

    half = _game(players)
    count = max(2, math.ceil(players / 2))
    for n in range(1, count + 1):
        _grab(half, n, handles[n - 1])
    for n in range(1, count + 1):
        _move(half, n, "right")
    x = half.piece.x
    _wait(half, 1.0)
    assert half.piece.x > x + 20
    assert not half.heavy


def test_a_player_left_alone_can_move_it():
    game = _game(2)
    game.disconnect_player("p2")
    _grab(game, 1, FRONT)
    _move(game, 1, "right")
    x = game.piece.x
    _wait(game, 1.0)
    assert game.piece.x > x + 20


def test_disconnecting_makes_it_lighter():
    game = _game(8)
    heavy, _ = game.thresholds()
    for n in range(5, 9):
        game.disconnect_player(f"p{n}")
    assert game.thresholds()[0] == pytest.approx(heavy / 2)


def test_it_stops_as_soon_as_they_stop_pushing():
    game = _game(2)
    for n, handle in ((1, TOP_MID), (2, BOTTOM_MID)):
        _grab(game, n, handle)
        _move(game, n, "right")
    _wait(game, 1.0)
    for n in (1, 2):
        _move(game, n, "none")
    x = game.piece.x
    _wait(game, 1.0)
    assert game.piece.x - x < 30
    assert game.piece.vx == 0.0


# ---------------------------------------------------------------- giro y paredes

@pytest.mark.parametrize("players", [2, 4, 8])
def test_opposite_ends_turn_it_without_moving_it(players):
    game = _game(players)
    handles = [BACK, FRONT, TOP_LEFT, BOTTOM_RIGHT]
    pushes = ["up", "down", "up", "down"]
    count = max(2, players // 2)
    for n in range(count):
        _grab(game, n + 1, handles[n])
    for n in range(count):
        _move(game, n + 1, pushes[n])
    x, y, angle = _pose(game)
    _wait(game, 0.3)
    assert game.piece.angle > angle + 0.1
    assert (game.piece.x, game.piece.y) == pytest.approx((x, y), abs=0.01)


def test_one_end_alone_does_not_turn_it():
    game = _game(2)
    _grab(game, 1, FRONT)
    _move(game, 1, "down")
    before = _pose(game)
    _wait(game, 1.0)
    assert _pose(game) == before


def _overlaps_wall(game) -> bool:
    return md.rect_hits_wall(game.house, game.piece.x, game.piece.y, game.piece.angle,
                             game.piece.length, game.piece.width)


@pytest.mark.parametrize("velocity", [(md.MAX_SPEED, 0.0), (-md.MAX_SPEED, 0.0),
                                      (0.0, md.MAX_SPEED), (0.0, -md.MAX_SPEED)])
@pytest.mark.parametrize("degrees", [0, 30, 90])
def test_it_never_goes_through_walls(velocity, degrees):
    game = _game(2)
    _place(game, 15, 7, degrees)
    for _ in range(900):
        game.piece.vx, game.piece.vy = velocity
        game.piece.omega = md.MAX_OMEGA
        game.update(0.05)
        assert not _overlaps_wall(game)


def test_sat_uses_the_rotated_shape():
    rows = list(OPEN.rows)
    rows[7] = rows[7][:10] + "#" + rows[7][11:]  # una columna de una celda
    house = md.HouseMap("Columna", tuple(rows), OPEN.start)
    x, y = md.to_logical(10.5, 7.5)
    # En diagonal, la caja que envuelve al sofá pisa la columna pero él no.
    center = (x + 45, y + 45)
    assert not md.rect_hits_wall(house, *center, -math.pi / 4, md.SOFA_LENGTH, md.SOFA_WIDTH)
    assert md.rect_hits_wall(house, *center, math.pi / 4, md.SOFA_LENGTH, md.SOFA_WIDTH)


def test_it_slides_along_a_wall_when_pushed_diagonally():
    game = _game(4)
    _place(game, 8, 12.45)  # pegado a la pared de abajo
    pushes = {1: (TOP_LEFT, "right"), 2: (TOP_RIGHT, "right"), 3: (TOP_MID, "down"), 4: (BACK, "down")}
    for n, (handle, direction) in pushes.items():
        _grab(game, n, handle)
        _move(game, n, direction)
    x = game.piece.x
    _wait(game, 2.0)
    assert game.piece.x > x + 40
    assert not _overlaps_wall(game)


def test_a_grabber_that_would_hit_a_wall_lets_go_and_the_sofa_goes_on():
    game = _game(4)
    _place(game, 8, 11.65)
    slipping = _grab(game, 1, BOTTOM_MID)
    for n, handle in ((2, TOP_LEFT), (3, TOP_RIGHT), (4, TOP_MID)):
        _grab(game, n, handle)
    for n in range(1, 5):
        _move(game, n, "down")
    y = game.piece.y
    game.drain_haptics()
    game.drain_sounds()
    _wait(game, 1.0)
    assert slipping.holding is None and slipping.notice > 0.0
    assert game.piece.y > y + 10
    assert not md.circle_hits_wall(game.house, slipping.x, slipping.y, md.HOLD_RADIUS)
    assert "p1" in dict(game.drain_haptics())
    assert ("p1", "hit") in game.drain_sounds()
    assert len(game.holders()) == 3


@pytest.mark.parametrize("speed,bumps", [(md.BUMP_SPEED * 0.6, 0), (md.BUMP_SPEED * 2.5, 1)])
def test_only_hard_hits_count(speed, bumps):
    game = _game(2)
    _grab(game, 1, BACK)
    _place(game, 26.9, 7)
    game.movers["p1"].x, game.movers["p1"].y = game.piece.world(game.piece.handles[BACK].spot)
    game.drain_sounds()
    game.piece.vx = speed
    # Sin empujar, el rozamiento lo frena: se repone la velocidad hasta que toca.
    for _ in range(60):
        if game.piece.vx:
            game.piece.vx = speed
        game.update(DT)
    assert game.bumps == bumps
    assert len(game.piece.marks) == bumps
    assert (("p1", "bump") in game.drain_sounds()) == bool(bumps)


def test_leaning_on_a_wall_is_not_a_bump_every_frame():
    game = _game(2)
    _place(game, 27.3, 7)
    for n, handle in ((1, TOP_MID), (2, BOTTOM_MID)):
        _grab(game, n, handle)
        _move(game, n, "right")
    _wait(game, 3.0)
    assert game.bumps <= 1


# ---------------------------------------------------------------- fin y puntos

def _into_truck(game) -> None:
    game.piece.x, game.piece.y = game.truck.center
    game.piece.angle = 0.0
    game.update(DT)


def test_delivery_with_time_to_spare_adds_the_shelf_and_a_star():
    game = _game(2)
    mover = _grab(game, 1, FRONT)
    game.bumps = 3
    _into_truck(game)
    assert game.delivered and game.piece.kind == "shelf" and not game.is_finished()
    assert mover.holding is None and game.stars == 2
    _into_truck(game)
    assert game.stars == 3 and not game.is_finished()
    _wait(game, md.CELEBRATION_TIME + 0.1)
    assert game.is_finished()
    result = game.get_team_result()
    assert result.success and result.headline == "¡Mudanza completada!"
    assert "Golpes: 3" in result.details


def test_late_delivery_ends_after_the_celebration():
    game = _game(2)
    game.elapsed = 100.0
    _into_truck(game)
    assert game.delivered and game.piece.kind == "sofa" and not game.is_finished()
    _wait(game, md.CELEBRATION_TIME - 0.2)
    assert not game.is_finished()
    _wait(game, 0.3)
    assert game.is_finished() and game.elapsed < md.TIME_LIMIT


def test_it_must_be_entirely_inside_the_truck():
    game = _game(2)
    game.piece.x, game.piece.y = game.truck.left + md.SOFA_LENGTH / 2 - 3, game.truck.centery
    assert not game.piece_in_truck()
    game.piece.x += 4
    assert game.piece_in_truck()


@pytest.mark.parametrize("bumps,stars", [(0, 3), (1, 3), (2, 2), (4, 2), (5, 1), (20, 1)])
def test_stars_by_bumps(bumps, stars):
    game = _game(2)
    game.elapsed = 100.0
    game.bumps = bumps
    _into_truck(game)
    assert game.stars == stars


def test_running_out_of_time_after_the_sofa_is_still_a_win():
    game = _game(2)
    _into_truck(game)
    game.elapsed = md.TIME_LIMIT
    assert game.is_finished() and game.get_team_result().success


def test_timeout_reports_the_progress():
    game = _game(2)
    start = game.remaining_distance(game.piece.x, game.piece.y)
    assert game.progress == pytest.approx(0.0)
    game.piece.x = (game.piece.x + game.truck.centerx) / 2
    game.piece.y = (game.piece.y + game.truck.centery) / 2
    expected = 1 - game.remaining_distance(game.piece.x, game.piece.y) / start
    game.elapsed = md.TIME_LIMIT - DT / 2
    _wait(game, DT)
    assert game.is_finished()
    result = game.get_team_result()
    assert not result.success and result.stars == 0
    assert result.progress == pytest.approx(expected) and 0.3 < result.progress < 0.7
    assert result.headline == "¡El camión se ha ido sin el sofá!"


@pytest.mark.parametrize("house", md.MAPS, ids=lambda m: m.name)
def test_progress_follows_the_corridors_not_the_straight_line(house):
    game = _game(2, house)
    straight = math.dist((game.piece.x, game.piece.y), game.truck.center)
    assert game.remaining_distance(game.piece.x, game.piece.y) > straight
    assert game.remaining_distance(*game.truck.center) == 0.0


def test_contribution_counts_only_pushes_in_favour():
    game = _game(4)
    pushes = {1: (TOP_LEFT, "right"), 2: (TOP_RIGHT, "right"), 3: (BOTTOM_MID, "right"), 4: (BACK, "left")}
    for n, (handle, _) in pushes.items():
        _grab(game, n, handle)
    for n, (_, direction) in pushes.items():
        _move(game, n, direction)
    game.piece.vx = 50.0
    _wait(game, 1.0)
    assert game.contributions["p1"] > 0 and game.contributions["p4"] == 0.0
    scores = {s.player.id: s.round_score for s in game.get_scores()}
    assert scores["p4"] == min(scores.values()) and scores["p1"] > scores["p4"]


def test_turning_also_counts_as_useful_work():
    game = _game(2)
    for n, handle, direction in ((1, BACK, "up"), (2, FRONT, "down")):
        _grab(game, n, handle)
        _move(game, n, direction)
    _wait(game, 0.5)
    assert game.contributions["p1"] > 0 and game.contributions["p2"] > 0


def test_scores_base_extras_and_disconnected():
    game = _game(4)
    game.contributions.update({"p1": 30.0, "p2": 20.0, "p3": 90.0})
    game.disconnect_player("p3")
    game.elapsed = 100.0
    _into_truck(game)
    scores = {s.player.id: s.round_score for s in game.get_scores()}
    assert scores == {"p1": 100, "p2": 95, "p3": 0, "p4": 80}


def test_disconnections_mid_game():
    game = _game(3, md.MAPS[0])
    _grab(game, 1, FRONT)
    game.disconnect_player("p1")
    assert not game.holders() and not game.is_finished()
    assert not game.handle_input(_player(1), "press", button="a")
    _wait(game, 0.5)
    game.render(pygame.Surface((1280, 720)), [], 0.0)
    game.disconnect_player("p2")
    game.disconnect_player("p3")
    game.disconnect_player("desconocido")
    _wait(game, 0.5)
    assert game.is_finished()
    assert [s.round_score for s in game.get_scores()] == [0, 0, 0]


def test_resume_releases_whoever_let_go_during_the_pause():
    game = _game(2)
    kept, dropped = _grab(game, 1, BACK), _grab(game, 2, FRONT)
    kept.player.input_state["buttons"]["a"] = True
    game.on_pause()
    game.on_resume()
    assert kept.holding == BACK and dropped.holding is None


# ---------------------------------------------------------------- se puede resolver

# Guion por casa: posiciones del sofá (columna, fila, ángulo) hasta el camión.
ROUTES = {
    "El piso del pasillo": [
        (5, 9.5, 90), (5, 9.5, 0), (13, 9.5, 0), (26, 9.5, 0), (26, 3.5, 0), (13, 3.5, 0),
    ],
    "El salón de la columna": [
        (4.5, 3.5, 90), (4.5, 3.5, 0), (11, 3.5, 0), (17, 3.5, 0), (17, 10.5, 0),
        (23.5, 10.5, 0), (25.5, 10.5, 0), (25.5, 3.5, 0),
    ],
    "La casa de la puerta": [
        (4, 4.5, 0), (17, 4.5, 0), (21.5, 3.5, 0), (21.5, 3.5, 90), (21.5, 10.5, 90),
        (21.5, 10.5, 0), (21.5, 9.5, 0), (9, 9.5, 0), (4, 9.5, 0), (4, 10.5, 0),
    ],
}
# Con dos jugadores, parejas de asas opuestas por orden de preferencia.
PAIRS = ((BACK, FRONT), (TOP_LEFT, BOTTOM_RIGHT), (BOTTOM_LEFT, TOP_RIGHT), (TOP_MID, BOTTOM_MID))


def _regrab(game, players: int) -> None:
    """Quien se ha soltado vuelve a un asa libre en la que quepa."""
    piece = game.piece

    def fits(handle: int) -> bool:
        return not md.circle_hits_wall(game.house, *piece.world(piece.handles[handle].spot),
                                       md.HOLD_RADIUS)

    if players == 2:
        best = next((p for p in PAIRS if all(map(fits, p))), None)
        if best and {m.holding for m in game.holders()} != set(best):
            for n in (1, 2):
                _release(game, n)
            for n, handle in zip((1, 2), best):
                _grab(game, n, handle)
        return
    for n in range(1, players + 1):
        if game.movers[f"p{n}"].holding is None:
            taken = {m.holding for m in game.holders()}
            handle = next((i for pair in PAIRS for i in pair if i < len(piece.handles) and i not in taken and fits(i)), None)
            if handle is not None:
                _release(game, n)
                _grab(game, n, handle)


def _steer(game, target: tuple[float, float, float]) -> bool:
    """Decide hacia dónde empuja cada uno. True si ya está en la posición."""
    piece = game.piece
    x, y = md.to_logical(target[0], target[1])
    turn = (math.radians(target[2]) - piece.angle + math.pi / 2) % math.pi - math.pi / 2
    dx, dy = x - piece.x, y - piece.y
    pushes: dict[str, str] = {}
    if abs(turn) > math.radians(4):
        if abs(turn - piece.omega * 0.07) > math.radians(3) and (turn - piece.omega * 0.07) * turn > 0:
            for m in game.holders():
                rx, ry = piece.world(piece.handles[m.holding].edge, x=0.0, y=0.0)
                pushes[m.player.id] = max(
                    ("up", "down", "left", "right"),
                    key=lambda d: math.copysign(1, turn) * (
                        rx * md.DIRECTION_VECTORS[d][1] - ry * md.DIRECTION_VECTORS[d][0]),
                )
    else:
        direction = None
        if abs(dx) > 7:
            direction = ("right" if dx > 0 else "left") if (dx - piece.vx * 0.15) * dx > 0 else "none"
        elif abs(dy) > 7:
            direction = ("down" if dy > 0 else "up") if (dy - piece.vy * 0.15) * dy > 0 else "none"
        elif math.hypot(piece.vx, piece.vy) < 5:
            return True
        pushes = {m.player.id: direction or "none" for m in game.holders()}
    for m in game.holders():
        _move(game, m.player.number, pushes.get(m.player.id, "none"))
    return False


@pytest.mark.parametrize("players", [2, 3, 5, 8])
@pytest.mark.parametrize("house", md.MAPS, ids=lambda m: m.name)
def test_every_house_can_be_solved(house, players):
    game = _game(players, house)
    for target in ROUTES[house.name]:
        if game.delivered:
            break
        for _ in range(int(40 / DT)):
            _regrab(game, players)
            if _steer(game, target):
                break
            game.elapsed = 0.0  # se comprueba la geometría, no la prisa
            game.update(DT)
            assert not _overlaps_wall(game)
            if game.delivered:
                break
        else:
            pytest.fail(f"Atascado hacia {target}: {_pose(game)}")
    assert game.delivered


@pytest.mark.parametrize("house", md.MAPS, ids=lambda m: m.name)
def test_every_house_has_a_door_narrower_than_the_sofa(house):
    """Con el sofá atravesado, no se llega al camión por ninguna puerta."""
    wide = int(md.SOFA_LENGTH // md.CELL) + 1  # celdas que necesita de lado
    start = (int(house.start[0]), int(house.start[1]))

    def clear(col, row, w, h):
        return all(not house.is_wall(c, r) for c in range(col, col + w) for r in range(row, row + h))

    def reaches(w, h):
        frontier = [(c, r) for c in range(start[0] - w, start[0] + 1)
                    for r in range(start[1] - h, start[1] + 1) if clear(c, r, w, h)]
        seen = set(frontier)
        while frontier:
            c, r = frontier.pop()
            if any(house.rows[rr][cc] == "T" for cc in range(c, c + w) for rr in range(r, r + h)):
                return True
            for n in ((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)):
                if n not in seen and clear(*n, w, h):
                    seen.add(n)
                    frontier.append(n)
        return False

    assert reaches(1, 1)
    assert not reaches(wide, wide)
    assert all(len(row) == md.COLS for row in house.rows) and len(house.rows) == md.ROWS


# ---------------------------------------------------------------- integración y dibujo

@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
@pytest.mark.parametrize("players", [2, 8])
def test_render(size, players):
    pygame.init()
    for house in md.MAPS:
        game = _game(players, house)
        screen = pygame.Surface(size)
        game.render(screen, [], 0.0)
        _regrab(game, players)
        for n in range(1, players + 1):
            _move(game, n, "left")
        game.bumps = 2
        game.piece.marks = [(20.0, 10.0)]
        _wait(game, 0.3)
        game.movers["p1"].notice = 1.0
        game.heavy = True
        game.net_force = (md.FORCE, 0.0)
        game.render(screen, [], 1.0)
        _into_truck(game)
        game.render(screen, [], 2.0)
        _into_truck(game)
        game.render(screen, [], 3.0)


def test_results_screen_shows_the_team_banner():
    pygame.init()
    state = LobbyState()
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    state.set_input_listener(manager.handle_input)
    state.add_player("Ana"), state.add_player("Luis")
    manager.render(pygame.Surface((1280, 720)), state.snapshot(), 0.0)
    info = manager.minigame_manager.get_info("moving_day")
    assert info.cooperative
    manager.start_minigame(info, now=0.0)
    manager.start_game(now=0.0, players=state.snapshot())
    manager.active_game.elapsed = md.TIME_LIMIT
    manager.update(1.0)
    assert manager.state == ScreenState.RESULTS
    assert manager.leaderboard_renderer.team_result.headline == "¡El camión se ha ido sin el sofá!"
