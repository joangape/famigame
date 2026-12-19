"""
La patata caliente dibuja con una capa (fondo y arena) y sprites en caché (tarjetas del marcador,
carteles, avatares y placas de nombre). Todo debe verse igual al píxel que dibujarlo a mano en cada
fotograma (`scene_cache_enabled = False`), también cuando cambia un solo campo de la clave de cada
caché.
"""
from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import hot_potato as hp
from src.state import PLAYER_SHAPES, Player

COLORS = ["#FF5964", "#38B6FF", "#7AE582", "#FFD166", "#B388EB", "#FF9F1C", "#06D6A0", "#EF476F"]
NAMES = ["Ana", "Luis", "Marta con nombre largo", "Ñu", "Eva", "Pablo", "Sofía", "Iván"]


def _player(n: int, color: str | None = None, shape: str | None = None, name: str | None = None) -> Player:
    return Player(
        id=f"p{n}", number=n, name=name or NAMES[(n - 1) % len(NAMES)],
        color=color or COLORS[(n - 1) % len(COLORS)], shape=shape or PLAYER_SHAPES[(n - 1) % len(PLAYER_SHAPES)],
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 4, players: list[Player] | None = None, seed: int = 1) -> hp.HotPotatoMinigame:
    pygame.init()
    return hp.HotPotatoMinigame(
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
    for runner in list(game.runners.values()):
        if rng.random() < 0.05:
            game.handle_input(runner.player, "direction_change", direction=rng.choice(list(hp.DIRECTIONS)))
        if rng.random() < 0.03:
            game.handle_input(runner.player, "press", button="a")


def _place(game, n: int, x: float, y: float) -> hp.Runner:
    runner = game.runners[f"p{n}"]
    runner.x, runner.y = x, y
    return runner


@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_whole_game_is_identical(n):
    game = _game(n, seed=n)
    rng = random.Random(7)
    seen = set()
    for frame in range(9000):
        _bot_step(game, rng)
        if frame == 700 and n > 2:
            game.disconnect_player("p2")
        if game.fuse_remaining > 4.0:  # rondas cortas para llegar a las explosiones
            game.fuse_remaining = 4.0
        game.update(1 / 30)
        if frame % 4 == 0 or frame < 30:
            assert_same(game, now=frame / 30 + 0.02)
            seen.add((game.blasted is not None, game.fuse_remaining <= hp.HURRY_TIME))
        if game.is_finished():
            break
    assert_same(game, now=game.elapsed)
    if n > 1:
        assert game.is_finished()
        assert (True, False) in seen or (True, True) in seen
        assert (False, True) in seen and (False, False) in seen


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360), (1000, 600), (800, 800), (1366, 768),
                                  (320, 180), (2560, 1440), (1280, 400), (200, 120), (60, 700)])
@pytest.mark.parametrize("n", [2, 5, 8])
def test_sizes_and_player_counts(size, n):
    game = _game(n)
    rng = random.Random(size[0] + n)
    for frame in range(200):
        _bot_step(game, rng)
        if frame == 80:
            game.disconnect_player("p2")
        if game.fuse_remaining > 2.5 and frame > 150:
            game.fuse_remaining = 0.05
        game.update(1 / 20)
        if frame % 10 == 0:
            assert_same(game, size, now=frame / 20)


def test_dashing_immune_and_holding_in_every_direction():
    game = _game(4)
    game.elapsed = 1.0
    for facing in ("up", "down", "left", "right"):
        for i, (x, y) in enumerate([(150.0, 130.0), (1130.0, 130.0), (150.0, 660.0), (1130.0, 660.0)], 1):
            runner = _place(game, i, x, y)
            runner.dash_direction, runner.dash_until = facing, 1.5
        game.holder_id = "p1"
        game.runners["p2"].immune_until = 2.0
        for fuse in (10.0, 3.0, 2.99, 2.0, 1.9, 1.8, 0.2):
            game.fuse_remaining = fuse
            for now in (1.0, 3.5):
                assert_same(game, now=now)
                assert_same(game, (900, 500), now=now)
        for i, (x, y) in enumerate([(640.0, 130.0), (640.0, 400.0), (300.0, 660.0), (700.0, 660.0)], 1):
            _place(game, i, x, y)
        assert_same(game)


def test_bomb_stuck_to_the_top_edge_goes_to_the_side():
    game = _game(4)
    game.elapsed = 1.0
    for y in (130.0, 150.0, 170.0, 178.0, 179.0, 180.0, 200.0):
        for x in (150.0, 640.0, 641.0, 1130.0):
            _place(game, 1, x, y)
            game.holder_id = "p1"
            assert_same(game)


def test_blast_pause_between_rounds():
    game = _game(4)
    for victim in ("p1", "p2", "p3"):
        game.holder_id = victim
        game.fuse_remaining = 0.001
        game.update(0.02)
        assert game.blasted is not None
        for _ in range(130):
            assert_same(game, now=game.elapsed)
            assert_same(game, (800, 450), now=game.elapsed)
            game.update(1 / 60)
        assert game.holder_id is not None or game.is_finished()
        game.fuse_remaining = 0.001  # siguiente ronda


def test_blast_with_long_names_and_every_shape():
    for shape in PLAYER_SHAPES:
        game = _game(players=[_player(1, shape=shape, name="Marta con nombre largo"), _player(2), _player(3)])
        game.holder_id = "p1"
        game.fuse_remaining = 0.001
        game.update(0.02)
        for now in (1.0, 3.5):
            assert_same(game, now=now)
            assert_same(game, (640, 360), now=now)


@pytest.mark.parametrize("facing", ["up", "down", "left", "right"])
def test_players_at_the_arena_edges(facing):
    game = _game(8)
    game.elapsed = 1.0
    corners = [(150.0, 130.0), (1130.0, 130.0), (150.0, 662.0), (1130.0, 662.0),
               (640.0, 130.0), (640.0, 662.0), (150.0, 400.0), (1130.0, 400.0)]
    for i, (x, y) in enumerate(corners, 1):
        runner = _place(game, i, x, y)
        runner.dash_direction, runner.dash_until = facing, 2.0
    game.holder_id = "p5"
    assert_same(game)
    assert_same(game, (700, 400))


def test_names_pegged_to_the_bottom_edge_go_above():
    game = _game(4)
    for y in (600.0, 650.0, 660.0, 670.0, 678.0):
        for i in range(1, 5):
            _place(game, i, 200.0 + 250 * i, y)
        assert_same(game)
        assert_same(game, (700, 400))


@pytest.mark.parametrize("shape", PLAYER_SHAPES)
def test_every_shape_alive_dead_and_blinking(shape):
    for connected in (True, False):
        for now in (0.0, 3.5, 3.44, 3.46, 3.6, 7.2):
            game = _game(players=[_player(1, shape=shape), _player(2), _player(3)])
            if not connected:
                game.disconnect_player("p1")
            game.runners["p1"].immune_until = 5.0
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
    game.elapsed = 1.0
    for width in (1280, 1500, 1280, 1300, 1280):
        assert_same(game, (width, 720))


def test_every_width_one_pixel_at_a_time():
    # La partida conserva las cachés de un ancho al siguiente: cualquier campo de una clave que
    # dependa de la escala y no esté en ella se nota en el primer ancho en que cambia.
    game = _game(4)
    game.elapsed = 12.0
    game.disconnect_player("p3")
    game.runners["p2"].immune_until = 20.0
    game.runners["p4"].dash_until = 20.0
    for width in range(60, 1500, 3):
        assert_same(game, (width, int(width * 0.5625) + 1), now=1.0)
    for width in range(60, 700):
        assert_same(game, (width, int(width * 0.5625) + 1), now=3.5)


def test_every_width_for_the_sidebar_and_blast_pills():
    game = _game(3)
    game.holder_id = "p1"
    game.fuse_remaining = 0.001
    game.update(0.02)
    game.elapsed += 0.3
    for width in range(100, 1400, 1):
        assert_same(game, (width, int(width * 0.5625) + 1), now=1.0)


def test_hud_card_fields_one_at_a_time():
    game = _game(players=[_player(1, color="#FF5964", shape="circle", name="Ana"), _player(2), _player(3)])
    game.holder_id = "p2"
    assert_same(game, now=1.0)
    game.players[0].color = "#38B6FF"  # solo el color
    assert_same(game, now=1.0)
    game.players[0].shape = "star"  # solo la forma
    assert_same(game, now=1.0)
    assert_same(game, now=3.5)  # solo el parpadeo
    assert_same(game, now=1.0)
    game.holder_id = "p1"  # solo quién lleva la bomba (el fondo de la tarjeta)
    assert_same(game, now=1.0)
    game.holder_id = "p2"
    assert_same(game, now=1.0)
    game.runners["p1"].dash_ready_at = 1.0  # la barra cambia y la tarjeta no
    assert_same(game, now=1.0)
    game.players[0].name = "Ana María Vázquez"  # solo el nombre
    assert_same(game, now=1.0)
    game.players[0].name = "Ana María V"  # el recorte ya no cambia nada
    assert_same(game, now=1.0)
    game.disconnect_player("p1")  # solo quién sigue en pie
    assert_same(game, now=1.0)
    assert_same(game, (900, 720), now=1.0)  # solo el tamaño
    assert_same(game, (1280, 720), now=1.0)


def test_hud_card_names_fields_that_the_cut_hides():
    # El nombre se recorta a 9 letras en la tarjeta y a 10 en la placa: cambiar la décima letra mueve
    # solo la placa, y la undécima no mueve nada.
    game = _game(players=[_player(1, name="ABCDEFGHI"), _player(2)])
    assert_same(game)
    game.players[0].name = "ABCDEFGHIJ"
    assert_same(game)
    game.players[0].name = "ABCDEFGHIJK"
    assert_same(game)
    game.players[0].name = "ABCDEFGHXJK"
    assert_same(game)


def test_holder_and_immunity_colours_with_other_card_colours():
    # Una placa blanca sobre una tarjeta blanca sería invisible: con la bomba la tarjeta es de otro color.
    game = _game(4)
    for holder in ("p1", "p2", "p3", "p4"):
        game.holder_id = holder
        assert_same(game)
    game.holder_id = None
    assert_same(game)


@pytest.mark.parametrize("n", [6, 7, 8])
def test_tiny_screens_where_the_cards_and_their_shadows_do_not_fit(n):
    game = _game(n)
    for width in range(8, 36):
        assert_same(game, (width, max(4, int(width * 0.5625) + 1)))


def test_signs_and_name_tags_that_stick_out_of_small_screens():
    for n, corner in [(3, (150.0, 130.0)), (4, (1130.0, 130.0)), (4, (150.0, 670.0)), (3, (1130.0, 670.0))]:
        game = _game(n)
        game.holder_id = "p1"
        game.fuse_remaining = 0.001
        game.update(0.02)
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
    game.disconnect_player("p1")
    game.disconnect_player("p2")
    for size in [(1280, 720), (800, 450), (500, 300), (300, 200)]:
        assert_same(game, size)


def test_alive_count_in_the_sidebar():
    game = _game(8)
    for victim in ("p1", "p2", "p3", "p4", "p5", "p6"):
        assert_same(game)
        game.disconnect_player(victim)
    assert_same(game)
    assert_same(game, (1000, 720))  # solo cambia la escala
    assert_same(game, (1280, 720))


def test_memos_are_reused_between_frames():
    game = _game(4)
    pygame.init()
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    assert sorted(game._tags) == ["p1", "p2", "p3", "p4"]
    tags = {pid: memo[1] for pid, memo in game._tags.items()}
    cards = dict(game._hud_cards)
    scene, avatars, pills = game._scene, len(game._avatars), len(game._pills)
    game.render(surface, game.players, 1.0)
    assert {pid: memo[1] for pid, memo in game._tags.items()} == tags
    assert game._hud_cards == cards and all(game._hud_cards[k] is v for k, v in cards.items())
    assert game._scene is scene and len(game._avatars) == avatars == 4 and len(game._pills) == pills == 2


def test_hud_card_is_not_rebuilt_while_nothing_changes_but_the_bar():
    game = _game(4)
    surface = pygame.Surface((1280, 720))
    game.render(surface, game.players, 1.0)
    before = dict(game._hud_cards)
    game.runners["p1"].dash_ready_at = game.elapsed + 1.0
    game.render(surface, game.players, 1.0)
    assert len(game._hud_cards) == len(before)
    game.holder_id = "p2" if game.holder_id != "p2" else "p3"
    game.render(surface, game.players, 1.0)
    assert len(game._hud_cards) > len(before)


def test_caches_are_bounded_in_long_games():
    game = _game(8)
    rng = random.Random(3)
    surface = pygame.Surface((1280, 720))
    for frame in range(2400):
        game.elapsed = frame * 0.025
        game.holder_id = f"p{rng.randint(1, 8)}"
        for runner in game.runners.values():
            runner.x, runner.y = rng.uniform(150, 1130), rng.uniform(130, 660)
        for player in game.players:
            player.name = "".join(rng.choice("abcdefghij") for _ in range(9))
        game.render(surface, game.players, frame * 0.017)
    assert len(game._pills) <= 128
    assert len(game._avatars) <= 64
    assert len(game._hud_cards) <= 96
    assert len(game._tags) <= len(game.runners)


def test_avatar_sprite_margin_holds_the_whole_drawing():
    pygame.init()
    game = _game(2)
    for size in list(range(0, 80)) + [100, 150]:
        for shape in PLAYER_SHAPES:
            for blinking_now in (0.0, 3.5):
                surface = pygame.Surface((1600, 1100))
                game._avatars.clear()
                game._draw_avatar(surface, (800, 500), size, "#FF5964", shape, blinking_now)
                if not hp._avatar_translation_safe(shape, size):
                    assert not game._avatars
                    continue
                (sprite,) = game._avatars.values()
                half = sprite.get_width() // 2
                assert half == hp._avatar_half(size)
                big = 2 * half + 80
                canvas = pygame.Surface((big, big), pygame.SRCALPHA)
                hp.draw_cute_avatar(canvas, (big // 2, big // 2), size, color_hex="#FF5964", shape=shape,
                                    is_pinging=False, t=blinking_now)
                x0 = big // 2 - half
                inner = pygame.Rect(x0, x0, 2 * half, 2 * half)
                for rect in pygame.mask.from_surface(canvas, 0).get_bounding_rects():
                    assert inner.contains(rect), (size, shape)
                crop = canvas.subsurface(inner)
                assert pygame.image.tostring(crop, "RGBA") == pygame.image.tostring(sprite, "RGBA")


def _hand_vs_sprite(game, shape: str, size: int, cx: int, cy: int) -> bool:
    """Si el avatar, pegado como sprite en (cx, cy), queda igual que dibujado a mano."""
    by_hand = pygame.Surface((1600, 1100))
    by_hand.fill((9, 9, 9))
    pasted = by_hand.copy()
    hp.draw_cute_avatar(by_hand, (cx, cy), size, color_hex="#FF5964", shape=shape, is_pinging=False, t=0.0)
    game._avatars.clear()
    game._draw_avatar(pasted, (cx, cy), size, "#FF5964", shape, 0.0)
    return pygame.image.tostring(by_hand, "RGB") == pygame.image.tostring(pasted, "RGB")


def test_avatars_that_are_translation_safe_look_the_same_wherever_they_are():
    game = _game(2)
    positions = [(240, 230), (640, 400), (1103, 777), (255, 330), (1250, 860), (512, 512), (333, 700)]
    for shape in PLAYER_SHAPES:
        for size in range(0, 130):
            if hp._avatar_translation_safe(shape, size):
                for cx, cy in positions:
                    assert _hand_vs_sprite(game, shape, size, cx, cy), (shape, size, cx, cy)


def test_star_and_drop_at_radius_multiples_of_25_are_drawn_by_hand():
    # Con radio 25 o 50 los vértices caen a 1e-15 de un entero y pygame los trunca según la posición.
    for shape in ("star", "drop"):
        for size in (25, 50, 75, 100):
            assert not hp._avatar_translation_safe(shape, size)
    assert hp._avatar_translation_safe("star", 24) and hp._avatar_translation_safe("star", 26)
    for shape in ("circle", "square", "triangle", "diamond"):
        assert hp._avatar_translation_safe(shape, 25)


@pytest.mark.parametrize("shape", ["star", "drop"])
def test_stars_and_drops_at_those_sizes_in_the_whole_screen(shape):
    # Jugadores de tamaño 25 (escala 1,14 a 1,18) y tarjetas con avatar de 25 (escala 1,667 a 1,733).
    for width in (1460, 1480, 1510, 2134, 2170, 2200):
        game = _game(players=[_player(1, shape=shape), _player(2, shape=shape), _player(3), _player(4)])
        for i in range(1, 5):
            _place(game, i, 300.0 + 150 * i, 350.0)
        assert_same(game, (width, int(width * 0.5625) + 1))


def test_sprites_are_converted_when_there_is_a_display():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    try:
        game = _game(4)
        screen = pygame.display.get_surface()
        for fuse in (10.0, 2.0, 0.001):
            game.fuse_remaining = fuse
            game.update(0.02)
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
    game.disconnect_player("p1")
    assert_same(game)
    game.init([_player(n) for n in range(1, 5)], (1280, 720))
    assert_same(game)
    game.init([_player(n) for n in range(1, 3)], (1280, 720))
    assert_same(game)


def test_hud_card_alive_flag_on_its_own_when_the_fill_colour_stays_the_same():
    # Con la bomba la tarjeta es coral esté el jugador en pie o no: solo cambian el avatar gris y "FUERA".
    game = _game(3)
    game.holder_id = "p1"
    assert_same(game)
    game.runners["p1"].eliminated_at = 1.0
    assert_same(game)
    game.runners["p1"].eliminated_at = None
    assert_same(game)


def test_pill_fill_colour_on_its_own():
    # Mismo texto, tamaño y escala con otro color de fondo: no puede salir el sprite del anterior.
    game = _game(2)
    for fill in (hp.CARD_WHITE, hp.ACCENT_CORAL, hp.DOT_CREAM, hp.CARD_WHITE):
        shots = []
        for cached in (True, False):
            surface = pygame.Surface((1280, 720))
            surface.fill((1, 2, 3))
            game.scene_cache_enabled = cached
            game._pill(surface, "Quedan 3", (300, 200), 24, 1.0, fill)
            shots.append(pygame.image.tostring(surface, "RGB"))
        game.scene_cache_enabled = True
        assert shots[0] == shots[1]
