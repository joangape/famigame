from __future__ import annotations

import random

import pygame
import pytest

from src.audio import SoundEngine
from src.minigames import fishing as fs
from src.screen_manager import HostScreenManager, ScreenState
from src.state import LobbyState, Player

_COLORS = ["#FF5964", "#2EC4B6", "#FFCA3A", "#38BDF8", "#B388EB", "#FF9F1C", "#6BF178", "#FF6B9D"]


class _Lucky(random.Random):
    """Con pez a tiro, pica siempre: las pruebas no dependen del azar."""

    def random(self) -> float:
        return 0.0


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 2, rng: random.Random | None = None) -> fs.FishingMinigame:
    """Partida con el estanque vacío; cada prueba pone los peces que necesita."""
    game = fs.FishingMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False),
        rng=rng or _Lucky(7),
    )
    game.fish = []
    return game


def _wait(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _press(game, n: int, button: str = "a") -> bool:
    return game.handle_input(_player(n), "press", button=button)


def _release(game, n: int) -> bool:
    return game.handle_input(_player(n), "release", button="a")


def _move(game, n: int, direction: str) -> bool:
    return game.handle_input(_player(n), "direction_change", direction=direction)


def _cast(game, n: int = 1, held: float = 0.5) -> fs.Angler:
    assert _press(game, n)
    _wait(game, held)
    assert _release(game, n)
    return game.anglers[f"p{n}"]


def _fish_at(game, kind: str, x: float, y: float) -> fs.Fish:
    """Un pez quieto en un punto."""
    fish = fs.Fish(kind=kind, x=x, base_y=y, vx=0.0, amplitude=0.0, phase=0.0, y=y)
    game.fish.append(fish)
    return fish


def _bite(game, n: int = 1, kind: str = fs.SMALL) -> fs.Angler:
    angler = _cast(game, n)
    _fish_at(game, kind, angler.x, angler.depth)
    for _ in range(300):
        game.update(0.01)
        if angler.phase == fs.BITE:
            return angler
    raise AssertionError("no ha picado")


def _hook(game, n: int = 1, kind: str = fs.SMALL) -> fs.Angler:
    angler = _bite(game, n, kind)
    assert _press(game, n)
    assert angler.phase == fs.REELING
    return angler


def _reel_in(game, angler: fs.Angler) -> None:
    """Recoge a un ritmo que la tensión aguanta."""
    for _ in range(30):
        if angler.phase != fs.REELING:
            return
        _press(game, angler.player.number)
        _wait(game, 0.62)


def test_pond_grows_with_players_and_bigger_fish_swim_deeper():
    small = fs.FishingMinigame(players=[_player(1), _player(2)],
                               sound_engine=SoundEngine(auto_init=False), rng=random.Random(1))
    large = fs.FishingMinigame(players=[_player(i) for i in range(1, 9)],
                               sound_engine=SoundEngine(auto_init=False), rng=random.Random(1))
    assert len(large.fish) > len(small.fish)
    for kind, species in fs.SPECIES.items():
        depths = [f.base_y for f in large.fish if f.kind == kind]
        assert depths and all(species.depth[0] <= y <= species.depth[1] for y in depths)
    assert fs.SPECIES[fs.SMALL].depth[0] < fs.SPECIES[fs.MEDIUM].depth[0] < fs.SPECIES[fs.BIG].depth[0]
    assert [fs.SPECIES[k].points for k in (fs.SMALL, fs.MEDIUM, fs.BIG, fs.BOOT)] == [1, 3, 6, 0]


def test_fish_swim_in_a_sine_and_wrap_around():
    game = _game()
    fish = _fish_at(game, fs.SMALL, 1330.0, 400.0)
    fish.vx, fish.amplitude = 100.0, 20.0
    heights = []
    for _ in range(500):
        game.update(0.01)
        heights.append(fish.y)
        assert -60.0 <= fish.x < 1340.0
    assert fish.x < 500.0
    assert min(heights) < 390.0 and max(heights) > 410.0


def test_rod_stays_on_its_own_dock():
    game = _game(8)
    angler = game.anglers["p1"]
    _move(game, 1, "left")
    _wait(game, 3.0)
    assert angler.x == pytest.approx(angler.min_x)
    _move(game, 1, "right")
    _wait(game, 3.0)
    assert angler.x == pytest.approx(angler.max_x) and angler.x < game.anglers["p2"].min_x
    _move(game, 1, "up")  # arriba solo suelta izquierda/derecha
    assert angler.move == 0


@pytest.mark.parametrize("held,expected", [
    (0.0, fs.MIN_DEPTH),
    (fs.CHARGE_TIME / 2, (fs.MIN_DEPTH + fs.MAX_DEPTH) / 2),
    (3.0, fs.MAX_DEPTH),
])
def test_longer_charge_casts_deeper(held, expected):
    game = _game()
    angler = _cast(game, held=held)
    assert angler.phase == fs.WAITING
    assert angler.depth == pytest.approx(expected, abs=4.0)
    _wait(game, 1.0)
    assert angler.hook_y == angler.depth
    assert game.drain_pings() == ["p1"]


def test_b_takes_the_hook_out_to_cast_again():
    game = _game()
    angler = _cast(game)
    assert _press(game, 1, "b")
    assert angler.phase == fs.AIMING
    assert not _press(game, 1, "b")


def test_fish_only_bite_near_the_hook_and_more_when_closer():
    game = _game(rng=random.Random(3))
    angler = _cast(game)
    _fish_at(game, fs.SMALL, angler.x + fs.BITE_RADIUS + 1, angler.depth)
    _wait(game, 5.0)
    assert angler.phase == fs.WAITING

    def bites(distance: float) -> int:
        count = 0
        for seed in range(200):
            trial = _game(rng=random.Random(seed))
            a = _cast(trial)
            _fish_at(trial, fs.SMALL, a.x + distance, a.depth)
            _wait(trial, 1.2)
            count += a.phase != fs.WAITING
        return count

    assert bites(0.0) > 2 * bites(fs.BITE_RADIUS * 0.8) > 0


def test_bite_vibrates_and_sounds_on_the_phone():
    game = _game()
    angler = _bite(game)
    assert angler.fish.owner == "p1"
    assert game.drain_haptics() == [("p1", fs.BITE_HAPTIC)]
    assert game.drain_sounds() == [("p1", "bump")]


def test_hooking_in_time_starts_reeling():
    game = _game()
    angler = _bite(game)
    _wait(game, fs.BITE_WINDOW - 0.03)
    assert _press(game, 1)
    assert angler.phase == fs.REELING


def test_late_hook_loses_the_fish():
    game = _game()
    angler = _bite(game)
    fish = angler.fish
    _wait(game, fs.BITE_WINDOW + 0.03)
    assert angler.phase == fs.WAITING
    assert angler.fish is None and fish.owner is None and fish.shy_until > game.elapsed
    assert angler.note == "¡Se escapó!"


@pytest.mark.parametrize("rtt,extra", [(0.1, 0.05), (2.0, 0.1)])
def test_wifi_delay_widens_the_window(rtt, extra):
    game = _game()
    angler = _bite(game)
    angler.player.rtt = rtt
    _wait(game, fs.BITE_WINDOW + extra - 0.02)
    assert _press(game, 1)
    assert angler.phase == fs.REELING


def test_mashing_a_scares_the_fish_away():
    game = _game()
    angler = _cast(game)
    _fish_at(game, fs.SMALL, angler.x, angler.depth)
    for _ in range(20):
        _press(game, 1)
        _release(game, 1)
        _wait(game, 0.3)
        assert angler.phase == fs.WAITING
    _wait(game, fs.SPOOK_TIME)
    assert angler.phase != fs.WAITING


@pytest.mark.parametrize("kind", [fs.SMALL, fs.MEDIUM, fs.BIG, fs.BOOT])
def test_reeling_at_a_steady_pace_lands_the_catch(kind):
    game = _game()
    angler = _hook(game, kind=kind)
    game.drain_haptics()
    _reel_in(game, angler)
    assert angler.phase == fs.CAUGHT and angler.catch == kind
    assert angler.points == fs.SPECIES[kind].points
    assert game.drain_haptics() == [("p1", fs.CATCH_HAPTIC)]
    assert fs.CATCH_HAPTIC != fs.BITE_HAPTIC
    # Vuelve al estanque otro pez igual, fuera de la vista al principio.
    assert [f.kind for f in game.fish] == [kind]
    assert game.fish[0].hidden_until > game.elapsed
    assert not _press(game, 1)
    _wait(game, fs.CAUGHT_TIME + 0.05)
    assert angler.phase == fs.AIMING


@pytest.mark.parametrize("kind", [fs.SMALL, fs.MEDIUM, fs.BIG, fs.BOOT])
def test_mashing_while_reeling_breaks_the_line(kind):
    game = _game()
    angler = _hook(game, kind=kind)
    game.drain_sounds()
    for _ in range(8):
        _press(game, 1)
        _wait(game, 0.12)
    assert angler.phase == fs.AIMING and angler.points == 0
    assert angler.note == "¡Se rompió!"
    assert game.drain_sounds() == [("p1", "hit")]
    assert not _press(game, 1)  # un momento sin poder lanzar
    _wait(game, fs.LOST_TIME)
    assert _press(game, 1)


def test_b_gives_slack_and_costs_line():
    game = _game()
    angler = _hook(game, kind=fs.BIG)
    _press(game, 1)
    tension, progress = angler.tension, angler.progress
    assert _press(game, 1, "b")
    assert angler.tension == pytest.approx(tension - fs.SLACK_TENSION)
    assert angler.progress == pytest.approx(progress - fs.SLACK_PROGRESS)


def test_tension_eases_and_an_idle_line_loses_the_fish():
    game = _game()
    angler = _hook(game, kind=fs.MEDIUM)
    fish = angler.fish
    _wait(game, 0.4)
    assert angler.tension < fs.START_TENSION and angler.progress < fs.START_PROGRESS
    _wait(game, 5.0)
    assert angler.phase != fs.REELING and fish.owner is None


def test_two_players_cannot_hook_the_same_fish():
    game = _game(2)
    first, second = game.anglers["p1"], game.anglers["p2"]
    for n in (1, 2):
        _press(game, n)
    _wait(game, 0.5)
    for n in (1, 2):
        _release(game, n)
    edge = first.right
    first.x, second.x = edge - 20, edge + 20
    fish = _fish_at(game, fs.SMALL, edge, first.depth)
    _wait(game, fs.MIN_BITE_DELAY + 0.2)  # los dos podrían tenerlo a tiro
    assert fish.owner == "p1" and first.fish is fish
    assert second.phase == fs.WAITING and second.fish is None


def test_ninety_seconds_end_the_match():
    game = _game()
    _wait(game, fs.DURATION - 0.1)
    assert not game.is_finished()
    _wait(game, 0.2)
    assert game.is_finished()
    assert not _press(game, 1)


def test_scores_by_points_with_ties_and_nothing_for_empty_nets():
    game = _game(5)
    for pid, points in {"p1": 3, "p2": 9, "p3": 3, "p4": 0, "p5": 1}.items():
        game.anglers[pid].points = points
    scores = {s.player.id: (s.rank, s.round_score) for s in game.get_scores()}
    assert scores == {"p2": (1, 100), "p1": (2, 60), "p3": (2, 60), "p5": (4, 20), "p4": (5, 0)}


def test_disconnect_releases_the_fish_and_ranks_last():
    game = _game(3)
    angler = _hook(game, 1)
    fish = angler.fish
    angler.points = 9
    game.disconnect_player("p1")
    assert fish.owner is None and angler.phase == fs.AIMING and not game.is_finished()
    _wait(game, 0.5)
    last = game.get_scores()[-1]
    assert (last.player.id, last.round_score) == ("p1", 0)
    _press(game, 1)  # vuelve a tener señal
    assert angler.connected
    game.disconnect_player("p1")
    game.disconnect_player("p2")
    assert game.is_finished()


def test_pause_drops_a_held_charge():
    game = _game()
    _press(game, 1)
    _wait(game, 0.5)
    game.on_pause()
    angler = game.anglers["p1"]
    assert angler.phase == fs.AIMING
    game.on_resume()
    assert not _release(game, 1)
    assert angler.phase == fs.AIMING


def test_pause_cancels_a_bite_but_keeps_the_reeling():
    game = _game(2)
    reeling = _hook(game, 2)
    biting = _bite(game, 1)
    fish, tension = biting.fish, reeling.tension
    game.on_pause()
    assert biting.phase == fs.WAITING and fish.owner is None
    assert reeling.phase == fs.REELING and reeling.tension == tension
    assert not _press(game, 2)
    assert _move(game, 1, "left")  # la cruceta sí se sigue registrando
    game.on_resume()
    assert _press(game, 2)


def test_release_lost_in_pause_does_not_leave_the_rod_charging():
    """Con el gestor real: en pausa los botones de quien no es capitán no llegan al juego."""
    pygame.init()
    state = LobbyState()
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    state.set_pause_listener(manager.toggle_pause)
    state.set_input_listener(manager.handle_input)
    capitan, other = state.add_player("Ana"), state.add_player("Luis")
    info = next(g for g in manager.minigame_manager.get_registered() if g.id == "fishing")
    manager.start_minigame(info, now=0.0)
    manager.start_game(now=0.0, players=state.snapshot())
    angler = manager.active_game.anglers[other.id]

    state.update_player_input(other.id, "press", button="a")
    assert angler.phase == fs.CHARGING
    state.trigger_pause(capitan.id)
    state.update_player_input(other.id, "release", button="a")
    state.update_player_input(capitan.id, "press", button="a")  # reanudar
    state.update_player_input(capitan.id, "release", button="a")
    assert manager.state == ScreenState.GAME and not manager.paused
    assert angler.phase == fs.AIMING
    state.update_player_input(other.id, "press", button="a")
    assert angler.phase == fs.CHARGING


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_eight_players_in_every_phase(size):
    pygame.init()
    game = fs.FishingMinigame(
        players=[_player(i) for i in range(1, 9)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(2),
    )
    phases = [fs.AIMING, fs.CHARGING, fs.WAITING, fs.BITE, fs.REELING, fs.CAUGHT]
    for angler, phase in zip(game.anglers.values(), phases):
        angler.phase = phase
        angler.depth = angler.hook_y = 450.0
        angler.catch = fs.BOOT
        if phase in (fs.BITE, fs.REELING):
            angler.fish = game.fish[0]
            angler.tension, angler.progress = 0.8, 0.5
    game.disconnect_player("p8")
    for fish in game.fish[1:]:
        fish.hidden_until = 1e9
    screen = pygame.Surface(size)
    screen.fill((0, 0, 0))
    game.render(screen, game.players, 0.0)
    s = size[0] / 1280
    # El estanque llega abajo del todo a las dos resoluciones.
    assert screen.get_at((int(20 * s), int(600 * s)))[:3] in (fs.WATER_DEEP_COLOR, fs.INK_DARK)
