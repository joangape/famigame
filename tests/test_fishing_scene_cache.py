"""
La pesca dibuja con una capa (fondo, leyenda y agua) y sprites en caché (tarjetas del marcador,
muelles y pescadores). Todo debe verse igual al píxel que dibujarlo a mano en cada fotograma
(`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import fishing as fs
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


class _Bites(random.Random):
    """Con `lucky`, el pez a tiro pica siempre: las partidas enteras llegan a recoger y pescar."""

    lucky = False

    def random(self) -> float:
        return 0.0 if self.lucky else super().random()


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, seed: int = 1) -> fs.FishingMinigame:
    pygame.init()
    return fs.FishingMinigame(
        players=players or [_player(i) for i in range(1, n + 1)], sound_engine=SoundEngine(auto_init=False),
        rng=_Bites(seed),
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
    for a in list(game.anglers.values()):
        p = a.player
        if rng.random() < 0.05:
            game.handle_input(p, "direction_change", direction=rng.choice(["left", "right", "none", "up"]))
        if a.phase == fs.AIMING and rng.random() < 0.05:
            game.handle_input(p, "press", button="a")
        elif a.phase == fs.CHARGING and rng.random() < 0.02:
            game.handle_input(p, "release", button="a")
        elif a.phase == fs.WAITING:
            # Un pez cerca del anzuelo, para que pique.
            if a.hook_y >= a.depth and game.fish and rng.random() < 0.02:
                fish = rng.choice(game.fish)
                if fish.owner is None:
                    fish.x, fish.y, fish.hidden_until = a.x + rng.uniform(-20, 20), a.hook_y, 0.0
            if rng.random() < 0.01:
                game.handle_input(p, rng.choice(["press"]), button=rng.choice(["a", "b"]))
        elif a.phase == fs.BITE and rng.random() < 0.35:
            game.handle_input(p, "press", button="a")
        elif a.phase == fs.REELING and rng.random() < 0.3:
            # Casi siempre bien (recoger con poca tensión); a veces mal, para que se escape o se rompa.
            wrong = rng.random() < 0.03
            game.handle_input(p, "press", button="a" if (a.tension < 0.45) != wrong else "b")


def _hook(game, n: int, kind: str = fs.MEDIUM, phase: str = fs.REELING, progress: float = 0.5,
          tension: float = 0.3, depth: float = 450.0) -> fs.Angler:
    """Pone un pez de esa especie en el anzuelo del jugador n."""
    a = game.anglers[f"p{n}"]
    fish = next(f for f in game.fish if f.kind == kind and f.owner is None)
    fish.owner, a.fish = a.player.id, fish
    a.phase, a.depth, a.hook_y, a.progress, a.tension = phase, depth, depth, progress, tension
    a.bite_at = game.elapsed
    return a


def _fresh(game) -> None:
    game.init(game.players, game.screen_size)


# --- Partidas enteras ---------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n, seed=n)
    game._rng.lucky = True
    rng = random.Random(11)
    seen_phases, seen_notes = set(), set()
    for frame in range(5000):
        _bot_step(game, rng)
        if frame == 1500 and n > 2:
            game.disconnect_player("p2")
        game.update(1 / 60)
        if frame % 9 == 0 or frame < 20:
            assert_same(game, now=frame / 60 + 0.02)
            for a in game.anglers.values():
                seen_phases.add(a.phase)
                if game.elapsed - a.note_at < fs.NOTE_TIME:
                    seen_notes.add(a.note)
        if game.is_finished():
            break
    assert_same(game, now=game.elapsed)
    assert {fs.AIMING, fs.CHARGING, fs.WAITING, fs.BITE, fs.REELING} <= seen_phases
    assert seen_notes  # algún aviso («¡Se escapó!»...)
    assert max(a.points for a in game.anglers.values()) > 0


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400), (200, 120), (60, 700)])
@pytest.mark.parametrize("n", [2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n)
    game._rng.lucky = True
    rng = random.Random(size[0] + n)
    for frame in range(400):
        _bot_step(game, rng)
        game.update(1 / 20)
        if frame % 10 == 0:
            assert_same(game, size, now=frame / 20)


# --- Cada fase del juego, a todos los tamaños ---------------------------------------------------------

SIZES = [(1280, 720), (1920, 1080), (640, 360), (800, 450), (500, 300), (1500, 700), (2000, 720)]


def _all_phases(game) -> None:
    """Un jugador en cada fase, con peces de cada especie en el anzuelo."""
    a1, a2, a3, a4 = (game.anglers[f"p{i}"] for i in range(1, 5))
    a1.phase, a1.charge = fs.CHARGING, 0.6
    _hook(game, 2, fs.BIG, fs.REELING, progress=0.7, tension=0.8)
    _hook(game, 3, fs.SMALL, fs.BITE)
    a4.phase, a4.catch, a4.hook_y = fs.CAUGHT, fs.BOOT, fs.DOCK_Y - 28


@pytest.mark.parametrize("size", SIZES)
def test_every_phase(size):
    game = _game(4)
    assert_same(game, size)
    _all_phases(game)
    for t in (0.0, 0.05, 0.13, 0.2, 3.5):
        game.elapsed = t
        assert_same(game, size, now=t)


@pytest.mark.parametrize("kind", [fs.SMALL, fs.MEDIUM, fs.BIG, fs.BOOT])
@pytest.mark.parametrize("phase", [fs.BITE, fs.REELING])
def test_hooked_fish_of_every_kind_and_side(kind, phase):
    for vx in (60.0, -60.0):
        game = _game(4)
        a = _hook(game, 1, kind, phase, progress=0.9, tension=0.9)
        a.fish.vx = vx
        for size in ((1280, 720), (700, 400)):
            assert_same(game, size)
        game.elapsed = 0.3
        assert_same(game)


@pytest.mark.parametrize("kind", [fs.SMALL, fs.MEDIUM, fs.BIG, fs.BOOT])
def test_caught_fish_of_every_kind(kind):
    game = _game(4)
    a = game.anglers["p2"]
    a.phase, a.catch, a.hook_y = fs.CAUGHT, kind, fs.DOCK_Y - 28
    a.points = 12
    for size in SIZES:
        assert_same(game, size)


def test_reeling_bars_every_tension_level_and_progress():
    game = _game(4)
    for tension in (0.0, 0.3, 0.49, 0.5, 0.71, 0.72, 0.9, 1.0):
        for progress in (0.0, 0.2, 0.55, 1.0):
            a = _hook(game, 1, fs.BIG, fs.REELING, progress, tension)
            assert_same(game)
            assert_same(game, (900, 506))
            a.fish.owner, a.fish, a.phase = None, None, fs.AIMING


def test_notes_and_status_texts():
    game = _game(4)
    a = game.anglers["p1"]
    for text in ("¡Se escapó!", "¡Se rompió!", "¡Se escapó!"):
        a.note, a.note_at = text, game.elapsed
        assert_same(game)
    game.elapsed = fs.NOTE_TIME + 0.5  # el aviso ya caducó
    assert_same(game)
    a.phase = fs.AIMING
    assert_same(game)
    a.phase = fs.WAITING
    assert_same(game)


def test_bite_blinks_between_yellow_and_coral():
    game = _game(4)
    _hook(game, 1, fs.MEDIUM, fs.BITE)
    for t in (0.0, 0.1, 0.13, 0.2, 0.26, 0.5, 0.63):
        game.elapsed = t
        assert_same(game, now=t)


def test_points_texts_one_at_a_time():
    game = _game(4)
    assert_same(game)
    game.anglers["p1"].points = 7  # solo cambian los puntos del primero
    assert_same(game)
    game.anglers["p1"].points = 12  # una cifra más
    assert_same(game)
    game.anglers["p3"].points = 123
    assert_same(game)
    game.anglers["p1"].points = 7
    assert_same(game)


def test_timer_every_second_and_colour():
    game = _game(4)
    for left in list(range(90, -1, -1)) + [9, 10, 11, 10, 91]:
        game.elapsed = fs.DURATION - left + 0.3 if left < 90 else 0.0
        assert_same(game)
        assert_same(game, (700, 400))
    game.elapsed = fs.DURATION - 10.0  # exactamente 10 s: aún coral
    assert_same(game)
    game.elapsed = fs.DURATION - 10.0 + 1e-6
    assert_same(game)
    game.elapsed = fs.DURATION + 5  # pasado de tiempo
    assert_same(game)


# --- Avatares, nombres y conexión ---------------------------------------------------------------------


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_connected_and_blinking(shape):
    for connected in (True, False):
        for now in (0.0, 3.5, 3.44, 3.46, 3.6, 7.2):
            game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3), _player(4)])
            game.anglers["p1"].connected = connected
            game.anglers["p2"].connected = not connected
            assert_same(game, now=now)
            assert_same(game, (640, 360), now=now)


def test_player_fields_one_at_a_time():
    game = _game(players=[_player(1, color="#FF5964", shape="circle", name="Ana"), _player(2), _player(3),
                          _player(4)])
    assert_same(game, now=1.0)
    game.players[0].color = "#38B6FF"  # solo el color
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
    game.anglers["p1"].connected = False  # solo la conexión (gris)
    assert_same(game, now=1.0)
    game.anglers["p1"].connected = True
    assert_same(game, now=1.0)
    assert_same(game, (900, 720), now=1.0)  # solo el tamaño
    assert_same(game, (1280, 720), now=1.0)


def test_card_fill_one_at_a_time():
    game = _game(4)
    a = game.anglers["p1"]
    assert_same(game)
    a.connected = False  # crema
    assert_same(game)
    a.connected = True
    _hook(game, 1, fs.SMALL, fs.BITE)
    game.elapsed = 0.0  # amarillo
    assert_same(game)
    game.elapsed = 0.13  # coral
    assert_same(game)
    game.elapsed = 0.0
    assert_same(game)
    a.fish.owner, a.fish, a.phase = None, None, fs.AIMING  # blanco otra vez
    assert_same(game)


def test_docks_connected_and_disconnected_at_every_player_count():
    for n in range(2, 9):
        game = _game(n)
        game.anglers["p1"].connected = False
        assert_same(game)
        assert_same(game, (800, 450))
        game.anglers[f"p{n}"].connected = False
        assert_same(game)


def test_names_that_overflow_the_card():
    game = _game(players=[_player(1, name="WWWWWWWWWWWW"), _player(2, name="MMMMMMMMMM"), _player(3, name="i"),
                          _player(4, name="")])
    for size in [(1280, 720), (800, 450), (500, 300), (300, 200), (150, 90)]:
        assert_same(game, size)


# --- Tamaños ---------------------------------------------------------------------------------------------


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


def _busy_game(n: int) -> fs.FishingMinigame:
    game = _game(n)
    _hook(game, 1, fs.BIG, fs.REELING, 0.4, 0.8)
    if n > 1:
        _hook(game, 2, fs.SMALL, fs.BITE)
    game.anglers["p1"].points = 9
    game.elapsed = 85.0
    return game


def test_every_width_one_pixel_at_a_time():
    # La partida conserva las cachés de un ancho al siguiente: cualquier campo de una clave que
    # dependa de la escala y no esté en ella se nota en el primer ancho en que cambia.
    game = _busy_game(8)
    for width in range(40, 1500, 3):
        assert_same(game, (width, int(width * 0.5625) + 1), now=1.0)
    for width in range(40, 700):
        assert_same(game, (width, int(width * 0.5625) + 1), now=3.5)


def test_widths_where_only_one_scaled_measure_changes():
    # Cada medida (el grosor de la línea, el radio de las esquinas, la sombra...) es un entero de la
    # escala y cambia en su propio ancho, casi nunca a la vez que el tamaño del sprite: se comprueba
    # el ancho justo antes y el ancho en que cambia, subiendo y bajando.
    game = _busy_game(8)
    thresholds = sorted({-(-1280 * k // n) for n in (2, 3, 4, 5, 8, 10, 12, 13, 17, 18, 22, 28, 30, 88) for k in range(1, int(2.2 * n))})
    for width in thresholds:
        for w in (width - 1, width):
            assert_same(game, (w, int(w * 0.5625) + 1))
    for width in reversed(thresholds):
        for w in (width, width - 1):
            assert_same(game, (w, int(w * 0.5625) + 1))


def test_every_height_with_a_wide_screen():
    game = _busy_game(4)
    for height in range(30, 740, 3):
        assert_same(game, (1500, height))


def test_small_screens_where_sprites_do_not_fit():
    for n in (2, 8):
        game = _busy_game(n)
        for width in range(8, 140):
            for height in (int(width * 0.5625) + 1, width * 2, 30):
                assert_same(game, (width, height))


def test_player_counts_and_widths():
    for n in range(1, 9):
        game = _busy_game(n) if n > 1 else _game(1)
        assert_same(game)
        assert_same(game, (800, 450))


def test_docks_at_every_width_and_player_count():
    # Con el muelle de 3 px y el borde de 2 (escala 0,25 a 0,33) pygame pinta un rectángulo enorme
    # que depende de la posición: ahí el muelle se dibuja a mano.
    for n in range(2, 9):
        game = _game(n)
        for width in range(250, 460, 2):
            assert_same(game, (width, int(width * 0.5625) + 1))


def test_timer_and_legend_overlap_at_small_screens():
    # En pantallas diminutas las fuentes no bajan de 10 px y el cronómetro roza la leyenda: se dibuja a mano.
    game = _game(4)
    fell_back = 0
    surface = pygame.Surface((1, 1))
    for width in range(20, 900, 2):
        size = (width, int(width * 0.5625) + 1)
        assert_same(game, size)
        s = min(size[0] / 1280.0, size[1] / 720.0)
        ox, oy = (size[0] - 1280 * s) / 2, (size[1] - 720 * s) / 2
        timer = game._text(int(22 * s), f"{game._time_left()} s")
        pt = (int(ox + 640 * s), int(oy + 30 * s))
        if game._pill_extent(timer, pt, s).collidelist(game._scene_boxes) >= 0:
            fell_back += 1
    assert fell_back > 0
    assert surface is not None


# --- Cachés ---------------------------------------------------------------------------------------------


def test_scene_is_rebuilt_only_when_the_size_changes():
    game = _game(4)
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    scene = game._scene
    game.elapsed = 33.0  # el cronómetro no toca la capa
    game.anglers["p1"].points = 4
    game.render(surface, game.players, 2.0)
    assert game._scene is scene
    game.render(pygame.Surface((1000, 600)), game.players, 2.0)
    assert game._scene is not scene


def test_caches_are_reused_between_frames():
    game = _game(4)
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    cards, docks, avatars, texts = dict(game._cards), dict(game._docks), dict(game._avatars), dict(game._texts)
    assert len(cards) == 4 and len(docks) == 1 and len(avatars) == 4
    game.render(surface, game.players, 1.0)
    assert all(game._cards[k][0] is v[0] for k, v in cards.items())
    assert game._docks == docks and game._avatars == avatars and game._texts == texts
    game.anglers["p1"].points = 3  # los puntos no rehacen la tarjeta
    game.render(surface, game.players, 1.0)
    assert all(game._cards[k][0] is v[0] for k, v in cards.items())


def test_caches_are_bounded_in_long_games():
    game = _game(8)
    rng = random.Random(3)
    surface = pygame.Surface((1280, 720))
    for frame in range(1500):
        for a in game.anglers.values():
            a.points = rng.randint(0, 999)
            a.connected = rng.random() < 0.8
            a.phase = rng.choice([fs.AIMING, fs.CHARGING, fs.WAITING])
            a.player.name = "".join(rng.choice("abcdefghijklmnop") for _ in range(rng.randint(1, 14)))
            a.player.color = rng.choice(COLORS)
            a.player.shape = rng.choice(PLAYER_SHAPES)
        game.elapsed = rng.uniform(0.0, 95.0)
        game.render(surface, game.players, frame * 0.017)
    assert len(game._cards) <= 128 and len(game._avatars) <= 64
    assert len(game._docks) <= 32 and len(game._texts) <= 256


def test_card_sprite_holds_the_whole_drawing():
    # El lienzo se calcula a mano: debe contener todo lo que se dibuja, a todos los tamaños.
    game = _game(2)
    for width in range(30, 2600, 7):
        s = min(width / 1280.0, 1.0)
        card = pygame.Rect(0, 0, int(220 * s), int(88 * s))
        for shape in PLAYER_SHAPES:
            used = game._draw_card_base(pygame.Surface((1, 1)), card, fs.CARD_WHITE, s, "#FF5964", shape,
                                        "WWWWWWWWWW", 0.0)
            big = pygame.Surface((800, 800), pygame.SRCALPHA)
            game._draw_card_base(big, card.move(400, 400), fs.CARD_WHITE, s, "#FF5964", shape,
                                 "WWWWWWWWWW", 0.0)
            inner = used.move(400, 400)
            for rect in pygame.mask.from_surface(big, 0).get_bounding_rects():
                assert inner.contains(rect), (width, shape)


def test_stars_and_drops_at_radius_multiples_of_25_are_drawn_by_hand():
    # Con radio 25 o 50 los vértices caen a 1e-15 de un entero y pygame los trunca según la posición.
    for shape in ("star", "drop"):
        for size in (25, 50, 75, 100):
            assert not fs._avatar_translation_safe(shape, size)
    assert fs._avatar_translation_safe("star", 24) and fs._avatar_translation_safe("star", 26)
    for shape in ("circle", "square", "triangle", "diamond"):
        assert fs._avatar_translation_safe(shape, 25)


@pytest.mark.parametrize("shape", ["star", "drop"])
def test_stars_and_drops_at_those_sizes_in_the_whole_screen(shape):
    # Pescador de radio 25 (escala 1,47 a 1,53) y avatar de la tarjeta de radio 25 (escala 2,5 a 2,6).
    for width in (1882, 1900, 1950, 3200, 3250, 3300):
        game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3), _player(4)])
        assert_same(game, (width, int(width * 0.5625) + 1))
        assert_same(game, (width, int(width * 0.5625) + 1), now=3.5)


def test_sprites_are_converted_when_there_is_a_display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    try:
        game = _game(4)
        _all_phases(game)
        screen = pygame.display.get_surface()
        for now in (1.0, 3.5):
            game.scene_cache_enabled = True
            game.render(screen, game.players, now)
            cached = pygame.image.tostring(screen, "RGB")
            game.scene_cache_enabled = False
            game.render(screen, game.players, now)
            assert cached == pygame.image.tostring(screen, "RGB")
    finally:
        pygame.display.quit()


def test_card_width_changes_with_the_player_count_alone():
    # Mismo tamaño de pantalla y mismos jugadores: solo cambia el ancho de la tarjeta (146 con 8, 220 con 4).
    game = _game(8)
    assert_same(game)
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    assert_same(game)
    game.init([_player(n) for n in range(1, 9)], (1280, 720))
    assert_same(game)


def test_game_restart_does_not_leak_old_state():
    game = _game(4)
    _all_phases(game)
    assert_same(game)
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    assert_same(game)
    game.init([_player(n) for n in range(1, 3)], (1280, 720))
    assert_same(game)
