"""
El rey de la colina dibuja con una capa (fondo y arena) y sprites en caché (tarjetas del marcador,
carteles, avatares y placas de nombre). Todo debe verse igual al píxel que dibujarlo a mano en cada
fotograma (`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada
caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import king_of_the_hill as koth
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, seed: int = 1) -> koth.KingOfTheHillMinigame:
    pygame.init()
    return koth.KingOfTheHillMinigame(
        players=players or [_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(seed),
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
    for c in list(game.contenders.values()):
        if rng.random() < 0.04:
            game.handle_input(c.player, "direction_change", direction=rng.choice(list(koth.DIRECTIONS)))
        if rng.random() < 0.03:
            game.handle_input(c.player, "press", button="a")


def _place(game, n: int, x: float, y: float) -> koth.Contender:
    c = game.contenders[f"p{n}"]
    c.x, c.y, c.vx, c.vy = x, y, 0.0, 0.0
    return c


@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_whole_match_is_identical(n):
    game = _game(n, seed=n)
    rng = random.Random(7)
    seen = set()
    for frame in range(3700):
        _bot_step(game, rng)
        if frame == 1200 and n > 1:
            game.disconnect_player("p2")
        game.update(1 / 60)
        if frame % 9 == 0 or frame < 30:
            assert_same(game, now=frame / 60 + 0.02)
            seen.add((min(2, len(game.occupants())), game.warning))
        if game.is_finished():
            break
    assert_same(game, now=game.elapsed)
    assert (0, True) in seen and (0, False) in seen


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400), (200, 120), (60, 700)])
@pytest.mark.parametrize("n", [2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n)
    rng = random.Random(size[0] + n)
    for frame in range(200):
        _bot_step(game, rng)
        game.update(1 / 20)
        if frame % 10 == 0:
            assert_same(game, size, now=frame / 20)


def test_zone_states_crown_push_and_edges():
    game = _game(4)
    for zone in [(640.0, 400.0), (255.0, 201.0), (1025.0, 607.0), (640.0, 201.0), (640.0, 607.0)]:
        game.zone = zone
        game.next_zone = (zone[0] + 300 if zone[0] < 900 else zone[0] - 300, 400.0)
        for elapsed in (0.0, 5.9, 6.0, 6.5, 7.99, 3.1):
            game.elapsed = elapsed
            for inside in (0, 1, 2, 3):  # nadie, uno (corona), dos (disputada) o tres dentro
                for i in range(1, 5):
                    if i <= inside:
                        _place(game, i, zone[0] + 10 * i, zone[1] + 5 * i)
                    else:
                        _place(game, i, 200.0 + 100 * i, 650.0)
                for now in (1.0, 3.5):
                    assert_same(game, now=now)
                    assert_same(game, (1000, 600), now=now)


def test_contested_zone_blinks_in_both_colours():
    game = _game(3)
    _place(game, 1, 640.0, 400.0)
    _place(game, 2, 660.0, 400.0)
    for elapsed in (0.0, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0):
        game.elapsed = elapsed
        assert_same(game)


@pytest.mark.parametrize("facing", ["up", "down", "left", "right"])
def test_pushing_players_everywhere_in_the_arena(facing):
    game = _game(4)
    game.elapsed = 1.0
    for i, (x, y) in enumerate([(184.0, 130.0), (1096.0, 130.0), (184.0, 678.0), (1096.0, 678.0)], 1):
        c = _place(game, i, x, y)
        c.facing, c.push_until = facing, 2.0
    assert_same(game)
    for i, (x, y) in enumerate([(640.0, 130.0), (640.0, 678.0), (640.0, 640.0), (300.0, 400.0)], 1):
        _place(game, i, x, y)
    assert_same(game)


def test_names_pegged_to_the_bottom_edge_go_above():
    game = _game(4)
    for y in (600.0, 650.0, 660.0, 670.0, 678.0):
        for i in range(1, 5):
            _place(game, i, 200.0 + 250 * i, y)
        assert_same(game)
        assert_same(game, (700, 400))


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_connected_and_blinking(shape):
    for connected in (True, False):
        for now in (0.0, 3.5, 3.44, 3.46, 3.6, 7.2):
            game = _game(players=[_player(1, shape=shape), _player(2)])
            game.contenders["p1"].connected = connected
            game.contenders["p1"].held = 7.5
            assert_same(game, now=now)
            assert_same(game, (640, 360), now=now)


# --- Un solo campo de cada clave por vez (la partida conserva las cachés entre una y otra) ------------


def test_screen_size_width_and_height_in_isolation():
    game = _game(4)
    assert_same(game, (1280, 720))
    assert_same(game, (1280, 600))  # solo cambia la altura (la escala baja)
    assert_same(game, (1100, 600))
    assert_same(game, (1280, 720))
    assert_same(game, (1600, 720))  # solo cambia el ancho
    assert_same(game, (1280, 720))
    assert_same(game, (1280, 1000))  # solo cambia la altura sin cambiar la escala
    assert_same(game, (1280, 720))


def test_hud_card_width_changes_with_the_same_scale():
    # Con 8 jugadores el ancho de la tarjeta depende del de la pantalla aunque la escala (la altura)
    # no cambie; con 4 está limitado por 200 * escala y no cambia.
    game = _game(8)
    for c in game.contenders.values():
        c.held = 2.5 + int(c.player.number)
    for width in (1280, 1500, 1280, 1300, 1280):
        assert_same(game, (width, 720))


def test_every_width_one_pixel_at_a_time():
    # La partida conserva las cachés de un ancho al siguiente: cualquier campo de una clave que
    # dependa de la escala y no esté en ella se nota en el primer ancho en que cambia.
    game = _game(4)
    game.elapsed = 12.0
    _place(game, 1, 640.0, 400.0)
    game.zone = (640.0, 400.0)
    game.contenders["p1"].held = 3.0
    for width in range(60, 1500, 3):
        assert_same(game, (width, int(width * 0.5625) + 1), now=1.0)
    for width in range(60, 700):
        assert_same(game, (width, int(width * 0.5625) + 1), now=3.5)


def test_every_width_for_the_sidebar_and_zone_pills():
    game = _game(3)
    game.zone = (640.0, 400.0)
    game.elapsed = 5.9  # aviso de la zona siguiente
    for width in range(100, 1400, 1):
        assert_same(game, (width, int(width * 0.5625) + 1), now=1.0)


def test_hud_card_fields_one_at_a_time():
    game = _game(players=[_player(1, color="#FF5964", shape="circle", name="Ana"), _player(2)])
    c = game.contenders["p1"]
    assert_same(game, now=1.0)
    game.players[0].color = "#38B6FF"  # solo el color
    assert_same(game, now=1.0)
    game.players[0].shape = "star"  # solo la forma
    assert_same(game, now=1.0)
    assert_same(game, now=3.5)  # solo el parpadeo
    assert_same(game, now=1.0)
    c.held = 3.0  # solo los puntos
    assert_same(game, now=1.0)
    c.held = 3.9  # la barra cambia y los puntos no
    assert_same(game, now=1.0)
    game.players[0].name = "Ana María Vázquez"  # solo el nombre
    assert_same(game, now=1.0)
    game.players[0].name = "Ana María V"  # el recorte ya no cambia nada
    assert_same(game, now=1.0)
    c.connected = False  # solo la desconexión
    assert_same(game, now=1.0)
    c.connected = True
    assert_same(game, now=1.0)
    assert_same(game, (900, 720), now=1.0)  # solo el tamaño
    assert_same(game, (1280, 720), now=1.0)


@pytest.mark.parametrize("n", [6, 7, 8])
def test_tiny_screens_where_the_cards_and_their_shadows_do_not_fit(n):
    # Con 6 a 8 jugadores y menos de 33 píxeles de ancho, la sombra de la última tarjeta se sale.
    game = _game(n)
    for width in range(8, 36):
        assert_same(game, (width, max(4, int(width * 0.5625) + 1)))


def test_signs_and_name_tags_that_stick_out_of_small_screens():
    # Con la letra mínima de 10 px, en pantallas pequeñas los carteles y las placas se salen de la
    # pantalla: se dibujan a mano porque pygame recorta distinto un sprite que una primitiva.
    for n, corner in [(3, (205.0, 130.0)), (4, (1075.0, 130.0)), (4, (205.0, 676.0)), (3, (1075.0, 676.0))]:
        game = _game(n)
        game.zone = (255.0, 201.0)
        game.next_zone = (1025.0, 607.0)
        game.elapsed = 5.9
        for i in range(1, n + 1):
            _place(game, i, corner[0] - 40.0 * (i - 1), corner[1])
        for width in range(8, 200):
            for height in (int(width * 0.5625) + 1, width * 2, 30):
                assert_same(game, (width, height))


def test_hud_card_text_that_is_clipped():
    game = _game(players=[_player(1, name="WWWWWWWWW"), _player(2, name="MMMMMMMMM"), _player(3), _player(4),
                          _player(5), _player(6), _player(7), _player(8)])
    for size in [(1280, 720), (800, 450), (500, 300), (300, 200)]:
        assert_same(game, size)


def test_scores_in_every_card():
    game = _game(8)
    for held in (0.0, 0.5, 1.0, 9.99, 10.0, 19.0, 19.9999, 20.0):
        for c in game.contenders.values():
            c.held = held + 0.37 * int(c.player.number)
        assert_same(game)


def test_timer_and_sidebar_texts():
    game = _game(4)
    for elapsed in (0.0, 0.5, 1.0, 1.0001, 30.0, 49.0, 49.9, 50.0, 50.0001, 55.0, 59.99, 60.0):
        game.elapsed = elapsed
        assert_same(game)
    game.elapsed = 10.0
    assert_same(game, (1280, 720))
    assert_same(game, (1000, 720))  # solo cambia la escala
    assert_same(game, (1280, 720))
    game.elapsed = 50.5  # mismo texto de otro segundo, otro color
    assert_same(game)


def test_zone_label_names():
    game = _game(3)
    game.zone = (640.0, 400.0)
    _place(game, 1, 640.0, 400.0)
    for name in ("Ana", "Marta con nombre largo", "Ñu"):
        game.players[0].name = name
        assert_same(game)
    _place(game, 2, 650.0, 400.0)
    assert_same(game)


def test_avatar_and_tag_memos_are_per_player_and_reused():
    game = _game(4)
    pygame.init()
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    assert sorted(game._tags) == ["p1", "p2", "p3", "p4"]
    assert sorted(game._hud_cards) == ["p1", "p2", "p3", "p4"]
    tags = {pid: memo[1] for pid, memo in game._tags.items()}
    cards = {pid: memo[1] for pid, memo in game._hud_cards.items()}
    scene, avatars, pills = game._scene, len(game._avatars), len(game._pills)
    game.render(surface, game.players, 1.0)
    assert {pid: memo[1] for pid, memo in game._tags.items()} == tags
    assert {pid: memo[1] for pid, memo in game._hud_cards.items()} == cards
    assert game._scene is scene and len(game._avatars) == avatars == 4 and len(game._pills) == pills


def test_hud_card_is_rebuilt_only_when_the_points_change():
    game = _game(4)
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    card = game._hud_cards["p1"][1]
    game.contenders["p1"].held = 0.7
    game.render(surface, game.players, 1.0)
    assert game._hud_cards["p1"][1] is card
    game.contenders["p1"].held = 1.2
    game.render(surface, game.players, 1.0)
    assert game._hud_cards["p1"][1] is not card


def test_caches_are_bounded_in_long_matches():
    game = _game(8)
    rng = random.Random(3)
    surface = pygame.Surface((1280, 720))
    for frame in range(2400):
        game.elapsed = frame * 0.025
        for c in game.contenders.values():
            c.x, c.y = rng.uniform(190, 1090), rng.uniform(130, 680)
            c.held = rng.uniform(0, 19)
        game.zone = (rng.uniform(255, 1025), rng.uniform(201, 607))
        game.render(surface, game.players, frame * 0.017)
    assert len(game._pills) <= 128
    assert len(game._avatars) <= 64
    assert len(game._tags) <= len(game.contenders) and len(game._hud_cards) <= len(game.contenders)


def test_avatar_sprite_margin_holds_the_whole_drawing():
    pygame.init()
    game = _game(2)
    for size in list(range(0, 80)) + [100, 150]:
        for shape in PLAYER_SHAPES:
            for blinking_now in (0.0, 3.5):
                sprite, half = game._avatar_sprite("#FF5964", shape, size, blinking_now)
                big = 2 * half + 80
                canvas = pygame.Surface((big, big), pygame.SRCALPHA)
                pygame.draw.circle(canvas, koth.CARD_WHITE, (big // 2, big // 2), int(size * 1.2))
                koth.draw_cute_avatar(canvas, (big // 2, big // 2), size, color_hex="#FF5964", shape=shape,
                                      is_pinging=False, t=blinking_now)
                x0 = big // 2 - half
                inner = pygame.Rect(x0, x0, 2 * half, 2 * half)
                for rect in pygame.mask.from_surface(canvas, 0).get_bounding_rects():
                    assert inner.contains(rect), (size, shape)
                if koth._avatar_translation_safe(shape, size):
                    crop = canvas.subsurface(inner)
                    assert pygame.image.tostring(crop, "RGBA") == pygame.image.tostring(sprite, "RGBA")


def _hand_vs_sprite(game, shape: str, size: int, cx: int, cy: int) -> bool:
    """Si el avatar con su círculo, pegado como sprite en (cx, cy), queda igual que dibujado a mano."""
    sprite, half = game._avatar_sprite("#FF5964", shape, size, 0.0)
    by_hand = pygame.Surface((1600, 1100))
    by_hand.fill((9, 9, 9))
    pasted = by_hand.copy()
    koth.KingOfTheHillMinigame._draw_avatar(by_hand, (cx, cy), size, _player(1, color="#FF5964", shape=shape), 0.0)
    pasted.blit(sprite, (cx - half, cy - half))
    return pygame.image.tostring(by_hand, "RGB") == pygame.image.tostring(pasted, "RGB")


def test_avatars_that_are_translation_safe_look_the_same_wherever_they_are():
    game = _game(2)
    positions = [(240, 230), (640, 400), (1103, 777), (255, 330), (1250, 860), (512, 512), (333, 700)]
    for shape in PLAYER_SHAPES:
        for size in range(0, 130):
            if koth._avatar_translation_safe(shape, size):
                for cx, cy in positions:
                    assert _hand_vs_sprite(game, shape, size, cx, cy), (shape, size, cx, cy)


def test_star_and_drop_at_radius_multiples_of_25_are_drawn_by_hand():
    # Con radio 25 o 50 los vértices caen a 1e-15 de un entero y pygame los trunca según la posición.
    game = _game(2)
    for shape in ("star", "drop"):
        for size in (25, 50, 75, 100):
            assert not koth._avatar_translation_safe(shape, size)
    assert koth._avatar_translation_safe("star", 24) and koth._avatar_translation_safe("star", 26)
    assert any(
        not _hand_vs_sprite(game, "star", 25, cx, cy) for cx, cy in [(640, 400), (240, 230), (1103, 777)]
    )
    for shape in ("circle", "square", "triangle", "diamond"):
        assert koth._avatar_translation_safe(shape, 25)


@pytest.mark.parametrize("shape", ["star", "drop"])
def test_stars_and_drops_at_those_sizes_in_the_whole_screen(shape):
    # Contendientes de tamaño 25 (escala 1,042 a 1,083) y tarjetas con avatar de 25 (escala 1,667 a 1,733).
    for width in (1334, 1350, 1388, 2134, 2170, 2200):
        game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3), _player(4)])
        for c in game.contenders.values():
            c.x, c.y = 300.0 + 150 * int(c.player.number), 350.0
        assert_same(game, (width, int(width * 0.5625) + 1))


def test_sprites_are_converted_when_there_is_a_display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    try:
        game = _game(4)
        game.zone = (640.0, 400.0)
        _place(game, 1, 640.0, 400.0)
        screen = pygame.display.get_surface()
        for elapsed in (0.0, 7.0, 55.0):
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
    game.contenders["p1"].held = 9.0
    assert_same(game)
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    assert_same(game)
    game.init([_player(n) for n in range(1, 3)], (1280, 720))
    assert_same(game)

