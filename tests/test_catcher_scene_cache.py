"""
El recolector dibuja con una capa (fondo, leyenda, cielo y suelo de los carriles, tarjeta del marcador)
y con sprites en caché. Todo debe verse igual al píxel que dibujarlo a mano en cada fotograma
(`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import catcher as ct
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, seed: int = 1) -> ct.CatcherMinigame:
    pygame.init()
    return ct.CatcherMinigame(
        players=players or [_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False),
        rng=random.Random(seed),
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
    for basket in game.baskets.values():
        if rng.random() < 0.06:
            game.handle_input(basket.player, "direction_change",
                              direction=rng.choice(["left", "right", "left", "right", "none", "up"]))


def _fresh(game) -> None:
    game.init(game.players, game.screen_size)


def _bombs_on_everyone(game) -> None:
    """Una bomba sobre cada cesta recién caída: todas aturdidas, con su aviso de puntos."""
    game.rain = [ct.Drop(0.2, 0.5, ct.BOMB, ct.SPEED_START)]


# --- Partidas enteras ---------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n, seed=n)
    rng = random.Random(11)
    kinds, stunned_seen, popups = set(), 0, 0
    for frame in range(2800):
        _bot_step(game, rng)
        if frame == 1200 and n > 2:
            game.disconnect_player("p2")
        game.update(1 / 60)
        if frame % 7 == 0 or frame < 20:
            assert_same(game, now=frame / 60 + 0.02)
            kinds.update(d.kind for _, d in game.live_drops())
            stunned_seen += any(game.stunned(b) for b in game.baskets.values())
            popups += any(0 <= game.elapsed - b.popup_at < ct.POPUP_TIME for b in game.baskets.values())
        if game.is_finished():
            break
    assert_same(game, now=game.elapsed)
    assert kinds == {ct.FRUIT, ct.GOLDEN, ct.BOMB}
    assert stunned_seen and popups
    assert max(b.points for b in game.baskets.values()) != 0


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400), (200, 120), (60, 700), (1600, 720)])
@pytest.mark.parametrize("n", [1, 2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n)
    rng = random.Random(size[0] + n)
    for frame in range(500):
        _bot_step(game, rng)
        game.update(1 / 60)
        if frame % 25 == 0:
            assert_same(game, size, now=frame / 60)


@pytest.mark.parametrize("width", range(60, 1400, 37))
def test_every_width(width):
    game = _game(3)
    _bombs_on_everyone(game)
    for _ in range(90):
        game.update(1 / 60)
    assert_same(game, (width, 500), now=0.5)
    assert_same(game, (width, int(width * 9 / 16) + 1), now=3.5)


def test_stunned_baskets_at_the_lane_edges_with_popups():
    """La cesta aturdida tiembla y el aviso es ancho: pisan al carril vecino (y el original lo tapaba)."""
    for size in [(1280, 720), (1000, 560), (640, 360), (400, 225), (300, 170), (1920, 1080), (1700, 600)]:
        for n in (2, 4, 8):
            for edge in (0.19, 0.81, 0.5):
                game = _game(n)
                game.elapsed = 5.0
                for k, basket in enumerate(game.baskets.values()):
                    basket.x = edge
                    basket.stunned_until = 9.0
                    basket.popup = ("+3", "-2", "+1")[k % 3]
                for step in range(0, 70, 3):
                    game.elapsed = 5.0 + step / 100.0
                    for basket in game.baskets.values():
                        basket.popup_at = 5.0
                    assert_same(game, size, now=game.elapsed)


def test_random_stunned_and_popup_states_never_touch_the_next_lane():
    """
    En el original cada carril tapaba lo que el anterior sacaba por su lado; con la capa no hace falta
    porque no llega. Se comprueba con cestas en cualquier sitio, aturdidas o no, con aviso, en muchos anchos.
    """
    rnd = random.Random(3)
    for width in range(60, 1400, 13):
        for n in (2, 4, 8):
            for height in (int(width * 9 / 16), 300):
                game = _game(n)
                for basket in game.baskets.values():
                    basket.x = rnd.choice((0.19, 0.81, 0.5, rnd.uniform(0.19, 0.81)))
                    basket.stunned_until = 9.0 if rnd.random() < 0.7 else 0.0
                    basket.popup, basket.popup_at = rnd.choice(("+3", "-2", "+1")), 5.0
                game.elapsed = 5.0 + rnd.choice((0.0, 0.1, 0.2, 0.3, 0.42, 0.6, 0.69))
                assert_same(game, (width, height), now=game.elapsed)


def test_negative_and_positive_popups_in_the_same_frame():
    game = _game(4)
    game.rain = [ct.Drop(0.05, 0.5, ct.BOMB, 400.0), ct.Drop(0.05, 0.5, ct.GOLDEN, 400.0)]
    for _ in range(40):
        game.update(1 / 60)
    for basket in game.baskets.values():
        basket.popup_at = game.elapsed - 0.1
    baskets = list(game.baskets.values())
    baskets[0].popup = "+3"
    baskets[1].popup = "-2"
    baskets[2].popup = "+1"
    baskets[3].popup = "+3"
    assert_same(game, now=2.0)


def test_timer_in_its_two_colours_and_every_second():
    game = _game(4)
    for left in range(46):
        game.elapsed = max(0.0, ct.DURATION - left - 0.5)
        assert_same(game, now=left / 3.0)
        assert_same(game, (500, 281), now=left / 3.0)


def test_disconnected_player_has_a_grey_lane_and_the_cache_follows():
    game = _game(4)
    for _ in range(200):
        game.update(1 / 60)
    assert_same(game)
    game.disconnect_player("p3")
    assert_same(game)
    for _ in range(300):
        game.update(1 / 60)
    assert_same(game, now=3.5)
    game.handle_input(game.baskets["p3"].player, "direction_change", direction="left")  # vuelve
    assert game.baskets["p3"].connected
    assert_same(game)


# --- Clave de la capa: cada campo, por separado --------------------------------------------------------


def _scene_after(game, size):
    surface = pygame.Surface(size)
    game.render(surface, game.players, 1.0)
    return game._scene


def test_scene_is_reused_and_rebuilt_only_when_its_key_changes():
    game = _game(4)
    scene = _scene_after(game, (1280, 720))
    assert _scene_after(game, (1280, 720)) is scene
    for _ in range(100):
        game.update(1 / 60)
    assert _scene_after(game, (1280, 720)) is scene  # la partida avanza: la capa no
    assert _scene_after(game, (640, 360)) is not scene
    scene = _scene_after(game, (640, 360))
    game.disconnect_player("p2")
    assert _scene_after(game, (640, 360)) is not scene


def test_key_size_changes_alone():
    game = _game(4)
    for size in [(1280, 720), (1281, 720), (1281, 721), (1282, 721)]:
        assert_same(game, size)
    for size in [(1000, 400), (1000, 401), (1001, 401)]:
        assert_same(game, size)


def test_key_connected_flags_change_alone():
    game = _game(4)
    assert_same(game)
    for pid in ("p1", "p4", "p2"):
        game.baskets[pid].connected = False  # un solo campo: sin tocar la partida
        assert_same(game)
    game.baskets["p4"].connected = True
    assert_same(game)


def test_key_player_count_changes_alone():
    game = _game(4)
    assert_same(game)
    game.players = game.players[:3]  # el reparto de carriles usa len(players)
    assert_same(game)
    game.players = [_player(i) for i in range(1, 5)]
    assert_same(game)


def test_restart_after_init_still_matches():
    game = _game(4)
    for _ in range(300):
        game.update(1 / 60)
    assert_same(game)
    _fresh(game)
    assert_same(game, now=0.2)
    game.init([_player(i) for i in range(1, 6)], (1280, 720))
    assert_same(game, now=0.2)


def test_players_with_other_colours_shapes_and_names():
    for shape in PLAYER_SHAPES:
        players = [_player(i, color=COLORS[(i + 3) % 8], shape=shape, name=NAMES[i % 8]) for i in range(1, 5)]
        game = _game(players=players)
        for _ in range(120):
            game.update(1 / 60)
        assert_same(game)
        assert_same(game, (640, 360), now=3.5)


# --- Sprites y textos en caché: cada campo de la clave, por separado ------------------------------------


def test_avatar_key_blink_alone():
    game = _game(4)
    for now in (0.1, 3.5, 3.55, 0.2, 7.3, 7.1, 3.46, 3.44):  # dentro y fuera del parpadeo, y vuelta
        assert_same(game, now=now)
        assert_same(game, (640, 360), now=now)


def test_avatar_key_colour_alone():
    game = _game(4)
    assert_same(game)
    for color in ("#38B6FF", "#FF0000", "#00FF00", "#FF5964"):
        for player in game.players:
            player.color = color  # el mismo avatar de antes con otro color
        assert_same(game)


def test_avatar_key_shape_alone():
    game = _game(4)
    assert_same(game)
    for shape in PLAYER_SHAPES:
        for player in game.players:
            player.shape = shape
        assert_same(game)


def test_avatar_key_radius_alone_in_one_game():
    """Una misma partida pasa por muchos tamaños: el sprite de un radio no vale para otro."""
    game = _game(4)
    for width in range(900, 1100, 3):
        assert_same(game, (width, 720), now=width / 100.0)
    for width in list(range(1700, 2700, 41)) + [1280]:
        assert_same(game, (width, int(width * 9 / 16)), now=width / 100.0)


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_at_every_width(shape):
    """La estrella y la gota se dibujan a mano en los radios donde pygame trunca distinto."""
    players = [_player(i, shape=shape) for i in range(1, 5)]
    game = _game(players=players)
    for width in range(240, 2600, 11):
        assert_same(game, (width, int(width * 9 / 16)), now=1.0)


def test_text_key_size_and_text_alone():
    """Un jugador llamado «0» con 0 puntos: el mismo texto en dos tamaños distintos."""
    players = [_player(1, name="0"), _player(2, name="12"), _player(3, name="3"), _player(4, name="7 s")]
    game = _game(players=players)
    assert_same(game)
    for k, basket in enumerate(game.baskets.values()):
        basket.points = (0, 12, 3, 7)[k]
    assert_same(game)
    for basket in game.baskets.values():
        basket.points += 1
        assert_same(game)
    game.baskets["p1"].points = -2
    assert_same(game)


def test_text_cache_is_bounded():
    game = _game(2)
    surface = pygame.Surface((1280, 720))
    for points in range(600):
        game.baskets["p1"].points = points
        game.render(surface, game.players, 1.0)
    assert len(game._texts) <= 256
    assert_same(game)


# --- La capa de verdad es una sola copia --------------------------------------------------------------


def test_cached_frame_does_not_redraw_the_background(monkeypatch):
    game = _game(4)
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    calls = []
    real = ct._draw_neobrutalist_background
    monkeypatch.setattr(ct, "_draw_neobrutalist_background", lambda *a, **k: (calls.append(1), real(*a, **k)))
    game.render(surface, game.players, 1.0)
    assert not calls
    game.scene_cache_enabled = False
    game.render(surface, game.players, 1.0)
    assert calls


def test_tiny_screens_fall_back_to_drawing_by_hand():
    game = _game(8)
    surface = pygame.Surface((120, 70))
    game.render(surface, game.players, 1.0)  # los carriles se tocan: sin capa
    assert game._scene is None
    assert_same(game, (120, 70))
