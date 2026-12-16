"""La caché de escena del lobby no cambia ni un píxel respecto a dibujarlo todo cada vez."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from src.audio import SoundEngine
from src.host_ui import LobbyRenderer
from src.network import NetworkInfo
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

# Los jugadores se conectaron mucho antes: lobby estable. Los avatares parpadean cuando
# t % 3.6 > 3.45: T0 queda fuera de esa ventana y BLINK_1/BLINK_2 dentro.
T0 = 3.6 * 280 + 0.1
BLINK_1, BLINK_2 = T0 + 3.4, T0 + 3.45
assert T0 % 3.6 < 3.45 and BLINK_1 % 3.6 > 3.45 and BLINK_2 % 3.6 > 3.45


def _players(n: int, captain: bool = True, connected_at: float = 1.0) -> list[Player]:
    return [
        Player(
            id=f"p{i}",
            number=i,
            name=f"Jugador con nombre largo {i}" if i % 5 == 0 else f"Jugador {i}",
            color=PLAYER_COLORS[(i - 1) % len(PLAYER_COLORS)],
            shape=PLAYER_SHAPES[(i - 1) % len(PLAYER_SHAPES)],
            connected_at=connected_at,
            last_ping_at=0.0,
            is_capitan=captain and i == 1,
        )
        for i in range(1, n + 1)
    ]


def _renderer(cache: bool) -> LobbyRenderer:
    renderer = LobbyRenderer("http://192.168.1.10:8080", sound_engine=SoundEngine(auto_init=False))
    renderer.scene_cache_enabled = cache
    return renderer


def _frame(renderer: LobbyRenderer, size, players, now) -> bytes:
    screen = pygame.display.get_surface()
    if screen.get_size() != size:
        screen = pygame.display.set_mode(size)
    screen.fill((1, 2, 3))
    renderer.render(screen, players, now)
    return pygame.image.tobytes(screen, "RGB")


@pytest.fixture(autouse=True)
def _display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    yield
    pygame.quit()


SIZES = [(1280, 720), (960, 540), (1920, 1080), (1366, 768)]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [0, 1, 2, 4, 8, 12])
def test_steady_lobby_is_pixel_identical(size, count):
    plain, cached = _renderer(False), _renderer(True)
    players = _players(count)
    # Varios instantes: pulso del botón, parpadeo (t % 3.6 > 3.45) y vuelta al reposo.
    for now in (T0, T0 + 0.05, T0 + 0.9, T0 + 1.3, BLINK_1, BLINK_2, T0 + 3.55, T0 + 3.7, T0 + 7.0, T0 + 7.5):
        assert _frame(cached, size, players, now) == _frame(plain, size, players, now), (size, count, now)


@pytest.mark.parametrize(
    "network",
    [
        None,
        NetworkInfo("cable"),
        NetworkInfo("wlan", "MiWiFi"),
        NetworkInfo("adhoc", "famigame_wifi"),
        NetworkInfo("wlan", "UnaRedConUnNombreMuyLargoDeTreintaYDosCar"),
        NetworkInfo("none"),
    ],
)
def test_network_modes(network):
    plain, cached = _renderer(False), _renderer(True)
    plain.network = cached.network = network
    players = _players(3)
    for now in (T0, BLINK_1, BLINK_2):
        assert _frame(cached, (1280, 720), players, now) == _frame(plain, (1280, 720), players, now)


def test_changes_invalidate_the_cache():
    plain, cached = _renderer(False), _renderer(True)
    size = (1280, 720)

    def both(players, now):
        assert _frame(cached, size, players, now) == _frame(plain, size, players, now)

    players = _players(4)
    both(players, T0)
    for r in (plain, cached):
        r.sound_enabled = False  # con el botón de inicio seleccionado: el de sonido va en la caché
    both(players, T0 + 0.05)
    for r in (plain, cached):
        r.sound_enabled = True
    both(players, T0 + 0.07)
    for r in (plain, cached):
        r.selected_menu_index = 1
    both(players, T0 + 0.1)
    for r in (plain, cached):
        r.sound_enabled = False
    both(players, T0 + 0.2)
    for r in (plain, cached):
        r.selected_menu_index = 0
    both(players, T0 + 0.25)
    for r in (plain, cached):
        r.set_url("http://10.42.0.1:8080")
    both(players, T0 + 0.3)
    for r in (plain, cached):
        r.network = NetworkInfo("wlan", "Otra")
    both(players, T0 + 0.4)

    players[1].name = "Renombrado"
    both(players, T0 + 0.5)
    players[1].color = "#123456"
    both(players, T0 + 0.6)
    players[1].shape = "star"
    both(players, T0 + 0.7)
    players[2].is_capitan = True
    both(players, T0 + 0.8)
    players[0].is_capitan = False
    both(players, T0 + 0.9)
    players[1].number = 9
    both(players, T0 + 1.0)
    both(players + _players(6)[4:], T0 + 1.1)  # entra gente
    both(players[:2], T0 + 1.2)  # sale gente
    both([], T0 + 1.3)
    both(_players(2, captain=False), T0 + 1.4)


def _animation_frames(mutate, times):
    plain, cached = _renderer(False), _renderer(True)
    size = (1280, 720)
    players = _players(4)
    for now in (T0, T0 + 1.0):  # primero en reposo: la caché ya existe
        assert _frame(cached, size, players, now) == _frame(plain, size, players, now)
    mutate(players)
    for dt in times:
        assert _frame(cached, size, players, T0 + dt) == _frame(plain, size, players, T0 + dt), dt


def test_join_animation_falls_back_to_full_drawing():
    def join(players):
        players.append(_players(5, connected_at=T0 + 2.0)[4])  # entra un jugador (0,5 s)

    _animation_frames(join, (2.0, 2.1, 2.25, 2.4, 2.49, 2.5, 2.6, 3.0))


def test_ping_animation_falls_back_to_full_drawing():
    def ping(players):
        players[1].last_ping_at = T0 + 2.0  # un jugador saluda (1,2 s)

    _animation_frames(ping, (2.0, 2.1, 2.3, 2.6, 3.0, 3.19, 3.2, 3.3, 4.0))


def test_overlays_on_top_of_the_cached_scene():
    plain, cached = _renderer(False), _renderer(True)
    size = (1280, 720)
    players = _players(4)
    for now in (T0, T0 + 0.1):
        assert _frame(cached, size, players, now) == _frame(plain, size, players, now)
    for r in (plain, cached):
        r.is_launching = True
        r.launch_started_at = T0
    assert _frame(cached, size, players, T0 + 0.2) == _frame(plain, size, players, T0 + 0.2)
    for r in (plain, cached):
        r.cancel_launch()
        r.trigger_warning("Se necesitan al menos 2 jugadores", duration=3.0, now=T0 + 0.3)
    for now in (T0 + 0.3, T0 + 1.0, T0 + 4.0):  # el aviso caduca
        assert _frame(cached, size, players, now) == _frame(plain, size, players, now)


def test_cache_is_reused_and_bounded():
    renderer = _renderer(True)
    players = _players(4)
    size = (1280, 720)
    _frame(renderer, size, players, T0)
    first = renderer._scene
    for i in range(1, 30):  # 30 fotogramas sin parpadeo ni cambios
        _frame(renderer, size, players, T0 + i * 0.016)
    assert renderer._scene is first
    for i in range(200):  # cambian los jugadores constantemente
        _frame(renderer, size, _players(1 + i % 12), T0 + 10 + i)
    assert len(renderer._scene_cache) <= 3


def test_resolution_change_on_the_same_renderer():
    """Misma escala con otra forma de pantalla (1280x720 y 1280x800 → escala 1.0) y viceversa."""
    plain, cached = _renderer(False), _renderer(True)
    players = _players(4)
    for size in [(1280, 720), (1280, 800), (1600, 720), (1280, 720), (960, 540), (1920, 1080), (1280, 720)]:
        for now in (T0, T0 + 0.1):
            assert _frame(cached, size, players, now) == _frame(plain, size, players, now), size
