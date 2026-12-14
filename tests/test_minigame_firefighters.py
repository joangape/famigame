from __future__ import annotations

from collections import deque
import math
import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import firefighters as ff
from src.screen_manager import HostScreenManager, ScreenState
from src.state import LobbyState, Player

_COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]
DT = 1 / 60

# Nave sin estorbos: calle a la izquierda, boca de riego, ambulancia y una sala con un tabique.
OPEN = ff.HouseMap(
    name="Nave de pruebas",
    rows=(
        "_____###################",
        *["_____#........#........#"] * 3,
        "_H___#........#........#",
        "_____d.................#",
        "WWVV_#.................#",
        *["_____#.................#"] * 6,
        "_____###################",
    ),
    pet_spots=((20, 2), (20, 11), (12, 11), (20, 7), (16, 4)),
)


def _player(n: int) -> Player:
    return Player(id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8],
                  shape="circle", connected_at=float(n), last_ping_at=0.0)


def _game(n: int = 2, house: ff.HouseMap = OPEN, fire: bool = False) -> ff.FirefightersMinigame:
    game = ff.FirefightersMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(3),
    )
    game.load_map(house)
    if not fire:
        for cell in game.fire.burning_cells():
            game.fire.level[cell] = 0
        # Una llama lejana y aislada evita que la partida se gane antes de tiempo.
        game.fire.ignite(22, 12)
        game.fire.scale = 0.0
    return game


def _put(game, n: int, col: int, row: int, facing=(1, 0)) -> ff.Fireman:
    m = game.firemen[f"p{n}"]
    m.x, m.y = ff.cell_center(col, row)
    m.facing = facing
    m.safe = (col, row)
    return m


def _press(game, n: int, button: str = "a") -> None:
    game.handle_input(_player(n), "press", button=button)


def _release(game, n: int, button: str = "a") -> None:
    game.handle_input(_player(n), "release", button=button)


def _move(game, n: int, direction: str) -> None:
    game.handle_input(_player(n), "direction_change", direction=direction)


def _wait(game, seconds: float) -> None:
    for _ in range(round(seconds / DT)):
        game.update(DT)


def _corridor() -> ff.HouseMap:
    return ff.HouseMap(name="Tira", rows=("###########", "#...#.._..#", "###########"), pet_spots=())


# ---------------------------------------------------------------------- autómata

def _spread_history(seed: int) -> list:
    grid = ff.FireGrid(ff.MAPS[0], 4, random.Random(seed))
    grid.ignite(14, 9, 3)
    history = []
    for _ in range(60):
        grid.step()
        history.append((grid.burning_cells(), sorted(grid.burnt)))
    return history


def test_same_seed_spreads_the_same():
    assert _spread_history(11) == _spread_history(11)
    assert _spread_history(11) != _spread_history(12)


def test_fire_never_crosses_walls_or_the_street():
    grid = ff.FireGrid(_corridor(), 8, random.Random(1))
    grid.scale = 1000.0
    grid.ignite(1, 1)
    for _ in range(20):
        grid.step()
    assert {c for c, _ in grid.burning_cells()} == {1, 2, 3}
    assert not grid.ignite(4, 1) and not grid.ignite(7, 1)


def test_fire_grows_runs_out_of_fuel_and_stays_burnt():
    grid = ff.FireGrid(_corridor(), 2, random.Random(1))
    grid.scale = 0.0
    grid.ignite(1, 1)
    levels = []
    for _ in range(int(ff.FUEL["."] / ff.FIRE_STEP)):
        levels.append(grid.level_at(1, 1))
        grid.step()
    assert levels[0] == 1 and levels[ff.GROW_STEPS] == 2 and levels[2 * ff.GROW_STEPS] == 3
    assert max(levels) == ff.MAX_LEVEL
    assert grid.level_at(1, 1) == 0 and (1, 1) in grid.burnt
    assert not grid.ignite(1, 1)
    assert grid.intact_fraction() == pytest.approx(1 - 1 / len(grid.flammable))


def test_spread_scales_with_players_and_material():
    two = ff.FireGrid(ff.MAPS[0], 2)
    eight = ff.FireGrid(ff.MAPS[0], 8)
    assert eight.spread_probability(14, 9) == pytest.approx(two.spread_probability(14, 9) * 1.4 / 0.8)
    assert two.spread_probability(9, 8) > two.spread_probability(14, 9)  # mueble y suelo
    assert two.spread_probability(5, 0) == 0.0


def test_a_doused_cell_stays_wet_for_a_while():
    grid = ff.FireGrid(_corridor(), 2, random.Random(1))
    grid.scale = 1000.0
    grid.ignite(1, 1)
    grid.ignite(2, 1)
    assert grid.douse(2, 1, 2) == 1
    grid.step()
    assert grid.level_at(2, 1) == 0
    for _ in range(int(ff.WET_TIME / ff.FIRE_STEP) + 1):
        grid.step()
    assert grid.level_at(2, 1) > 0


# ------------------------------------------------------------------------ cubos

def test_filling_needs_holding_a_next_to_the_hydrant():
    game = _game()
    m = _put(game, 1, 2, 4, facing=(-1, 0))
    _press(game, 1)
    _wait(game, 0.4)
    assert 0 < m.fill < ff.FILL_TIME and not m.bucket
    _release(game, 1)
    _wait(game, 0.4)
    assert m.fill == 0.0 and not m.bucket
    _press(game, 1)
    _wait(game, ff.FILL_TIME + 0.05)
    assert m.bucket
    assert game.contributions["p1"] == ff.POINTS_FILL


def test_no_filling_far_from_the_hydrant():
    game = _game()
    m = _put(game, 1, 4, 4)
    _press(game, 1)
    _wait(game, 1.0)
    assert not m.bucket


def test_each_hydrant_fills_one_bucket_at_a_time():
    game = _game()
    a, b = _put(game, 1, 2, 4), _put(game, 2, 1, 3)
    _press(game, 1)
    _press(game, 2)
    _wait(game, ff.FILL_TIME + 0.05)
    assert a.bucket and not b.bucket
    _wait(game, ff.FILL_TIME)
    assert b.bucket


def test_throwing_water_lowers_the_target_and_its_sides():
    game = _game()
    m = _put(game, 1, 8, 8)
    m.bucket = True
    for cell in ((10, 8), (10, 7), (10, 9), (11, 8)):
        game.fire.ignite(*cell, 3)
    _press(game, 1)
    assert not m.bucket
    assert [game.fire.level_at(*c) for c in ((10, 8), (10, 7), (10, 9), (11, 8))] == [1, 2, 2, 3]
    assert game.contributions["p1"] == 4 * ff.POINTS_LEVEL
    assert ("p1", "hit") in game.drain_sounds()


def test_water_does_not_go_through_walls():
    game = _game()
    m = _put(game, 1, 13, 2)
    m.bucket = True
    game.fire.ignite(15, 2, 3)
    _press(game, 1)
    assert m.bucket and game.fire.level_at(15, 2) == 3


def test_passing_the_bucket_to_an_empty_handed_mate_in_front():
    game = _game(3)
    a, b = _put(game, 1, 8, 8), _put(game, 2, 9, 8)
    _put(game, 3, 7, 8)  # detrás: no cuenta
    a.bucket, a.bucket_holders = True, frozenset(("p1",))
    _press(game, 1)
    assert b.bucket and not a.bucket
    assert game.contributions["p1"] == ff.POINTS_PASS
    assert any(pid == "p2" for pid, _ in game.drain_haptics())
    # Devolverlo funciona, pero no puntúa otra vez.
    b.facing = (-1, 0)
    _press(game, 2)
    assert a.bucket and game.contributions["p2"] == 0.0
    _press(game, 1)
    assert b.bucket and game.contributions["p1"] == ff.POINTS_PASS


@pytest.mark.parametrize("busy", ["bucket", "pet", "far", "stunned"])
def test_passing_fails_if_the_mate_cannot_take_it(busy):
    game = _game()
    a = _put(game, 1, 8, 8)
    b = _put(game, 2, 11 if busy == "far" else 9, 8)
    a.bucket = True
    if busy == "bucket":
        b.bucket = True
    elif busy == "pet":
        b.pet = 0
    elif busy == "stunned":
        b.stun = 1.0
    _press(game, 1)
    assert a.bucket


@pytest.mark.parametrize("load,factor", [
    ("none", 1.0), ("pet", ff.PET_SPEED_FACTOR), ("bucket", ff.BUCKET_SPEED_FACTOR),
])
def test_speed_depends_on_the_load(load, factor):
    game = _game(1)
    m = _put(game, 1, 8, 9)
    if load == "bucket":
        m.bucket = True
    elif load == "pet":
        m.pet = 0
        game.pets[0].state = "carried"
    x = m.x
    _move(game, 1, "right")
    _wait(game, 0.5)
    assert m.x - x == pytest.approx(ff.PLAYER_SPEED * factor * 0.5, rel=0.02)


def test_facing_follows_the_last_direction():
    game = _game()
    _move(game, 1, "up")
    _move(game, 1, "none")
    assert game.firemen["p1"].facing == (0, -1)


def test_walking_slightly_off_center_slips_through_a_door():
    game = _game(1)
    m = _put(game, 1, 4, 5)
    m.y += 13
    _move(game, 1, "right")
    _wait(game, 0.6)
    assert ff.cell_of(m.x, m.y)[0] > 5


# ----------------------------------------------------------------------- quemarse

def test_burning_pushes_back_stuns_and_drops_the_bucket():
    game = _game()
    m = _put(game, 1, 8, 8)
    m.bucket = True
    game.fire.ignite(9, 8, 2)
    _move(game, 1, "right")
    _wait(game, 0.3)
    assert m.stun > 0 and not m.bucket
    assert ff.cell_of(m.x, m.y) == (8, 8)
    assert ("p1", "bump") in game.drain_sounds()
    assert ("p1", ff.BURN_HAPTIC) in game.drain_haptics()
    x = m.x
    _wait(game, 0.3)
    assert m.x == x  # aturdido
    _press(game, 1)
    assert m.fill == 0.0


def test_burning_leaves_the_pet_in_that_cell():
    game = _game()
    m = _put(game, 1, 8, 8)
    m.pet = 0
    game.pets[0].state = "carried"
    game.fire.ignite(8, 8, 2)
    _wait(game, DT)
    assert m.pet is None and game.pets[0].state == "home"
    assert ff.cell_of(game.pets[0].x, game.pets[0].y) == (8, 8)
    assert ff.cell_of(m.x, m.y) != (8, 8)


def test_level_one_fire_does_not_burn():
    game = _game()
    m = _put(game, 1, 8, 8)
    game.fire.ignite(8, 8, 1)
    _wait(game, DT)
    assert m.stun == 0.0


# ----------------------------------------------------------------------- mascotas

def test_pet_is_picked_dropped_and_rescued_at_the_ambulance():
    game = _game()
    col, row = ff.cell_of(game.pets[0].x, game.pets[0].y)
    m = _put(game, 1, col - 1, row)
    _press(game, 1, "b")
    assert m.pet == 0 and game.pets[0].state == "carried"
    _press(game, 1, "b")
    assert m.pet is None and game.pets[0].state == "home"
    _press(game, 1, "b")
    m.x, m.y = ff.cell_center(2, 6)
    _wait(game, DT)
    assert game.pets[0].state == "rescued" and m.pet is None and game.rescued == 1
    assert game.contributions["p1"] == ff.POINTS_RESCUE
    assert ("p1", "hit") in game.drain_sounds()


def test_no_pet_with_a_bucket_in_hand():
    game = _game()
    col, row = ff.cell_of(game.pets[0].x, game.pets[0].y)
    m = _put(game, 1, col - 1, row)
    m.bucket = True
    _press(game, 1, "b")
    assert m.pet is None


def test_pet_blinks_and_flees_when_fire_reaches_it():
    game = _game()
    pet = game.pets[0]
    col, row = ff.cell_of(pet.x, pet.y)
    assert not game.pet_in_danger(pet)
    game.fire.ignite(col - 1, row, 2)
    assert game.pet_in_danger(pet)
    game.fire.ignite(col, row, 3)
    _wait(game, DT)
    assert pet.state == "fled" and game.rescued == 0


# ------------------------------------------------------------------ fin y puntos

def _extinguish(game) -> None:
    for cell in game.fire.burning_cells():
        game.fire.level[cell] = 0


@pytest.mark.parametrize("burnt,rescued,stars", [(0, 3, 3), (60, 3, 2), (0, 2, 1)])
def test_victory_and_stars(burnt, rescued, stars):
    game = _game()
    for i, pet in enumerate(game.pets):
        pet.state = "rescued" if i < rescued else "fled"
    game.fire.burnt.update(game.fire.flammable[:burnt])
    _extinguish(game)
    _wait(game, DT)
    assert game.celebration > 0 and not game.is_finished()
    _wait(game, ff.CELEBRATION_TIME + 0.1)
    assert game.is_finished()
    result = game.get_team_result()
    assert result.success and result.stars == stars
    assert result.headline == "¡Fuego apagado!"
    intact = 1 - burnt / len(game.fire.flammable)
    assert result.progress == pytest.approx(0.6 * rescued / 3 + 0.4 * intact)
    assert result.details == [
        f"Mascotas rescatadas: {rescued}/3", f"Casa salvada: {round(intact * 100)} %",
    ]


def test_no_victory_while_pets_are_left():
    game = _game()
    _extinguish(game)
    _wait(game, 1.0)
    assert game.celebration == 0 and not game.is_finished()


def test_a_house_that_burnt_out_on_its_own_is_not_a_victory():
    game = _game()
    for pet in game.pets:
        pet.state = "fled"
    game.fire.burnt.update(game.fire.flammable[: int(len(game.fire.flammable) * 0.7)])
    _extinguish(game)
    _wait(game, ff.CELEBRATION_TIME + 0.2)
    result = game.get_team_result()
    assert game.is_finished() and not result.success and result.stars == 0
    assert result.headline == "¡La casa se ha quemado!"


def test_time_limit():
    game = _game()
    game.pets[0].state = "rescued"
    game.elapsed = ff.TIME_LIMIT - DT / 2
    _wait(game, DT)
    assert game.is_finished()
    result = game.get_team_result()
    assert not result.success and result.stars == 0
    assert result.progress == pytest.approx(0.2 + 0.4 * game.fire.intact_fraction())
    assert result.headline == "¡La casa se ha quemado!"
    _extinguish(game)
    assert game.get_team_result().headline == "¡Se acabó el tiempo!"


def test_scores_base_for_all_extras_by_contribution_and_zero_if_gone():
    game = _game(5)
    game.contributions.update({"p1": 12.0, "p2": 7.0, "p3": 3.0, "p4": 0.0, "p5": 20.0})
    game.disconnect_player("p5")
    for pet in game.pets:
        pet.state = "rescued"
    _extinguish(game)
    _wait(game, ff.CELEBRATION_TIME + 0.2)
    scores = {s.player.id: s.round_score for s in game.get_scores()}
    assert scores == {"p1": 100, "p2": 95, "p3": 90, "p4": 80, "p5": 0}


# ------------------------------------------------------------------- disposición

@pytest.mark.parametrize("house", ff.MAPS, ids=lambda h: h.name)
def test_maps_are_well_formed_and_reachable_from_the_hydrants(house):
    assert len(house.rows) == ff.ROWS and all(len(r) == ff.COLS for r in house.rows)
    hydrants = house.cells(ff.HYDRANT)
    assert 1 <= len(hydrants) <= 2 and house.cells(ff.AMBULANCE_REAR)
    assert len(house.pet_spots) >= 5
    for start in hydrants:
        seen, queue = {start}, deque([start])
        while queue:
            c, r = queue.popleft()
            for n in ((c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)):
                if n not in seen and not house.solid(*n):
                    seen.add(n)
                    queue.append(n)
        assert set(house.pet_spots) <= seen
        assert set(house.cells(ff.AMBULANCE_REAR)) <= seen
        assert all(not house.solid(*spot) for spot in house.pet_spots)


@pytest.mark.parametrize("house", ff.MAPS, ids=lambda h: h.name)
@pytest.mark.parametrize("pets,foci", [(3, 2), (5, 3)])
def test_foci_keep_their_distance(house, pets, foci):
    for seed in range(300):
        rng = random.Random(seed)
        spots = rng.sample(house.pet_spots, pets)
        cells = ff.pick_foci(house, spots, foci, rng)
        assert len(cells) == foci
        for i, cell in enumerate(cells):
            assert house.tile(*cell) in ff.FLAMMABLE
            assert all(math.dist(cell, h) >= ff.FOCUS_FROM_HYDRANT for h in house.cells(ff.HYDRANT))
            assert all(math.dist(cell, p) >= ff.FOCUS_FROM_PET for p in spots)
            assert all(math.dist(cell, o) >= ff.FOCUS_APART for o in cells[i + 1:])


@pytest.mark.parametrize("players,pets,foci", [(2, 3, 2), (3, 3, 2), (4, 4, 3), (5, 4, 3), (8, 5, 3)])
def test_setup_scales_with_players(players, pets, foci):
    game = _game(players, ff.MAPS[0], fire=True)
    assert len(game.pets) == pets
    assert len(game.fire.burning_cells()) == foci
    assert {p.kind for p in game.pets} == {"cat", "dog"}


@pytest.mark.parametrize("players", [2, 8])
def test_an_unattended_fire_ruins_the_house(players):
    ruined = []
    for seed in range(6):
        game = ff.FirefightersMinigame(
            players=[_player(i) for i in range(1, players + 1)],
            sound_engine=SoundEngine(auto_init=False), rng=random.Random(seed),
        )
        while not game.is_finished():
            game.update(0.05)
        assert not game.won
        ruined.append(game.fire.intact_fraction())
    assert sum(ruined) / len(ruined) < 0.5


# ------------------------------------------------------------------ desconexiones

def test_disconnect_leaves_the_pet_and_loses_the_bucket():
    game = _game(3)
    a, b = _put(game, 1, 8, 8), _put(game, 2, 8, 10)
    a.pet = 0
    game.pets[0].state = "carried"
    b.bucket = True
    before = game.fire.scale
    game.disconnect_player("p1")
    game.disconnect_player("p2")
    game.disconnect_player("nadie")
    assert game.pets[0].state == "home" and ff.cell_of(game.pets[0].x, game.pets[0].y) == (8, 8)
    assert not b.bucket and not b.connected
    assert game.fire.scale == before and len(game.pets) == 3
    assert not game.handle_input(_player(1), "press", button="a")
    _wait(game, 1.0)
    assert not game.is_finished()
    game.disconnect_player("p3")
    assert game.is_finished()
    game.get_scores()


def test_resume_forgets_a_button_released_during_the_pause():
    game = _game()
    m = _put(game, 1, 2, 4)
    _press(game, 1)
    game.on_resume()
    _wait(game, 1.0)
    assert not m.a_held and not m.bucket


# ---------------------------------------------------------------- integración y dibujo

@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
@pytest.mark.parametrize("players", [2, 8])
def test_render(size, players):
    pygame.init()
    screen = pygame.Surface(size)
    for house in ff.MAPS:
        game = _game(players, house, fire=True)
        game.render(screen, [], 0.0)
        _wait(game, 4.0)
        a, b = _put(game, 1, 8, 6), _put(game, 2, 9, 6)
        a.bucket, b.pet = True, 0
        game.pets[0].state, game.pets[1].state, game.pets[2].state = "carried", "rescued", "fled"
        a.fill, a.stun = 0.3, 0.5
        game.fire.burnt.add(game.fire.flammable[0])
        game.fire.ignite(*game.fire.flammable[5], 3)
        game.fire.wet[game.fire.flammable[9]] = 1.0
        game.render(screen, [], 1.0)
        b.pet, a.stun = None, 0.0
        game.fire.ignite(9, 6)
        game.render(screen, [], 2.0)
        for pet in game.pets:
            pet.state = "rescued"
        _extinguish(game)
        _wait(game, DT)
        game.render(screen, [], 3.0)


def test_registered_and_results_screen_shows_the_team_banner():
    pygame.init()
    state = LobbyState()
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    state.set_input_listener(manager.handle_input)
    state.add_player("Ana"), state.add_player("Luis")
    manager.render(pygame.Surface((1280, 720)), state.snapshot(), 0.0)
    info = manager.minigame_manager.get_info("firefighters")
    assert info.cooperative
    manager.start_minigame(info, now=0.0)
    manager.start_game(now=0.0, players=state.snapshot())
    manager.active_game.elapsed = ff.TIME_LIMIT
    manager.update(1.0)
    assert manager.state == ScreenState.RESULTS
    assert manager.leaderboard_renderer.team_result.headline == "¡La casa se ha quemado!"
