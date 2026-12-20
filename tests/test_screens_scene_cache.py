"""Las cachés de intro, cuenta atrás, resultados y podio no cambian ni un píxel."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

import src.screens as screens
from src.minigames.coop import TeamResult
from src.screens import (
    CountdownRenderer,
    IntroRenderer,
    LeaderboardRenderer,
    MinigameInfo,
    PlayerScore,
    PodiumRenderer,
)
from src.state import PLAYER_COLORS, PLAYER_SHAPES, Player

SIZES = [
    (1280, 720), (1920, 1080), (960, 540), (800, 600), (640, 360), (1024, 768),
    (1600, 600), (400, 300), (1280, 900),
    # Escalas diminutas y formatos raros: aquí fallan las comprobaciones de solape.
    (320, 200), (240, 180), (160, 120), (2000, 300), (1280, 200), (700, 240),
]
# Cambios de tamaño en un solo eje: cada campo de la clave por separado.
RESIZES = [(1280, 720), (1600, 720), (1280, 720), (1280, 900), (1280, 720)]
# Los avatares parpadean cuando t % 3.6 > 3.45.
TIMES = [0.0, 0.37, 1.1, 2.9, 3.6 * 7 + 3.5, 12.345]


@pytest.fixture(autouse=True)
def _display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    screens._BACKGROUND_CACHE.clear()
    yield
    pygame.quit()


def _players(n: int, ping_at: dict[int, float] | None = None) -> list[Player]:
    players = [
        Player(
            id=f"p{i}", number=i,
            name=f"Jugador {i}" if i % 3 else f"NombreMuyLargo{i}",
            color=PLAYER_COLORS[(i - 1) % len(PLAYER_COLORS)],
            shape=PLAYER_SHAPES[(i - 1) % len(PLAYER_SHAPES)],
            connected_at=1.0, last_ping_at=-100.0, is_capitan=(i == 1),
        )
        for i in range(1, n + 1)
    ]
    for index, at in (ping_at or {}).items():
        if index < len(players):
            players[index].last_ping_at = at
    return players


def _info(title="¡PULSA RÁPIDO!", subtitle="Reflejos y Velocidad", instructions=None,
          controls="Pulsa [A] repetidamente", duration=8.0) -> MinigameInfo:
    return MinigameInfo(
        id="x", title=title, subtitle=subtitle,
        instructions=instructions or "Pulsa [A] lo más rápido que puedas cuando veas la señal verde. " * 2,
        controls_hint=controls, duration=duration,
    )


def _screen(size):
    """Una superficie nueva cada vez: dos llamadas nunca comparten píxeles."""
    if pygame.display.get_surface().get_size() != size:
        pygame.display.set_mode(size)
    screen = pygame.Surface(size)
    screen.fill((1, 2, 3))
    return screen


def _bytes(screen) -> bytes:
    return pygame.image.tobytes(screen, "RGB")


# ---------- fondo compartido ----------

@pytest.mark.parametrize("size", SIZES)
def test_background_cached_equals_drawn(size):
    plain = pygame.Surface(size)
    screens._draw_neobrutalist_background_uncached(plain, *size)
    for _ in range(2):  # la segunda vez sale de la caché
        screen = _screen(size)
        screens._draw_neobrutalist_background(screen, *size)
        assert _bytes(screen) == _bytes(plain)


def test_background_two_sizes_do_not_mix():
    for size in RESIZES + [(960, 540), (1280, 720)]:
        plain = pygame.Surface(size)
        screens._draw_neobrutalist_background_uncached(plain, *size)
        screen = _screen(size)
        screens._draw_neobrutalist_background(screen, *size)
        assert _bytes(screen) == _bytes(plain)


def test_background_cache_is_bounded():
    for i in range(10):
        screens._neobrutalist_background(100 + i, 60)
    assert len(screens._BACKGROUND_CACHE) <= screens._BACKGROUND_CACHE_MAX


# ---------- intro ----------

def _intro(cache, info):
    renderer = IntroRenderer(info)
    renderer.scene_cache_enabled = cache
    return renderer


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [0, 1, 4, 8])
def test_intro_equals_uncached(size, count):
    plain, cached = _intro(False, _info()), _intro(True, _info())
    players = _players(count)
    for now in TIMES:
        for elapsed in (0.0, 0.01, 2.0, 7.99, 8.0, 20.0):
            a, b = _screen(size), _screen(size)
            plain.render(a, players, now, elapsed)
            cached.render(b, players, now, elapsed)
            assert _bytes(a) == _bytes(b), (size, now, elapsed)


def test_intro_cache_is_used_at_normal_size():
    cached = _intro(True, _info())
    cached.render(_screen((1280, 720)), [], 0.0, 1.0)
    assert [entry[0] is not None for entry in cached._scene_cache.values()] == [True]


@pytest.mark.parametrize("change", [
    {"title": "OTRO TÍTULO"}, {"subtitle": "Otro modo"}, {"instructions": "Texto distinto. " * 5},
    {"controls": "Mueve con el joystick"},
])
def test_intro_each_text_invalidates(change):
    cached = _intro(True, _info())
    plain = _intro(False, _info())
    cached.render(_screen((1280, 720)), [], 0.0, 1.0)  # llena la caché con el original
    new = _info(**change)
    cached.set_minigame(new)
    plain.set_minigame(new)
    a, b = _screen((1280, 720)), _screen((1280, 720))
    plain.render(a, [], 0.0, 1.0)
    cached.render(b, [], 0.0, 1.0)
    assert _bytes(a) == _bytes(b)


def test_intro_resolution_change_and_back():
    cached, plain = _intro(True, _info()), _intro(False, _info())
    for size in RESIZES + [(960, 540), (1280, 720)]:
        a, b = _screen(size), _screen(size)
        plain.render(a, [], 0.0, 1.0)
        cached.render(b, [], 0.0, 1.0)
        assert _bytes(a) == _bytes(b), size


def test_intro_without_minigame_and_cache_bound():
    cached = IntroRenderer()
    a = _screen((1280, 720))
    cached.render(a, [], 0.0)
    expected = pygame.Surface((1280, 720))
    screens._draw_neobrutalist_background_uncached(expected, 1280, 720)
    assert _bytes(a) == _bytes(expected)
    for i in range(6):
        cached.set_minigame(_info(title=f"T{i}"))
        cached.render(_screen((1280, 720)), [], 0.0, 1.0)
    assert len(cached._scene_cache) <= 2


# ---------- cuenta atrás ----------

@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [0, 1, 4, 8])
def test_countdown_equals_uncached(size, count):
    plain, cached = CountdownRenderer(), CountdownRenderer()
    plain.scene_cache_enabled = False
    players = _players(count)
    for now in TIMES:
        for remaining in (3.0, 2.9, 2.6, 2.0, 1.7, 1.0, 0.8, 0.0, -0.1, -0.3, -0.5, -2.0):
            a, b = _screen(size), _screen(size)
            plain.render(a, players, now, remaining)
            cached.render(b, players, now, remaining)
            assert _bytes(a) == _bytes(b), (size, now, remaining)


def test_countdown_resolution_change_and_back():
    plain, cached = CountdownRenderer(), CountdownRenderer()
    plain.scene_cache_enabled = False
    for size in RESIZES + [(960, 540), (1280, 720)]:
        a, b = _screen(size), _screen(size)
        plain.render(a, [], 0.5, 2.5)
        cached.render(b, [], 0.5, 2.5)
        assert _bytes(a) == _bytes(b), size
    assert len(cached._scene_cache) == 1


# ---------- resultados ----------

def _scores(players, totals, rounds=None) -> list[PlayerScore]:
    rounds = rounds or [10 * (i % 3) for i in range(len(players))]
    return [
        PlayerScore(player=p, round_score=rounds[i], total_score=totals[i])
        for i, p in enumerate(players)
    ]


def _board(cache, players, totals, rounds=None, final=False, team=None):
    renderer = LeaderboardRenderer()
    renderer.scene_cache_enabled = cache
    renderer.set_scores(_scores(players, totals, rounds), is_final=final, team_result=team)
    return renderer


TOTALS = [120, 80, 250, 0, 15, 90, 60, 30, 5, 44, 99, 7]


def _same_board(plain, cached, size, live, now):
    a, b = _screen(size), _screen(size)
    plain.render(a, live, now)
    cached.render(b, live, now)
    assert _bytes(a) == _bytes(b), (size, now)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [0, 1, 2, 4, 8, 10])
@pytest.mark.parametrize("final", [False, True])
def test_results_equals_uncached(size, count, final):
    players = _players(count)
    plain = _board(False, players, TOTALS[:count], final=final)
    cached = _board(True, players, TOTALS[:count], final=final)
    for now in TIMES:
        _same_board(plain, cached, size, players, now)


@pytest.mark.parametrize("size", [(1280, 720), (960, 540), (640, 360), (400, 300)])
@pytest.mark.parametrize("count", [2, 4, 8])
def test_results_with_greetings(size, count):
    base = _players(count)
    plain = _board(False, base, TOTALS[:count])
    cached = _board(True, base, TOTALS[:count])
    for now in (5.0, 5.2, 5.35, 5.6):
        live = _players(count, ping_at={0: now - 0.1, count - 1: now - 0.5, 1: now - 1.1})
        _same_board(plain, cached, size, live, now)
    # y vuelve a lo estático cuando el saludo termina
    _same_board(plain, cached, size, base, 9.0)


@pytest.mark.parametrize("success,stars", [(True, 3), (True, 1), (False, 0)])
@pytest.mark.parametrize("size", [(1280, 720), (960, 540), (1920, 1080), (640, 360)])
def test_results_team_banner(size, success, stars):
    players = _players(4)
    team = TeamResult(success=success, stars=stars, headline="¡LO HABÉIS CONSEGUIDO!",
                      details=["Tiempo 0:42", "Récord"])
    plain = _board(False, players, TOTALS[:4], team=team)
    cached = _board(True, players, TOTALS[:4], team=team)
    for now in (0.0, 1.3, 3.5 + 3.6 * 4):
        _same_board(plain, cached, size, players, now)


@pytest.mark.parametrize("what", ["name", "round", "total", "final", "team_stars", "team_success",
                                  "team_headline", "team_details", "hidden_score", "order"])
def test_results_each_field_invalidates(what):
    players = _players(10)
    totals = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    team = TeamResult(success=True, stars=2, headline="Equipo", details=["a"])
    cached = _board(True, players, totals, final=False, team=team)
    cached.render(_screen((1280, 720)), players, 0.0)

    players2 = _players(10)
    totals2, final, team2 = list(totals), False, TeamResult(True, 2, 0.0, "Equipo", ["a"])
    rounds = None
    if what == "name":
        players2[9].name = "Cambiado"
    elif what == "round":
        rounds = [10 * (i % 3) for i in range(10)]
        rounds[9] += 5
    elif what == "total":
        totals2[8] += 1
    elif what == "final":
        final = True
    elif what == "team_stars":
        team2.stars = 3
    elif what == "team_success":
        team2.success = False
    elif what == "team_headline":
        team2.headline = "Otro titular"
    elif what == "team_details":
        team2.details = ["a", "b"]
    elif what == "hidden_score":
        totals2[0] = 400  # 9º y 10º no se ven, pero cambian el máximo de las barras
        totals2[1] = 400
    elif what == "order":
        totals2[2], totals2[3] = totals2[3], totals2[2]
    cached.set_scores(_scores(players2, totals2, rounds), is_final=final, team_result=team2)
    plain = _board(False, players2, totals2, rounds, final=final, team=team2)
    _same_board(plain, cached, (1280, 720), players2, 0.0)


def test_results_cache_is_used_and_bounded():
    players = _players(8)
    cached = _board(True, players, TOTALS[:8])
    cached.render(_screen((1280, 720)), players, 0.0)
    assert [entry is not None for entry in cached._scene_cache.values()] == [True]
    for i in range(5):
        cached.set_scores(_scores(players, [t + i for t in TOTALS[:8]]))
        cached.render(_screen((1280, 720)), players, 0.0)
    assert len(cached._scene_cache) <= 2


def test_results_resolution_change_and_back():
    players = _players(4)
    plain, cached = _board(False, players, TOTALS[:4]), _board(True, players, TOTALS[:4])
    for size in RESIZES + [(960, 540), (1280, 720)]:
        _same_board(plain, cached, size, players, 0.2)


# ---------- podio ----------

def _podium(cache, players, totals):
    renderer = PodiumRenderer()
    renderer.scene_cache_enabled = cache
    renderer.set_standings(_scores(players, totals))
    return renderer


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("standing", [0, 1, 2, 3, 5])
@pytest.mark.parametrize("extra", [0, 3])
def test_podium_equals_uncached(size, standing, extra):
    standing_players = _players(standing)
    live = _players(standing + extra)
    plain = _podium(False, standing_players, TOTALS[:standing])
    cached = _podium(True, standing_players, TOTALS[:standing])
    # muchos tiempos: el confeti pasa por todas partes, también por encima de los pedestales
    for now in [t / 3.0 for t in range(0, 90)] if size == (1280, 720) else TIMES:
        a, b = _screen(size), _screen(size)
        plain.render(a, live, now)
        cached.render(b, live, now)
        assert _bytes(a) == _bytes(b), (size, standing, extra, now)


@pytest.mark.parametrize("size", [(1280, 720), (960, 540), (640, 360)])
@pytest.mark.parametrize("standing,extra", [(3, 5), (1, 2), (2, 0)])
def test_podium_with_greetings(size, standing, extra):
    standing_players = _players(standing)
    plain = _podium(False, standing_players, TOTALS[:standing])
    cached = _podium(True, standing_players, TOTALS[:standing])
    for now in (5.0, 5.2, 5.4, 5.8, 6.5):
        live = _players(standing + extra,
                        ping_at={0: now - 0.2, standing - 1: now - 0.7, standing + extra - 1: now - 0.4})
        a, b = _screen(size), _screen(size)
        plain.render(a, live, now)
        cached.render(b, live, now)
        assert _bytes(a) == _bytes(b), (size, now)


@pytest.mark.parametrize("what", ["name", "total", "winner", "count"])
def test_podium_each_field_invalidates(what):
    players = _players(3)
    cached = _podium(True, players, [100, 80, 60])
    cached.render(_screen((1280, 720)), players, 1.0)
    players2 = _players(3)
    totals = [100, 80, 60]
    if what == "name":
        players2[1].name = "Otro nombre"
    elif what == "total":
        totals[2] = 61
    elif what == "winner":
        totals = [70, 80, 60]
    elif what == "count":
        players2, totals = players2[:2], totals[:2]
    cached.set_standings(_scores(players2, totals))
    plain = _podium(False, players2, totals)
    a, b = _screen((1280, 720)), _screen((1280, 720))
    plain.render(a, players2, 1.0)
    cached.render(b, players2, 1.0)
    assert _bytes(a) == _bytes(b)


def test_podium_cache_is_used_and_bounded():
    players = _players(3)
    cached = _podium(True, players, [100, 80, 60])
    cached.render(_screen((1280, 720)), players, 1.0)
    assert [entry is not None for entry in cached._scene_cache.values()] == [True]
    for i in range(5):
        cached.set_standings(_scores(players, [100 + i, 80, 60]))
        cached.render(_screen((1280, 720)), players, 1.0)
    assert len(cached._scene_cache) <= 2


def test_podium_resolution_change_and_back():
    players = _players(3)
    plain, cached = _podium(False, players, [100, 80, 60]), _podium(True, players, [100, 80, 60])
    for size in RESIZES + [(960, 540), (1280, 720)]:
        a, b = _screen(size), _screen(size)
        plain.render(a, players, 2.0)
        cached.render(b, players, 2.0)
        assert _bytes(a) == _bytes(b), size
