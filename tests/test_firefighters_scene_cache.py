"""Los dibujos en caché de Bomberos no cambian ni un píxel respecto a dibujarlo todo."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import firefighters as ff
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

SIZES = [(1280, 720), (960, 540), (1920, 1080), (1000, 400), (640, 360), (320, 180)]
FULL = (1280, 720)


def _players(n: int) -> list[Player]:
    return [
        Player(
            id=f"p{i}", number=i, name=f"Jugador {i}",
            color=PLAYER_COLORS[(i - 1) % len(PLAYER_COLORS)],
            shape=PLAYER_SHAPES[(i - 1) % len(PLAYER_SHAPES)],
            connected_at=float(i), last_ping_at=0.0,
        )
        for i in range(1, n + 1)
    ]


def _game(cache: bool, n: int = 4, seed: int = 5) -> ff.FirefightersMinigame:
    game = ff.FirefightersMinigame(players=_players(n), sound_engine=SoundEngine(auto_init=False),
                                   rng=random.Random(seed))
    game.scene_cache_enabled = cache
    game.init(game.players, FULL)
    return game


def _pair(n: int = 4, seed: int = 5):
    return _game(False, n, seed), _game(True, n, seed)


def _frame(game, size, now=1.0) -> bytes:
    screen = pygame.display.get_surface()
    if screen.get_size() != size:
        screen = pygame.display.set_mode(size)
    screen.fill((1, 2, 3))
    game.render(screen, game.players, now)
    return pygame.image.tobytes(screen, "RGB")


def _same(plain, cached, size=FULL, label="", now=1.0):
    assert _frame(cached, size, now) == _frame(plain, size, now), (size, label)


def _both(plain, cached, change):
    for game in (plain, cached):
        change(game)


@pytest.fixture(autouse=True)
def _display():
    pygame.init()
    pygame.display.set_mode(FULL)
    yield
    pygame.quit()


def _drive(plain, cached, seconds, size=FULL, seed=1, step=0.05, every=4):
    """Juega lo mismo en las dos partidas y compara el dibujo cada `every` fotogramas."""
    dirs = ["up", "right", "down", "left", "none"]
    for frame in range(int(seconds / step)):
        for game in (plain, cached):
            for i, player in enumerate(game.players):
                if frame % 11 == 0:
                    game.handle_input(player, "direction", direction=dirs[(frame // 11 + i + seed) % 5])
                if frame % 23 == i:
                    game.handle_input(player, "press", button="a")
                if frame % 23 == i + 9:
                    game.handle_input(player, "release", button="a")
                if frame % 37 == i + 3:
                    game.handle_input(player, "press", button="b")
            game.update(step)
        if frame % every == 0:
            _same(plain, cached, size, f"fotograma {frame}", now=frame * step)
    return frame


@pytest.mark.parametrize("count", [2, 4, 8])
def test_a_whole_match_at_full_size(count):
    seed = count // 2
    plain, cached = _pair(count, seed)
    _drive(plain, cached, ff.TIME_LIMIT + ff.CELEBRATION_TIME + 1, seed=seed, step=0.1, every=3)
    assert plain.fire.burnt and cached.fire.burnt


@pytest.mark.parametrize("size", SIZES[1:])
def test_play_at_other_sizes(size):
    plain, cached = _pair(4, 2)
    _drive(plain, cached, 40.0, size, seed=7, step=0.1, every=3)


def test_every_map():
    for house in ff.MAPS:
        plain, cached = _pair(4)
        _both(plain, cached, lambda g: g.load_map(house))
        for size in (FULL, (640, 360)):
            _same(plain, cached, size, house.name)
        _drive(plain, cached, 20.0, seed=4, step=0.1, every=3)


# ---------------------------------------------------------------- partículas

def _particle(x, y, size, color=(120, 120, 126), age=0.0, life=1.0):
    return ff.Particle(x, y, 0.0, 0.0, life, size, color, age)


def _spray(seed: int, count: int) -> list[ff.Particle]:
    rnd = random.Random(seed)
    cx, cy = rnd.uniform(200, 1000), rnd.uniform(150, 600)
    return [
        _particle(cx + rnd.uniform(-60, 60), cy + rnd.uniform(-40, 40), rnd.uniform(3, 14),
                  (rnd.randint(0, 255), rnd.randint(0, 255), rnd.randint(0, 255)),
                  age=rnd.uniform(0, 0.999), life=1.0)
        for _ in range(count)
    ]


@pytest.mark.parametrize("size", SIZES)
def test_overlapping_particles_keep_their_order(size):
    """Los círculos que se solapan se sobrescriben en la capa y se mezclan una sola vez."""
    plain, cached = _pair(2)
    for seed in range(8):
        particles = _spray(seed, 12 + seed * 4)
        _both(plain, cached, lambda g: setattr(g, "particles", [ff.Particle(**vars(p)) for p in particles]))
        _same(plain, cached, size, f"nube {seed}")


def test_particles_apart_touching_and_far_from_each_other():
    plain, cached = _pair(2)
    cases = {
        "separadas": [_particle(300, 300, 6), _particle(500, 300, 6), _particle(700, 500, 9)],
        # En contacto justo por la caja o a un píxel: no puede haber diferencias.
        "juntas": [_particle(300 + 12 * k, 300, 6, (200, 30 * k, 20), age=0.1 * k) for k in range(8)],
        "una dentro de otra": [_particle(400, 400, 12, (255, 0, 0)), _particle(402, 401, 4, (0, 255, 0), age=0.5),
                               _particle(404, 399, 20, (0, 0, 255), age=0.9)],
        "en cadena": [_particle(300 + 11 * k, 300 + 3 * k, 6, (250 - 10 * k, 10 * k, 90), age=0.05 * k)
                      for k in range(20)],
        "casi transparentes": [_particle(400, 400, 10, (255, 0, 0)),
                               _particle(405, 402, 10, (0, 255, 0), age=0.9999)],
    }
    for label, particles in cases.items():
        for size in (FULL, (640, 360)):
            _both(plain, cached, lambda g: setattr(g, "particles", [ff.Particle(**vars(p)) for p in particles]))
            _same(plain, cached, size, label)


def test_particles_at_and_beyond_the_screen_edges():
    plain, cached = _pair(2)
    edges = [_particle(x, y, 9) for x in (-30, -3, 0, 5, 1275, 1279, 1290) for y in (-20, 0, 360, 715, 735)]
    for size in (FULL, (640, 360)):
        _both(plain, cached, lambda g: setattr(g, "particles", [ff.Particle(**vars(p)) for p in edges]))
        _same(plain, cached, size, "bordes")
    # Fuera de la pantalla del todo: no se pinta nada.
    _both(plain, cached, lambda g: setattr(g, "particles", [_particle(-500, 300, 8), _particle(900, 5000, 8)]))
    _same(plain, cached, FULL, "fuera")


def test_particles_do_not_allocate_a_screen_sized_layer():
    cached = _game(True)
    cached.particles = _spray(1, 30)
    created = []
    real = pygame.Surface

    def spy(size, *args, **kwargs):
        created.append(tuple(size))
        return real(size, *args, **kwargs)

    screen = pygame.display.get_surface()
    pygame.Surface = spy
    try:
        cached._render_particles(screen, 1.0, lambda x, y: (int(x), int(y)))
    finally:
        pygame.Surface = real
    assert created and all(w < 400 and h < 300 for w, h in created)


# --------------------------------------------------------------------- suelo

def _set_cell(game, cell, burnt=False, level=0, wet=False):
    fire = game.fire
    fire.burnt.discard(cell)
    fire.wet.pop(cell, None)
    fire.level[cell] = level
    if burnt:
        fire.burnt.add(cell)
    if wet:
        fire.wet[cell] = 3.0


def _cells(game, n, seed=0):
    rnd = random.Random(seed)
    return rnd.sample(game.fire.flammable, n)


@pytest.mark.parametrize("size", SIZES)
def test_every_ground_state_in_isolation(size):
    plain, cached = _pair(2)
    for cell, state in zip(_cells(plain, 10), [
        dict(burnt=True), dict(level=1), dict(level=2), dict(level=3), dict(wet=True),
        dict(burnt=True, level=2), dict(burnt=True, wet=True), dict(level=1, wet=True),
        dict(burnt=True, level=3, wet=True), dict(),
    ]):
        _both(plain, cached, lambda g: _set_cell(g, cell, **state))
        _same(plain, cached, size, f"{cell} {state}")


@pytest.mark.parametrize("size", [FULL, (640, 360), (320, 180), (1920, 1080)])
def test_one_cell_changes_through_every_state_next_to_others(size):
    """Quemadas, ardiendo y mojadas contiguas: el orden de pintado de las vecinas importa."""
    plain, cached = _pair(2)
    cells = plain.fire.flammable
    block = [c for c in cells if 8 <= c[0] <= 12 and 3 <= c[1] <= 6]
    for i, cell in enumerate(block):
        _both(plain, cached, lambda g: _set_cell(g, cell, **[dict(burnt=True), dict(level=1), dict(wet=True)][i % 3]))
    _same(plain, cached, size, "bloque")
    middle = (10, 4) if (10, 4) in cells else block[len(block) // 2]
    for state in (dict(), dict(level=3), dict(burnt=True), dict(wet=True), dict(level=2), dict(), dict(wet=True)):
        _both(plain, cached, lambda g: _set_cell(g, middle, **state))
        _same(plain, cached, size, f"{middle} {state}")
    for cell in block:
        _both(plain, cached, lambda g: _set_cell(g, cell))
        _same(plain, cached, size, f"vaciada {cell}")


def test_each_ground_field_in_isolation():
    """Un solo dato cambia cada vez (quemada, nivel, mojada) y el dibujo tiene que seguirlo."""
    plain, cached = _pair(2)
    cell = plain.fire.flammable[len(plain.fire.flammable) // 2]
    _same(plain, cached, label="inicio")
    _both(plain, cached, lambda g: g.fire.wet.__setitem__(cell, 3.0))
    _same(plain, cached, label="solo mojada")
    _both(plain, cached, lambda g: g.fire.level.__setitem__(cell, 1))
    _same(plain, cached, label="mojada y nivel 1")
    _both(plain, cached, lambda g: g.fire.level.__setitem__(cell, 3))
    _same(plain, cached, label="nivel 3 (solo cambia el nivel)")
    _both(plain, cached, lambda g: g.fire.burnt.add(cell))
    _same(plain, cached, label="quemada (solo cambia burnt)")
    _both(plain, cached, lambda g: g.fire.level.__setitem__(cell, 0))
    _same(plain, cached, label="quemada y apagada")
    _both(plain, cached, lambda g: g.fire.burnt.discard(cell))
    _same(plain, cached, label="solo mojada otra vez")
    _both(plain, cached, lambda g: g.fire.wet.pop(cell))
    _same(plain, cached, label="vacía")


def test_ground_layer_is_reused_and_redrawn_only_on_change():
    cached = _game(True)
    screen = pygame.display.get_surface()
    cached.render(screen, cached.players, 0.0)
    layer = cached._ground
    for _ in range(3):
        cached.render(screen, cached.players, 0.0)
    assert cached._ground is layer
    cell = cached.fire.flammable[3]
    cached.fire.burnt.add(cell)
    cached.render(screen, cached.players, 0.0)
    assert cached._ground is layer and layer.codes[cell] == -1


def test_a_new_fire_or_house_resets_the_ground():
    plain, cached = _pair(4)
    _drive(plain, cached, 30.0, seed=2, step=0.1, every=10)
    assert plain.fire.burnt
    _both(plain, cached, lambda g: g.init(g.players, g.screen_size))
    _same(plain, cached, label="reiniciada")
    _drive(plain, cached, 10.0, seed=3, step=0.1, every=5)
    # Mismo nombre, otra casa: el dibujo de la casa y el suelo cambian con ella.
    other = ff.MAPS[1]
    _both(plain, cached, lambda g: g.load_map(other))
    _same(plain, cached, label="otra casa")


def test_same_scale_but_other_offset_redraws_the_hud_and_the_pets():
    """1280x900 y 1280x720 tienen la misma escala y distinto margen: todo se desplaza."""
    plain, cached = _pair(4)
    for size in (FULL, (1280, 900), (1600, 720), FULL, (1500, 800)):
        _same(plain, cached, size, "desplazado")


def test_restarting_the_same_house_forgets_the_burnt_cells():
    plain, cached = _pair(4)
    _both(plain, cached, lambda g: [_set_cell(g, c, burnt=True) for c in g.fire.flammable[::3]])
    _same(plain, cached, label="quemada")
    _both(plain, cached, lambda g: g.load_map(g.house))
    assert not cached.fire.burnt
    _same(plain, cached, label="la misma casa, otra partida")


def test_resolution_changes_between_frames():
    plain, cached = _pair(4)
    for size in (SIZES[0], SIZES[1], SIZES[0], SIZES[3], SIZES[2]):
        _drive(plain, cached, 3.0, size, seed=sum(size), step=0.1, every=5)


@pytest.mark.parametrize("size", [FULL, (1000, 720), (1280, 500), (1280, 900), (1600, 720)])
def test_changing_only_one_dimension(size):
    plain, cached = _pair(4)
    _same(plain, cached, FULL, "base")
    _both(plain, cached, lambda g: _set_cell(g, g.fire.flammable[5], burnt=True))
    _same(plain, cached, size, "otra medida")
    _same(plain, cached, FULL, "de vuelta")


# ----------------------------------------------------------------- marcador

def test_hud_follows_every_value_it_shows():
    plain, cached = _pair(4)
    _same(plain, cached, label="inicio")
    for elapsed in (0.0, 0.4, 59.6, 99.0, 99.99, 100.0, 100.01, 110.0, 119.5, 120.0):
        _both(plain, cached, lambda g: setattr(g, "elapsed", elapsed))
        _same(plain, cached, label=f"tiempo {elapsed}")
    for pet_index, state in ((0, "rescued"), (1, "fled"), (2, "carried"), (0, "home"), (1, "home")):
        _both(plain, cached, lambda g: setattr(g.pets[pet_index], "state", state))
        _same(plain, cached, label=f"mascota {pet_index} {state}")
    # Solo cambia la mascota (de gato a perro) sin que cambie el estado.
    _both(plain, cached, lambda g: setattr(g.pets[3], "kind", "cat" if g.pets[3].kind == "dog" else "dog"))
    _same(plain, cached, label="otra especie")
    for k in range(0, 40, 3):
        _both(plain, cached, lambda g: [_set_cell(g, c, level=1) for c in g.fire.flammable[:k]])
        _same(plain, cached, label=f"{k} celdas ardiendo")
    for k in range(0, 40, 4):
        _both(plain, cached, lambda g: [g.fire.burnt.add(c) for c in g.fire.flammable[40:40 + k]])
        _same(plain, cached, label=f"{k} quemadas")


def test_hud_with_a_different_house_name_and_pet_count():
    plain, cached = _pair(4)
    _same(plain, cached, label="antes")
    renamed = ff.HouseMap(name="Casa con un nombre bastante largo", rows=plain.house.rows,
                          pet_spots=plain.house.pet_spots)
    _both(plain, cached, lambda g: g.load_map(renamed))
    _same(plain, cached, label="otro nombre")
    for n in (2, 8):
        plain, cached = _pair(n)
        _same(plain, cached, label=f"{n} jugadores")


@pytest.mark.parametrize("size", SIZES)
def test_hud_at_every_size(size):
    plain, cached = _pair(4)
    _both(plain, cached, lambda g: setattr(g, "elapsed", 105.0))
    _both(plain, cached, lambda g: setattr(g.pets[0], "state", "fled"))
    _same(plain, cached, size, "marcador")


def test_the_banner_follows_the_result():
    plain, cached = _pair(4)
    for won in (True, False):
        _both(plain, cached, lambda g: (setattr(g, "celebration", 2.0), setattr(g, "won", won)))
        _same(plain, cached, label=f"banner {won}")
    _both(plain, cached, lambda g: setattr(g, "celebration", 0.0))
    _same(plain, cached, label="sin banner")


# ---------------------------------------------------------------- mascotas

def test_waiting_pets_follow_position_state_and_kind():
    plain, cached = _pair(4)
    pet_cells = [ff.cell_center(*spot) for spot in plain.house.pet_spots]
    for size in (FULL, (640, 360), (1920, 1080)):
        _same(plain, cached, size, "en casa")
        _both(plain, cached, lambda g: setattr(g.pets[0], "state", "carried"))
        _same(plain, cached, size, "una cogida")
        _both(plain, cached, lambda g: setattr(g.pets[0], "state", "home"))
        # Solo cambia la posición (de unas celdas a otras): mismo tipo y mismo estado.
        for dx, dy in ((0, 0), (1, 0), (0, 1), (0.5, 0.5), (-3.5, 2.2), (42, 0)):
            _both(plain, cached, lambda g: setattr(g.pets[1], "x", pet_cells[1][0] + dx))
            _both(plain, cached, lambda g: setattr(g.pets[1], "y", pet_cells[1][1] + dy))
            _same(plain, cached, size, f"posición {dx},{dy}")
        _both(plain, cached, lambda g: setattr(g.pets[2], "kind", "dog" if g.pets[2].kind == "cat" else "cat"))
        _same(plain, cached, size, "otra especie")


def test_a_pet_in_danger_blinks():
    plain, cached = _pair(4)
    pet = plain.pets[0]
    cell = ff.cell_of(pet.x, pet.y)
    _both(plain, cached, lambda g: _set_cell(g, cell, level=3))
    for clock in (0.0, 0.1, 0.25, 0.4, 0.5, 0.7):
        _both(plain, cached, lambda g: setattr(g, "_clock", clock))
        _same(plain, cached, label=f"reloj {clock}")


def test_names_and_state_of_the_firemen():
    plain, cached = _pair(4)
    for i, name in enumerate(("Ana", "Bartolomeo Esteban", "Z", "Mª José")):
        _both(plain, cached, lambda g: setattr(g.players[i], "name", name))
        _same(plain, cached, label=name)
    for stun, fill, bucket in ((1.0, 0.0, False), (0.0, 0.3, False), (0.0, 0.0, True), (0.5, 0.6, True)):
        def apply(g):
            m = g.firemen["p2"]
            m.stun, m.fill, m.bucket = stun, fill, bucket
            m.x, m.y = ff.cell_center(10, 4)
        _both(plain, cached, apply)
        _same(plain, cached, label=f"{stun} {fill} {bucket}", now=0.3)
    _both(plain, cached, lambda g: setattr(g.firemen["p1"], "pet", 0))
    _same(plain, cached, label="con mascota")


# ------------------------------------------------------------- cotas y reuso

def test_caches_are_bounded():
    cached = _game(True)
    screen = pygame.display.get_surface()
    for seconds in range(0, 120):
        cached.elapsed = float(seconds)
        for k in range(8):
            cached.fire.burnt.add(cached.fire.flammable[(seconds * 3 + k) % 100])
            cached.render(screen, cached.players, 0.0)
        assert len(cached._sprites) <= 96 and len(cached._texts) <= 128
    for i in range(300):
        cached._text(14, f"texto {i}")
    assert len(cached._texts) <= 128


def test_render_without_a_display():
    pygame.display.quit()
    plain, cached = _pair(3)
    _both(plain, cached, lambda g: setattr(g, "particles", _spray(2, 20)))
    _both(plain, cached, lambda g: _set_cell(g, g.fire.flammable[2], burnt=True))
    a, b = pygame.Surface(FULL), pygame.Surface(FULL)
    plain.render(a, plain.players, 0.0)
    cached.render(b, cached.players, 0.0)
    assert pygame.image.tobytes(a, "RGB") == pygame.image.tobytes(b, "RGB")
