"""
El fútbol dibuja con una capa (fondo y campo) y sprites en caché (anillos de chut, jugador con su
placa, marcador y plantillas). Todo debe verse igual al píxel que dibujarlo a mano en cada
fotograma (`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada
caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import football as fb
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, seed: int = 1) -> fb.FootballMinigame:
    pygame.init()
    random.seed(seed)
    return fb.FootballMinigame(
        players=players or [_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False),
    )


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
    for f in list(game.footballers.values()):
        if rng.random() < 0.06:
            game.handle_input(f.player, "direction_change", direction=rng.choice(list(fb.DIRECTION_VECTORS)))
        if rng.random() < 0.08:
            game.handle_input(f.player, "press", button="a")


def _force_goal(game, rng: random.Random, side: str | None = None) -> None:
    """Pone la pelota delante de una portería, lanzada hacia ella."""
    side = side or rng.choice([fb.LEFT, fb.RIGHT])
    game.ball.x = fb.FIELD.left + 40 if side == fb.LEFT else fb.FIELD.right - 40
    game.ball.y = fb.FIELD.centery + rng.uniform(-40, 40)
    game.ball.vx = -500.0 if side == fb.LEFT else 500.0
    game.ball.vy = 0.0


def _place(game, n: int, x: float, y: float) -> fb.Footballer:
    f = game.footballers[f"p{n}"]
    f.x, f.y, f.vx, f.vy = x, y, 0.0, 0.0
    return f


@pytest.mark.parametrize("n", [2, 3, 4, 8])
def test_whole_match_is_identical(n):
    game = _game(n, seed=n)
    rng = random.Random(7)
    seen = set()
    for frame in range(6000):
        _bot_step(game, rng)
        if frame == 700 and n > 2:
            game.disconnect_player("p2")
        if frame % 150 == 40 and game.celebration == 0.0:
            _force_goal(game, rng, [fb.LEFT, fb.RIGHT][(frame // 150) % 2])
        game.update(1 / 60)
        if max(game.goals.values()) >= 2:
            game.goals = {fb.LEFT: 0, fb.RIGHT: 1}  # que la partida dure
        if frame % 7 == 0 or frame < 30:
            assert_same(game, now=frame / 60 + 0.02)
            seen.add((game.celebration > 0.0, game.last_scorer))
        if game.is_finished():
            break
    assert_same(game, now=game.elapsed)
    assert (True, fb.LEFT) in seen and (True, fb.RIGHT) in seen and (False, None) in seen


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400), (200, 120), (60, 700)])
@pytest.mark.parametrize("n", [2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n)
    rng = random.Random(size[0] + n)
    for frame in range(200):
        _bot_step(game, rng)
        game.update(1 / 20)
        if frame == 90:
            _force_goal(game, rng)
        if frame % 10 == 0:
            assert_same(game, size, now=frame / 20)


def test_kick_ring_states_and_colours():
    game = _game(4)
    for i in range(1, 5):
        _place(game, i, 300.0 + 200 * i, 350.0)
    for flash, cooldown in [(0.0, 0.0), (0.1, 0.3), (0.0, 0.3), (0.1, 0.0)]:
        for f in game.footballers.values():
            f.kick_flash, f.kick_cooldown = flash, cooldown
        assert_same(game)
        assert_same(game, (900, 506))
    game.footballers["p1"].kick_flash = 0.1  # solo uno chuta
    assert_same(game)


def test_players_everywhere_even_where_sprites_do_not_fit():
    game = _game(4)
    spots = [(fb.FIELD.left + 24.0, fb.FIELD.top + 24.0), (fb.FIELD.right - 24.0, fb.FIELD.top + 24.0),
             (fb.FIELD.left + 24.0, fb.FIELD.bottom - 24.0), (fb.FIELD.right - 24.0, fb.FIELD.bottom - 24.0),
             (640.0, 156.0), (640.0, 668.0), (84.0, 400.0), (1196.0, 400.0)]
    for i in range(0, len(spots), 4):
        for k in range(4):
            _place(game, k + 1, *spots[i + k])
        assert_same(game)
        assert_same(game, (700, 400))
        assert_same(game, (1300, 720))


def test_ball_and_goal_net_states():
    game = _game(4)
    for bx, by in [(640, 420), (fb.FIELD.left - 20, 360), (fb.FIELD.right + 30, 380), (70, 150), (1215, 690),
                   (fb.FIELD.left + 13, fb.FIELD.centery - 95), (600.5, 400.5)]:
        game.ball.x, game.ball.y = float(bx), float(by)
        assert_same(game)


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_connected_and_blinking(shape):
    for connected in (True, False):
        for now in (0.0, 3.5, 3.44, 3.46, 3.6, 7.2):
            game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3), _player(4)])
            game.set_teams(["p1", "p3"], ["p2", "p4"])
            game.footballers["p1"].connected = connected
            game.footballers["p2"].connected = not connected
            assert_same(game, now=now)
            assert_same(game, (640, 360), now=now)


# --- Un solo campo de cada clave por vez (la partida conserva las cachés entre una y otra) ------------


def test_screen_size_width_and_height_in_isolation():
    game = _game(4)
    assert_same(game, (1280, 720))
    assert_same(game, (1280, 600))  # solo cambia la altura (la escala baja)
    assert_same(game, (1100, 600))
    assert_same(game, (1280, 720))
    assert_same(game, (1600, 720))  # solo cambia el ancho (la escala no)
    assert_same(game, (1280, 720))
    assert_same(game, (1280, 1000))  # solo cambia la altura sin cambiar la escala
    assert_same(game, (1280, 720))


def test_every_width_one_pixel_at_a_time():
    # La partida conserva las cachés de un ancho al siguiente: cualquier campo de una clave que
    # dependa de la escala y no esté en ella se nota en el primer ancho en que cambia.
    game = _game(8)
    for i in range(1, 9):
        _place(game, i, 140.0 + 130 * i, 250.0 + 40 * (i % 4))
    game.footballers["p1"].kick_flash = 0.1
    game.goals = {fb.LEFT: 1, fb.RIGHT: 2}
    for width in range(40, 1500, 3):
        assert_same(game, (width, int(width * 0.5625) + 1), now=1.0)
    for width in range(40, 700):
        assert_same(game, (width, int(width * 0.5625) + 1), now=3.5)


def test_widths_where_only_one_scaled_measure_changes():
    # Cada medida (el grosor del anillo, el radio de las esquinas del marcador, el borde...) es un
    # entero de la escala y cambia en su propio ancho, casi nunca a la vez que el tamaño del sprite:
    # se comprueba el ancho justo antes y el ancho en que cambia, subiendo y bajando.
    game = _game(8)
    for i in range(1, 9):
        _place(game, i, 140.0 + 130 * i, 250.0 + 40 * (i % 4))
    thresholds = sorted({-(-1280 * k // n) for n in (3, 4, 5, 8, 10, 12, 16, 24, 82) for k in range(1, int(2.2 * n))})
    for width in thresholds:
        for w in (width - 1, width):
            assert_same(game, (w, int(w * 0.5625) + 1))
    for width in reversed(thresholds):
        for w in (width, width - 1):
            assert_same(game, (w, int(w * 0.5625) + 1))


def test_every_width_with_the_goal_banner():
    game = _game(4)
    game.celebration, game.last_scorer = 1.5, fb.RIGHT
    for width in range(20, 1400):
        assert_same(game, (width, int(width * 0.5625) + 1))
    game.last_scorer = fb.LEFT
    for width in range(20, 400):
        assert_same(game, (width, int(width * 0.5625) + 1))


def test_every_height_with_a_wide_screen():
    game = _game(4)
    for height in range(30, 740, 3):
        assert_same(game, (1500, height))


def test_scoreboard_goals_and_texts_one_field_at_a_time():
    game = _game(4)
    assert_same(game)
    game.goals[fb.LEFT] = 1  # solo cambian los goles del equipo rojo
    assert_same(game)
    game.goals[fb.RIGHT] = 2
    assert_same(game)
    game.goals[fb.LEFT] = 10  # cifras de dos dígitos
    assert_same(game)
    game.goals[fb.LEFT], game.goals[fb.RIGHT] = 2, 1
    assert_same(game)
    assert_same(game, (900, 720))  # solo cambia el tamaño
    assert_same(game, (1280, 720))
    for team in (fb.LEFT, fb.RIGHT):
        game.celebration, game.last_scorer = 1.0, team  # solo cambia el equipo que marca
        assert_same(game)
    game.celebration = 0.0
    assert_same(game)


def test_player_body_fields_one_at_a_time():
    game = _game(players=[_player(1, color="#FF5964", shape="circle", name="Ana"), _player(2), _player(3),
                          _player(4)])
    game.set_teams(["p1", "p2"], ["p3", "p4"])
    assert_same(game, now=1.0)
    game.players[0].color = "#38B6FF"  # solo el color del avatar (el equipo no cambia)
    assert_same(game, now=1.0)
    game.players[0].shape = "star"  # solo la forma
    assert_same(game, now=1.0)
    assert_same(game, now=3.5)  # solo el parpadeo
    assert_same(game, now=1.0)
    game.players[0].name = "Ana María Vázquez"  # solo el nombre
    assert_same(game, now=1.0)
    game.players[0].name = "Ana María V"  # el recorte ya no cambia nada
    assert_same(game, now=1.0)
    game.players[0].name = "Ana Marí"  # otro recorte
    assert_same(game, now=1.0)
    game.footballers["p1"].team = fb.RIGHT  # solo el equipo
    assert_same(game, now=1.0)
    game.footballers["p1"].team = fb.LEFT
    assert_same(game, now=1.0)
    assert_same(game, (900, 720), now=1.0)  # solo el tamaño
    assert_same(game, (1280, 720), now=1.0)


def test_roster_avatar_fields_one_at_a_time():
    game = _game(players=[_player(1, color="#FF5964", shape="circle"), _player(2), _player(3), _player(4)])
    game.set_teams(["p1", "p2"], ["p3", "p4"])
    assert_same(game, now=1.0)
    game.players[0].color = "#38B6FF"
    assert_same(game, now=1.0)
    game.players[0].shape = "drop"
    assert_same(game, now=1.0)
    assert_same(game, now=3.5)
    game.footballers["p1"].connected = False  # gris
    assert_same(game, now=1.0)
    assert_same(game, now=3.5)
    game.footballers["p1"].connected = True
    assert_same(game, now=1.0)
    for width in (1280, 1000, 1280):
        assert_same(game, (width, 720))


def test_team_sizes_and_columns():
    for n in range(2, 9):
        game = _game(n)
        assert_same(game)
        assert_same(game, (800, 450))


def test_small_screens_where_the_scoreboard_and_roster_do_not_fit():
    for n in (2, 8):
        game = _game(n)
        for width in range(8, 120):
            for height in (int(width * 0.5625) + 1, width * 2, 30):
                assert_same(game, (width, height))


def test_names_that_overflow_the_plate():
    game = _game(players=[_player(1, name="WWWWWWWWWWWW"), _player(2, name="MMMMMMMMMM"), _player(3, name="i"),
                          _player(4, name="")])
    for size in [(1280, 720), (800, 450), (500, 300), (300, 200), (150, 90)]:
        assert_same(game, size)


def test_caches_are_reused_between_frames():
    game = _game(4)
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    scene, board = game._scene, game._board
    bodies, rings, roster, texts = dict(game._bodies), dict(game._rings), dict(game._roster), dict(game._texts)
    assert len(bodies) == 4 and len(roster) == 4
    game.render(surface, game.players, 1.0)
    assert game._scene is scene and game._board is board
    assert game._bodies == bodies and all(game._bodies[k][0] is v[0] for k, v in bodies.items())
    assert game._rings == rings and game._roster == roster and game._texts == texts
    game.goals[fb.LEFT] = 1
    game.render(surface, game.players, 1.0)
    assert game._board is board  # el marcador sin textos no cambia con los goles


def test_caches_are_bounded_in_long_matches():
    game = _game(8)
    rng = random.Random(3)
    surface = pygame.Surface((1280, 720))
    for frame in range(2400):
        for f in game.footballers.values():
            f.x, f.y = rng.uniform(90, 1190), rng.uniform(156, 668)
            f.kick_flash = rng.choice([0.0, 0.1])
            f.kick_cooldown = rng.choice([0.0, 0.2])
        game.goals = {fb.LEFT: rng.randint(0, 9), fb.RIGHT: rng.randint(0, 9)}
        game.celebration = rng.choice([0.0, 1.0])
        game.last_scorer = rng.choice([fb.LEFT, fb.RIGHT])
        game.render(surface, game.players, frame * 0.017)
    assert len(game._bodies) <= 64 and len(game._roster) <= 64
    assert len(game._rings) <= 32 and len(game._texts) <= 128


def test_body_sprite_holds_the_whole_drawing():
    # El lienzo se calcula a mano: debe contener todo lo que se dibuja, a todos los tamaños.
    pygame.init()
    game = _game(2)
    f = game.footballers["p1"]
    for width in range(30, 2600, 7):
        s = min(width / 1280.0, 1.0)
        radius = int(fb.PLAYER_RADIUS * s)
        for shape in PLAYER_SHAPES:
            f.player.shape, f.player.name = shape, "WWWWWWWWWWWW"
            sprite_size = game._draw_body(pygame.Surface((1, 1)), f, (0, 0), radius, s, 0.0)
            big = pygame.Surface((800, 800), pygame.SRCALPHA)
            game._draw_body(big, f, (400, 400), radius, s, 0.0)
            inner = sprite_size.move(400, 400)
            for rect in pygame.mask.from_surface(big, 0).get_bounding_rects():
                assert inner.contains(rect), (width, shape)


def test_stars_and_drops_at_radius_multiples_of_25_are_drawn_by_hand():
    # Con radio 25 o 50 los vértices caen a 1e-15 de un entero y pygame los trunca según la posición.
    for shape in ("star", "drop"):
        for size in (25, 50, 75, 100):
            assert not fb._avatar_translation_safe(shape, size)
    assert fb._avatar_translation_safe("star", 24) and fb._avatar_translation_safe("star", 26)
    for shape in ("circle", "square", "triangle", "diamond"):
        assert fb._avatar_translation_safe(shape, 25)


@pytest.mark.parametrize("shape", ["star", "drop"])
def test_stars_and_drops_at_those_sizes_in_the_whole_screen(shape):
    # Jugadores de radio 25 (escala 1,04 a 1,08) y avatares de la plantilla de radio 25 (escala 1,79 a 1,85).
    for width in (1334, 1350, 1388, 2290, 2320, 2370):
        game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3), _player(4)])
        for i in range(1, 5):
            _place(game, i, 300.0 + 150 * i, 350.0)
        assert_same(game, (width, int(width * 0.5625) + 1))
        assert_same(game, (width, int(width * 0.5625) + 1), now=3.5)


def test_sprites_are_converted_when_there_is_a_display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    try:
        game = _game(4)
        for i in range(1, 5):
            _place(game, i, 300.0 + 150 * i, 350.0)
        screen = pygame.display.get_surface()
        for celebration in (0.0, 1.0):
            game.celebration, game.last_scorer = celebration, fb.LEFT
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
    assert_same(game)
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    assert_same(game)
    game.init([_player(n) for n in range(1, 3)], (1280, 720))
    assert_same(game)
