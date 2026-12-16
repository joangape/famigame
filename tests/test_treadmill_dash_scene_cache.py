"""
La carrera en la cinta dibuja con capas y sprites en caché (fondo, tarjetas y meta, tiras de la cinta,
avatares, placas y temporizador). Todo debe verse igual al píxel que dibujarlo a mano en cada fotograma
(`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import treadmill_dash as td
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, size: tuple[int, int] = (1280, 720), players: list[Player] | None = None):
    pygame.init()
    random.seed(1234)
    game = td.TreadmillDashMinigame(
        players=players or [_player(i) for i in range(1, n + 1)],
        screen_size=size, sound_engine=SoundEngine(auto_init=False),
    )
    game.obstacles = []
    game.spawn_timer = -1000.0
    return game


def _shot(game, size: tuple[int, int], now: float, cached: bool) -> bytes:
    surface = pygame.Surface(size)
    surface.fill((1, 2, 3))  # lo que no se dibuja se nota
    game.scene_cache_enabled = cached
    try:
        game.render(surface, game.players, now)
    finally:
        game.scene_cache_enabled = True
    return pygame.image.tostring(surface, "RGB")


def assert_same(game, size: tuple[int, int] = (1280, 720), now: float = 1.0) -> None:
    """Dibuja con las cachés (la partida las conserva de la llamada anterior) y a mano, y compara."""
    cached = _shot(game, size, now, True)
    reference = _shot(game, size, now, False)
    assert cached == reference


def _bot_step(game, rng: random.Random) -> None:
    for runner in list(game.runners.values()):
        if rng.random() < 0.05:
            game.handle_input(runner.player, "press", button=rng.choice("ab"))


@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_whole_match_is_identical(n):
    game = _game(n)
    game.obstacles = [td.Obstacle(td.LOW, td.FIRST_OBSTACLE_X)]
    game.spawn_timer = 0.0
    rng = random.Random(7)
    size = (1280, 720)
    for frame in range(2800):
        _bot_step(game, rng)
        if frame == 900 and n > 1:
            game.disconnect_player("p2")
        game.update(1 / 60)
        if frame % 7 == 0 or frame < 30:
            assert_same(game, size, now=frame / 60 + 0.02)
        if game.is_finished():
            break
    assert_same(game, size, now=game.elapsed)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400)])
@pytest.mark.parametrize("n", [2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n, size)
    rng = random.Random(size[0] + n)
    for frame in range(150):
        _bot_step(game, rng)
        game.update(1 / 30)
        if frame % 11 == 0:
            game.spawn_obstacle(rng.choice((td.LOW, td.HIGH)), x=rng.uniform(-40, 1320))
            assert_same(game, size, now=frame / 30)


def test_every_belt_phase_with_integer_and_fractional_scales():
    for size in [(1280, 720), (1000, 600), (1920, 1080)]:
        game = _game(4, size)
        for step in range(150):
            game.elapsed = step * 0.0237
            assert_same(game, size, now=2.0)


def test_every_avatar_state_at_every_size():
    for size in [(1280, 720), (640, 360), (320, 180), (1920, 1080)]:
        for n in (2, 8):
            game = _game(n, size)
            for i, runner in enumerate(game.runners.values()):
                runner.duck_time = 0.3 if i % 2 else 0.0
                runner.stun_time = 0.4 if i % 3 == 0 else 0.0
                runner.jump_time = 0.2 if i % 4 == 1 else 0.0
            for now in (0.0, 1.0, 3.5, 3.58, 3.6, 3.44, 7.3, 10.9):
                game.elapsed = now / 3
                assert_same(game, size, now=now)


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_standing_ducking_blinking_and_disconnected(shape):
    for connected in (True, False):
        for ducking in (False, True):
            for now in (0.0, 3.5):
                game = _game(players=[_player(1, shape=shape), _player(2)])
                runner = game.runners["p1"]
                runner.connected = connected
                runner.duck_time = 0.3 if ducking else 0.0
                assert_same(game, now=now)


# --- Un solo campo de cada clave por vez (la partida conserva las cachés entre una y otra) ------------


def test_screen_size_width_and_height_in_isolation():
    game = _game(4)
    assert_same(game, (1280, 720))
    assert_same(game, (1280, 600))  # solo cambia la altura (la escala baja)
    assert_same(game, (1100, 600))
    assert_same(game, (1280, 720))
    assert_same(game, (1600, 720))  # solo cambia el ancho
    assert_same(game, (1280, 720))


def test_disconnect_changes_the_card_colour_only():
    game = _game(4)
    assert_same(game)
    game.runners["p3"].connected = False
    assert_same(game)
    game.runners["p3"].connected = True
    assert_same(game)


def test_runner_count_changes_the_lanes():
    game = _game(4)
    assert_same(game)
    game.init([_player(1), _player(2)], (1280, 720))
    assert_same(game)
    game.init([_player(n) for n in range(1, 9)], (1280, 720))
    assert_same(game)


def test_belt_strip_with_the_same_size_and_stripes_but_another_border():
    # 2 jugadores a 1280x636 y 4 a 1280x720: la cinta mide 1280x30 en ambos, con borde de 2 y de 3 px.
    game = _game(2)
    game.elapsed = 0.3
    assert_same(game, (1280, 636))
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    game.elapsed = 0.3
    assert_same(game, (1280, 720))
    game.init([_player(1), _player(2)], (1280, 636))
    game.elapsed = 0.3
    assert_same(game, (1280, 636))


def test_belt_strip_with_the_same_stripes_but_another_size():
    game = _game(4)
    game.elapsed = 0.3
    assert_same(game, (1280, 720))
    game.init([_player(n) for n in range(1, 4)], (1280, 720))  # carriles más altos
    game.elapsed = 0.3
    assert_same(game, (1280, 720))


def test_belt_stripes_only_change_with_time():
    game = _game(4)
    for elapsed in (0.0, 0.01, 0.02, 0.35, 0.36, 0.3529, 0.3530, 1.0, 1.0 + 60 / 170, 5.0, 5.0 + 1 / 170):
        game.elapsed = elapsed
        assert_same(game)


def test_avatar_fields_one_at_a_time():
    game = _game(players=[_player(1, color="#FF5964", shape="circle")])
    runner = game.runners["p1"]
    assert_same(game, now=1.0)
    game.players[0].color = "#38B6FF"  # solo el color
    assert_same(game, now=1.0)
    game.players[0].shape = "star"  # solo la forma
    assert_same(game, now=1.0)
    assert_same(game, now=3.5)  # solo el parpadeo
    assert_same(game, now=1.0)
    runner.duck_time = 0.4  # solo agacharse
    assert_same(game, now=1.0)
    runner.duck_time = 0.0
    assert_same(game, now=1.0)
    runner.connected = False  # solo la desconexión (otro color de avatar y de tarjeta)
    assert_same(game, now=1.0)
    runner.connected = True
    assert_same(game, (1280, 720), now=1.0)
    assert_same(game, (900, 720), now=1.0)  # solo el tamaño del avatar
    assert_same(game, (1280, 720), now=1.0)


def test_avatar_that_bounces_and_jumps_does_not_depend_on_the_cached_position():
    game = _game(4)
    for step in range(60):
        game.elapsed = step * 0.05
        for runner in game.runners.values():
            runner.jump_time = 0.75 * (step % 15) / 15
            runner.x = td.START_X + step * 17
        assert_same(game, now=step * 0.07)


def test_label_text_fields_one_at_a_time():
    game = _game(players=[_player(1, name="Ana"), _player(2, name="Luis")])
    assert_same(game)
    game.runners["p1"].x = td.START_X + 300  # solo el porcentaje
    assert_same(game)
    game.players[0].name = "Ana María Vázquez de la Cruz"  # solo el nombre (se recorta a 10)
    assert_same(game)
    game.players[0].name = "Ana María V"  # el recorte ya no cambia nada
    assert_same(game)
    game.players[0].number = 7  # solo el número
    assert_same(game)
    assert_same(game, (900, 720))  # solo el tamaño de la letra
    assert_same(game, (1280, 720))
    game.runners["p1"].x = td.FINISH_X
    assert_same(game)
    game.runners["p2"].x = td.START_X - 50  # porcentaje negativo (se limita a 0)
    assert_same(game)


def test_label_memo_is_per_runner():
    game = _game(4)
    for step in range(60):
        for i, runner in enumerate(game.runners.values()):
            runner.x = td.START_X + 20 * step + 3 * i
        assert_same(game)


def test_timer_fields_one_at_a_time():
    game = _game(4)
    for elapsed in (0.0, 0.5, 1.0, 1.0001, 2.5, 34.9, 35.0, 35.0001, 35.5, 40.0, 44.0, 44.99, 45.0, 60.0):
        game.elapsed = elapsed
        assert_same(game)
    game.elapsed = 10.0
    assert_same(game, (1280, 720))
    assert_same(game, (1000, 720))  # solo cambia la escala (y con ella el tamaño del cartel)
    assert_same(game, (1280, 720))
    game.elapsed = 36.0  # mismo texto, otro color: 9 s vs 10 s
    assert_same(game)
    game.elapsed = 35.0
    assert_same(game)


def test_label_font_size_and_padding_in_isolation():
    # Anchos de pantalla en los que, de dos en dos, solo cambia la letra o solo el margen de la placa
    # (int(8 * escala)). La placa es blanca como la tarjeta: solo se ve sobre una tarjeta de jugador
    # desconectado (crema) o sobre un obstáculo, así que el carril 1 está desconectado y hay vigas.
    for first, second in [((960, 1000), (1006, 1000)), ((458, 1000), (480, 1000))]:
        game = _game(4)
        game.runners["p1"].connected = False
        for x in (40.0, 90.0):
            game.obstacles.append(td.Obstacle(td.HIGH, x))
        for _ in range(2):
            assert_same(game, first)
            assert_same(game, second)


def test_timer_size_and_font_in_isolation():
    # Solo cambia el ancho del cartel (330 -> 331), solo el alto (331 -> 333) o solo la letra (669 -> 671).
    for first, second in [((330, 1000), (331, 1000)), ((331, 1000), (333, 1000)), ((669, 1000), (671, 1000))]:
        game = _game(4)
        game.elapsed = 12.0
        for _ in range(2):
            assert_same(game, first)
            assert_same(game, second)


def test_caches_are_reused_between_frames():
    game = _game(4)
    pygame.init()
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    assert sorted(game._labels) == ["p1", "p2", "p3", "p4"]  # una placa por jugador
    labels = {pid: memo[1] for pid, memo in game._labels.items()}
    timer, scene, strips, avatars = game._timer[1], game._scene, len(game._belt_strips), len(game._avatars)
    game.render(surface, game.players, 1.0)
    assert {pid: memo[1] for pid, memo in game._labels.items()} == labels
    assert game._timer[1] is timer and game._scene is scene
    assert (len(game._belt_strips), len(game._avatars)) == (strips, len(game._avatars)) == (1, 4)


def test_timer_that_does_not_fit_is_drawn_by_hand():
    game = _game(4, (200, 120))
    game.elapsed = 5.0
    assert_same(game, (200, 120))
    assert_same(game, (60, 700))


def test_obstacles_in_every_position_including_the_edges():
    game = _game(4)
    for kind in (td.LOW, td.HIGH):
        for x in (-50.0, -15.0, 0.0, 14.0, 15.0, 100.5, 640.0, 1264.0, 1280.0, 1295.0, 1310.0):
            game.obstacles = [td.Obstacle(kind, x)]
            assert_same(game)


def test_runner_at_the_finish_and_stunned_stars():
    game = _game(4)
    runner = game.runners["p1"]
    runner.x = td.FINISH_X
    runner.finished = True
    game.runners["p2"].stun_time = 0.7
    game.runners["p3"].stun_time = 0.7
    game.runners["p3"].duck_time = 0.2
    for now in (0.0, 0.5, 1.3, 3.5):
        assert_same(game, now=now)


def test_cache_is_bounded_in_long_matches():
    game = _game(4)
    rng = random.Random(3)
    for frame in range(2000):
        game.elapsed = frame * 0.017
        for runner in game.runners.values():
            runner.x = td.START_X + rng.uniform(0, td.FINISH_X - td.START_X)
        game.render(pygame.Surface((1280, 720)), game.players, frame * 0.017)
    assert len(game._belt_strips) <= 256
    assert len(game._avatars) <= 200
    assert len(game._labels) <= len(game.runners)


def test_sprites_are_converted_when_there_is_a_display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    try:
        game = _game(4)
        game.runners["p1"].duck_time = 0.3
        screen = pygame.display.get_surface()
        for elapsed in (0.0, 12.0, 38.0):
            game.elapsed = elapsed
            game.scene_cache_enabled = True
            game.render(screen, game.players, 3.5)
            cached = pygame.image.tostring(screen, "RGB")
            game.scene_cache_enabled = False
            game.render(screen, game.players, 3.5)
            assert cached == pygame.image.tostring(screen, "RGB")
    finally:
        pygame.display.quit()


def test_game_restart_does_not_leak_old_state():
    game = _game(4)
    game.elapsed = 20.0
    assert_same(game)
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    assert_same(game)
