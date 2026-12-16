"""La caché de la pantalla de selección no cambia ni un píxel respecto a dibujarla cada vez."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from src.minigames import MinigameManager
from src.screen_manager import HostScreenManager
from src.screens import GameSelectRenderer, MinigameInfo
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

# Los avatares parpadean cuando t % 3.6 > 3.45: T0 queda fuera de esa ventana y BLINK dentro.
T0 = 3.6 * 280 + 0.1
BLINK = T0 + 3.4
assert T0 % 3.6 < 3.45 and BLINK % 3.6 > 3.45


def _games() -> list[MinigameInfo]:
    return HostScreenManager("http://x").minigame_manager.get_registered()


def _players(n: int) -> list[Player]:
    return [
        Player(
            id=f"p{i}", number=i,
            name=f"Jugador {i}" if i % 3 else f"NombreMuyLargo{i}",
            color=PLAYER_COLORS[(i - 1) % len(PLAYER_COLORS)],
            shape=PLAYER_SHAPES[(i - 1) % len(PLAYER_SHAPES)],
            connected_at=1.0, last_ping_at=0.0, is_capitan=(i == 1),
        )
        for i in range(1, n + 1)
    ]


def _renderer(cache: bool, games=None, played=()) -> GameSelectRenderer:
    renderer = GameSelectRenderer()
    renderer.scene_cache_enabled = cache
    renderer.set_games(games if games is not None else _games(), set(played))
    return renderer


def _frame(renderer, size, players, now) -> bytes:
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


def _same(plain, cached, size, players, now, label=""):
    assert _frame(cached, size, players, now) == _frame(plain, size, players, now), (size, now, label)


@pytest.mark.parametrize("size", [(1280, 720), (960, 540), (1920, 1080), (1366, 768)])
@pytest.mark.parametrize("count", [0, 1, 4, 8, 12])
def test_every_cursor_position_with_players(size, count):
    games = _games()
    plain, cached = _renderer(False, games), _renderer(True, games)
    players = _players(count)
    for index in range(len(games)):
        plain.selected_index = cached.selected_index = index
        for now in (T0, BLINK):
            _same(plain, cached, size, players, now, f"índice {index}")


@pytest.mark.parametrize("n_games", [1, 2, 3, 6, 7, 12, 13, 16, 17])
def test_grid_sizes(n_games):
    games = _games()[:n_games]
    plain, cached = _renderer(False, games), _renderer(True, games)
    for index in range(n_games):
        plain.selected_index = cached.selected_index = index
        _same(plain, cached, (1280, 720), _players(3), T0, f"{n_games} juegos, índice {index}")


def test_played_games_and_cooperative_tags():
    games = _games()
    assert any(g.cooperative for g in games)  # las etiquetas COOP entran en la prueba
    for played in ({games[0].id}, {g.id for g in games[:5]}, {g.id for g in games[:-1]}, {g.id for g in games}):
        plain, cached = _renderer(False, games, played), _renderer(True, games, played)
        for index in (0, 3, len(games) - 1):
            plain.selected_index = cached.selected_index = index
            _same(plain, cached, (1280, 720), _players(4), T0, str(len(played)))


def test_changes_invalidate_the_cache():
    games = _games()
    plain, cached = _renderer(False, games), _renderer(True, games)
    size = (1280, 720)
    players = _players(4)
    _same(plain, cached, size, players, T0)

    for direction in ("right", "right", "down", "left", "up", "up", "down"):  # el capitán navega
        assert plain.move(direction) == cached.move(direction)
        _same(plain, cached, size, players, T0 + 0.1, direction)

    players[1].name = "Renombrado"
    _same(plain, cached, size, players, T0 + 0.2, "nombre")
    players[1].color = "#123456"
    _same(plain, cached, size, players, T0 + 0.3, "color")
    players[1].shape = "star"
    _same(plain, cached, size, players, T0 + 0.4, "forma")
    _same(plain, cached, size, players + _players(6)[4:], T0 + 0.5, "entra gente")
    _same(plain, cached, size, players[:2], T0 + 0.6, "sale gente")
    _same(plain, cached, size, [], T0 + 0.7, "nadie")
    # La misma lista de jugadores en otro orden
    _same(plain, cached, size, list(reversed(players)), T0 + 0.8, "orden")

    # Se vuelve a abrir la selección después de jugar: set_games con otros jugados
    for r in (plain, cached):
        r.set_games(games, {games[0].id, games[1].id})
    _same(plain, cached, size, players, T0 + 0.9, "set_games con jugados")
    for r in (plain, cached):
        r.set_games(games[:5], set())
    _same(plain, cached, size, players, T0 + 1.0, "set_games con menos juegos")

    # Se edita un juego por dentro (título, instrucciones, cooperativo)
    edited = [MinigameInfo(g.id, g.title, g.subtitle, g.instructions, g.controls_hint, g.duration, g.cooperative) for g in games[:6]]
    for r in (plain, cached):
        r.set_games(edited, set())
    _same(plain, cached, size, players, T0 + 1.1, "base")
    edited[2].instructions = "Otras instrucciones bastante más largas para que ocupen dos líneas en el panel."
    for r in (plain, cached):
        r.selected_index = 2
    _same(plain, cached, size, players, T0 + 1.2, "instrucciones")
    edited[2].title = "Otro título"
    _same(plain, cached, size, players, T0 + 1.3, "título")
    edited[3].cooperative = not edited[3].cooperative
    _same(plain, cached, size, players, T0 + 1.4, "cooperativo")


def test_resolution_change_on_the_same_renderer():
    games = _games()
    plain, cached = _renderer(False, games), _renderer(True, games)
    players = _players(4)
    for size in [(1280, 720), (1280, 800), (1600, 720), (1280, 720), (960, 540), (1920, 1080), (1280, 720)]:
        for now in (T0, T0 + 0.1):
            _same(plain, cached, size, players, now)


def test_cache_is_reused_and_bounded():
    games = _games()
    renderer = _renderer(True, games)
    players = _players(4)
    size = (1280, 720)
    _frame(renderer, size, players, T0)
    first = next(iter(renderer._scene_cache.values()))
    for i in range(1, 40):  # 40 fotogramas sin cambios ni parpadeo
        _frame(renderer, size, players, T0 + i * 0.016)
    assert list(renderer._scene_cache.values()) == [first]
    for i in range(60):  # el capitán no deja de moverse
        renderer.move("right")
        _frame(renderer, size, players, T0 + 10 + i)
    assert len(renderer._scene_cache) <= 4


def test_each_change_alone_invalidates_the_cache():
    """Cada cambio por separado: así ningún otro campo de la clave lo tapa."""
    games = _games()
    plain, cached = _renderer(False, games), _renderer(True, games)
    size, players = (1280, 720), _players(3)
    for r in (plain, cached):
        r.selected_index = 4
    _same(plain, cached, size, players, T0, "base")

    # Solo cambian los juegos jugados (mismo cursor, mismos juegos).
    for played in ({games[7].id}, {games[7].id, games[9].id}, {games[4].id}, set()):
        for r in (plain, cached):
            r.played_ids = set(played)
        _same(plain, cached, size, players, T0 + 0.1, f"jugados {len(played)}")

    # Solo cambia el texto del juego seleccionado y luego el de uno que no lo está.
    edited = [MinigameInfo(g.id, g.title, g.subtitle, g.instructions, g.controls_hint, g.duration, g.cooperative) for g in games]
    for r in (plain, cached):
        r.set_games(edited, set())
        r.selected_index = 4
    _same(plain, cached, size, players, T0 + 0.2, "base editada")
    edited[4].instructions = "Instrucciones nuevas y distintas, lo bastante largas para ocupar un par de líneas."
    _same(plain, cached, size, players, T0 + 0.3, "instrucciones del seleccionado")
    edited[5].instructions = "Cambio en uno que no se ve"
    _same(plain, cached, size, players, T0 + 0.4, "instrucciones de otro")

    # Solo cambian los id (mismos títulos): la marca de «jugado» depende del id.
    a, b = edited[1], edited[2]
    for r in (plain, cached):
        r.played_ids = {a.id}
    _same(plain, cached, size, players, T0 + 0.5, "jugado a")
    a.id, b.id = b.id, a.id
    _same(plain, cached, size, players, T0 + 0.6, "ids intercambiados")
