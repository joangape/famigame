from __future__ import annotations

import random

import pygame
import pytest

from src.audio import DEFAULT_SYNTH_GENERATORS, SoundEngine
from src.minigames import memory_race as mr
from src.screen_manager import HostScreenManager, ScreenState
from src.state import Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]


class _Sounds(SoundEngine):
    def __init__(self) -> None:
        super().__init__(auto_init=False)
        self.played: list[str] = []

    def play(self, name: str, volume: float = 1.0):
        self.played.append(name)


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 3, seed: int = 1) -> mr.MemoryRaceMinigame:
    return mr.MemoryRaceMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=_Sounds(), rng=random.Random(seed),
    )


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _until(game, phase: str) -> None:
    for _ in range(5000):
        if game.phase == phase:
            return
        game.update(0.01)
    raise AssertionError(f"no llegó a {phase}")


def _press(game, n: int, symbol: str) -> bool:
    player = game.racers[f"p{n}"].player
    if symbol in mr.BUTTON_SIGNALS:
        handled = game.handle_input(player, "press", button=symbol)
        game.handle_input(player, "release", button=symbol)
        return handled
    handled = game.handle_input(player, "direction_change", direction=symbol)
    game.handle_input(player, "direction_change", direction="none")
    return handled


def _repeat(game, n: int) -> None:
    for symbol in list(game.sequence):
        _press(game, n, symbol)


def _wrong(game, n: int) -> None:
    expected = game.sequence[game.racers[f"p{n}"].progress]
    _press(game, n, next(s for s in mr.SYMBOLS if s != expected))


def _round(game, *winners: int) -> None:
    """Juega una ronda entera: aciertan `winners` y el resto falla."""
    _until(game, "INPUT")
    for racer in list(game.racers.values()):
        if not racer.alive:
            continue
        number = racer.player.number
        _repeat(game, number) if number in winners else _wrong(game, number)
    _until(game, "RESULT")


def _ranks(game) -> dict[str, tuple[int, int]]:
    return {s.player.id: (s.rank, s.round_score) for s in game.get_scores()}


def test_every_symbol_has_its_own_synthesized_sound():
    waves = {tuple(DEFAULT_SYNTH_GENERATORS[f"memory_{s}"](8000)) for s in mr.SYMBOLS}
    assert len(waves) == len(mr.SYMBOLS) == 6


def test_sequence_grows_by_one_and_keeps_the_prefix():
    game = _game()
    previous: list[str] = []
    for round_number in range(1, 6):
        _round(game, 1, 2, 3)
        assert game.round == round_number == len(game.sequence)
        assert game.sequence[:-1] == previous
        assert set(game.sequence) <= set(mr.SYMBOLS)
        previous = list(game.sequence)
        _until(game, "SHOWING")


def test_shows_each_element_once_with_its_sound():
    game = _game()
    for _ in range(2):
        _round(game, 1, 2, 3)
        _until(game, "SHOWING")
    game.sequence[:] = ["up", "up", "a"]
    game.sound_engine.played.clear()
    seen: list[int | None] = []
    while game.phase == "SHOWING":
        if not seen or seen[-1] != game.shown_index():
            seen.append(game.shown_index())
        game.update(0.01)
    assert seen == [None, 0, None, 1, None, 2, None]  # los repetidos se distinguen
    assert game.sound_engine.played == ["memory_up", "memory_up", "memory_a", "countdown_go"]


def test_presses_while_showing_are_ignored():
    game = _game()
    assert not _press(game, 1, "a")
    _run(game, mr.LEAD_TIME + 0.1)
    assert not _press(game, 1, "up")
    assert game.racers["p1"].alive and game.racers["p1"].progress == 0


def test_completing_the_round_vibrates_and_failing_hits():
    game = _game()
    _until(game, "INPUT")
    _repeat(game, 1)
    _wrong(game, 2)
    assert game.drain_haptics() == [("p1", mr.COMPLETE_HAPTIC)]
    assert game.drain_sounds() == [("p2", "hit")]
    assert game.racers["p1"].cleared == 1 and not game.racers["p2"].alive
    assert not _press(game, 1, "a") and game.racers["p1"].alive  # ya había terminado
    assert not _press(game, 2, game.sequence[0])  # eliminado
    assert game.phase == "INPUT"


def test_only_leaving_the_center_counts_as_a_press():
    game = _game()
    _until(game, "INPUT")
    game.sequence[:] = ["up", "right", "right"]
    racer, player = game.racers["p1"], game.racers["p1"].player

    def move(direction):
        return game.handle_input(player, "direction_change", direction=direction)

    assert move("up")
    assert not move("right") and not move("left")  # deslizar no pulsa
    assert racer.progress == 1 and racer.alive
    assert not move("none")
    assert move("right")
    assert not move("right")  # repetido sin soltar
    move("none")
    assert move("right")
    assert game.completed(racer)


def test_direction_held_from_before_the_turn_does_not_count():
    game = _game()
    player = game.racers["p1"].player
    game.handle_input(player, "direction_change", direction="up")
    _until(game, "INPUT")
    assert not game.handle_input(player, "direction_change", direction="left")
    assert game.racers["p1"].alive and game.racers["p1"].progress == 0


def test_time_limit_grows_with_length_and_eliminates_the_slow():
    game = _game()
    _round(game, 1, 2, 3)
    _until(game, "INPUT")
    assert game.input_limit == mr.INPUT_BASE + 2 * mr.INPUT_PER_SYMBOL
    _repeat(game, 1)
    _repeat(game, 2)
    _press(game, 3, game.sequence[0])
    _run(game, game.input_limit - 0.05)
    assert game.phase == "INPUT" and game.racers["p3"].alive
    _run(game, 0.1)
    assert game.phase == "RESULT" and not game.racers["p3"].alive
    assert game.drain_sounds() == [("p3", "hit")]


def test_last_player_standing_wins():
    game = _game()
    _round(game, 1, 2)  # cae p3
    _until(game, "SHOWING")
    _round(game, 1)  # cae p2
    assert not game.is_finished()
    _run(game, mr.RESULT_TIME + 0.02)
    assert game.is_finished() and game.round == 2
    assert _ranks(game) == {"p1": (1, 100), "p2": (2, 60), "p3": (3, 40)}


def test_everyone_failing_the_same_round_ties():
    game = _game()
    _round(game, 1, 2)
    _until(game, "SHOWING")
    _round(game)
    _run(game, mr.RESULT_TIME + 0.02)
    assert game.is_finished()
    assert _ranks(game) == {"p1": (1, 100), "p2": (1, 100), "p3": (3, 40)}


def test_round_waits_for_the_last_survivor():
    game = _game(2)
    _until(game, "INPUT")
    _wrong(game, 1)
    _run(game, 0.5)
    assert game.phase == "INPUT"  # p2 aún tiene que completarla para ganar
    _repeat(game, 2)
    _until(game, "RESULT")
    assert _ranks(game) == {"p2": (1, 100), "p1": (2, 60)}


def test_solo_player_goes_on_until_failing():
    game = _game(1)
    _round(game, 1)
    _until(game, "SHOWING")
    assert game.round == 2
    _round(game)
    _run(game, mr.RESULT_TIME + 0.02)
    assert game.is_finished()


def test_match_is_capped():
    game = _game(2)
    for _ in range(mr.MAX_ROUNDS):
        _until(game, "SHOWING")
        _round(game, 1, 2)
    _run(game, mr.RESULT_TIME + 0.02)
    assert game.is_finished() and game.round == mr.MAX_ROUNDS
    assert _ranks(game) == {"p1": (1, 100), "p2": (1, 100)}


@pytest.mark.parametrize("phase", ["SHOWING", "INPUT", "RESULT"])
def test_disconnect_in_any_phase(phase):
    game = _game()
    if phase != "SHOWING":
        _until(game, "INPUT")
    if phase == "RESULT":
        _repeat(game, 1)
        _repeat(game, 2)
        _repeat(game, 3)
        _until(game, "RESULT")
    game.disconnect_player("p3")
    game.disconnect_player("p3")
    game.disconnect_player("nadie")
    assert not game.is_finished() and not _press(game, 3, "a")
    game.disconnect_player("p2")
    assert game.is_finished()
    assert _ranks(game)["p1"] == (1, 100)


def test_disconnected_player_no_longer_blocks_the_round():
    game = _game()
    _until(game, "INPUT")
    _repeat(game, 1)
    _repeat(game, 2)
    game.disconnect_player("p3")
    game.update(0.01)
    assert game.phase == "RESULT"
    assert _ranks(game)["p3"] == (3, 40)


def test_disconnect_after_a_fail_still_requires_completing_the_round():
    game = _game()
    _until(game, "INPUT")
    _wrong(game, 1)
    game.disconnect_player("p2")
    assert not game.is_finished()
    _wrong(game, 3)
    _until(game, "RESULT")
    _run(game, mr.RESULT_TIME + 0.02)
    assert game.is_finished()
    assert _ranks(game) == {"p1": (1, 100), "p3": (1, 100), "p2": (3, 40)}


def test_disconnect_recenters_the_dpad():
    game = _game()
    player = game.racers["p1"].player
    game.handle_input(player, "direction_change", direction="up")
    game.disconnect_player("p1")
    assert game.racers["p1"].held == "none"


def test_pause_while_showing_replays_from_the_start():
    game = _game()
    _run(game, mr.LEAD_TIME + 0.2)
    sequence = list(game.sequence)
    game.on_pause()
    game.on_resume()
    assert game.phase == "SHOWING" and game.phase_time == 0.0
    game.sound_engine.played.clear()
    _until(game, "INPUT")
    assert game.sequence == sequence
    assert game.sound_engine.played[0] == f"memory_{sequence[0]}"


def test_pause_while_repeating_shows_again_and_restarts_only_the_unfinished():
    game = _game()
    _round(game, 1, 2, 3)
    _until(game, "INPUT")
    _repeat(game, 1)
    _press(game, 2, game.sequence[0])
    _wrong(game, 3)
    game.on_pause()
    assert game.phase == "SHOWING"
    assert [r.progress for r in game.racers.values()][:2] == [2, 0]
    assert not _press(game, 2, game.sequence[0])  # en pausa no cuenta
    game.on_resume()
    _until(game, "INPUT")
    _repeat(game, 2)
    _until(game, "RESULT")
    assert game.round == 2 and game.racers["p2"].alive and not game.racers["p3"].alive


def test_pause_on_the_result_does_not_replay():
    game = _game()
    _round(game, 1, 2, 3)
    game.on_pause()
    game.on_resume()
    assert game.phase == "RESULT"


def test_clock_only_advances_with_update_and_stops_when_finished():
    game = _game()
    game.update(100.0)
    assert game.elapsed == pytest.approx(0.05)
    game.disconnect_player("p1")
    game.disconnect_player("p2")
    game.update(0.05)
    assert game.elapsed == pytest.approx(0.05)


def test_screen_manager_pause_and_disconnect():
    pygame.init()
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    players = [_player(1), _player(2)]
    players[0].is_capitan = True
    manager.start_minigame(mr.MEMORY_RACE_INFO, now=0.0)
    manager.start_game(now=0.0, players=players)
    game = manager.active_game
    for i in range(1, 300):
        manager.update(i * 0.02)
    assert game.phase == "INPUT"

    assert manager.toggle_pause() is True
    manager.handle_input(players[1], "direction_change", direction="up")
    assert game.phase == "SHOWING" and game.racers["p2"].held == "up"
    assert manager.toggle_pause() is False

    manager.disconnect_player("p2")
    assert manager.state == ScreenState.RESULTS


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    pygame.init()
    game = _game(8)
    screen = pygame.Surface(size)
    s = size[0] / 1280

    def pt(x, y):
        return int(x * s), int(y * s)

    def stage() -> bytes:
        rect = pygame.Rect(pt(0, 70), pt(1280, 330))
        return pygame.image.tobytes(screen.subsurface(rect), "RGB")

    def card_color(index):
        card = game.card_rect(index, s, pt)
        return screen.get_at((card.right - int(10 * s), card.y + int(10 * s)))[:3]

    for index in range(8):
        assert screen.get_rect().contains(game.card_rect(index, s, pt))

    _run(game, mr.LEAD_TIME + 0.1)
    shown = set()
    for symbol in mr.SYMBOLS:
        game.sequence[0] = symbol
        game.render(screen, game.players, 0.0)
        shown.add(stage())
    assert len(shown) == 6

    _until(game, "INPUT")
    game.render(screen, game.players, 0.0)
    before = stage()
    _repeat(game, 1)
    _wrong(game, 2)
    game.disconnect_player("p8")
    game.render(screen, game.players, 0.0)
    assert stage() == before  # repetir no revela nada en la tele
    assert card_color(0) == mr.ACCENT_MINT
    assert card_color(1) == mr.ACCENT_CORAL
    assert card_color(7) == mr.DOT_CREAM

    # Secuencia más larga posible: la tira y las casillas siguen cabiendo.
    game.sequence[:] = [mr.SYMBOLS[i % 6] for i in range(mr.MAX_ROUNDS)]
    game.phase = "RESULT"
    game.render(screen, game.players, 0.0)
    for x in (10, 1270):
        assert screen.get_at(pt(x, 312))[:3] not in (mr.INK_DARK,)
