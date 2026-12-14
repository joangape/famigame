from __future__ import annotations

import asyncio
import math
import random

from aiohttp.test_utils import TestClient, TestServer
import pygame
import pytest

from src import server
from src.audio import SoundEngine
from src.minigames import reflexes as rx
from src.screen_manager import HostScreenManager, ScreenState
from src.server import create_app
from src.state import LobbyState, Player

_COLORS = ["#FF5964", "#35A7FF", "#06D6A0", "#FFD166", "#9D4EDD", "#FF9F1C", "#F15BB5", "#00BBF9"]


def _player(n: int) -> Player:
    return Player(
        id=f"p{n}", number=n, name=f"Jugador {n}", color=_COLORS[(n - 1) % 8], shape="circle",
        connected_at=float(n), last_ping_at=0.0,
    )


def _game(n: int = 3, seed: int = 1) -> rx.ReflexesMinigame:
    return rx.ReflexesMinigame(
        players=[_player(i) for i in range(1, n + 1)],
        sound_engine=SoundEngine(auto_init=False), rng=random.Random(seed),
    )


def _run(game, seconds: float) -> None:
    for _ in range(int(round(seconds / 0.01))):
        game.update(0.01)


def _until(game, phase: str) -> None:
    for _ in range(2000):
        if game.phase == phase:
            return
        game.update(0.01)
    raise AssertionError(f"no llegó a {phase}")


def _signal(game, signal: str = "a") -> None:
    """Avanza hasta que aparece la señal pedida."""
    _until(game, "WAITING")
    game.signal = signal
    _until(game, "SIGNAL")


def _answer(game, n: int, entry: str) -> bool:
    player = game.reactors[f"p{n}"].player
    if entry in rx.BUTTON_SIGNALS:
        return game.handle_input(player, "press", button=entry)
    return game.handle_input(player, "direction_change", direction=entry)


def _rtt(game, n: int, seconds: float) -> None:
    game.reactors[f"p{n}"].player.rtt = seconds


@pytest.mark.parametrize("seed", range(10))
def test_eight_rounds_with_two_traps_never_first(seed):
    deck = _game(seed=seed)._deck
    assert len(deck) == 8 and deck.count(rx.TRAP) == 2
    assert deck[0] != rx.TRAP
    assert set(deck) <= set(rx.SIGNALS) | {rx.TRAP}


@pytest.mark.parametrize("seed", range(5))
def test_signal_appears_after_random_wait(seed):
    game = _game(seed=seed)
    _until(game, "SIGNAL")
    assert rx.WAIT_MIN - 0.02 <= game.signal_at <= rx.WAIT_MAX + 0.02


@pytest.mark.parametrize("signal", rx.SIGNALS)
def test_first_correct_answer_wins_the_round(signal):
    game = _game()
    _signal(game, signal)
    _run(game, 0.3)
    assert _answer(game, 2, signal)
    _run(game, 0.2)
    _answer(game, 1, signal)
    _run(game, 0.2)
    _answer(game, 3, signal)
    game.update(0.01)

    assert game.phase == "RESULT" and game.winner_id == "p2"
    assert game.reactors["p2"].wins == 1
    assert game.answers["p2"].time == pytest.approx(0.3)
    assert game.answers["p1"].time == pytest.approx(0.5)
    assert game.drain_haptics() == [("p2", rx.WIN_HAPTIC)]


def test_wrong_answer_disqualifies_for_the_round_only():
    game = _game()
    _signal(game, "up")
    _run(game, 0.2)
    _answer(game, 1, "left")
    assert not _answer(game, 1, "up")  # ya no puede corregir
    assert game.drain_sounds() == [("p1", "hit")]
    _run(game, 0.2)
    _answer(game, 2, "up")
    _until(game, "RESULT")
    assert game.winner_id == "p2"

    _signal(game, "b")
    _run(game, 0.2)
    _answer(game, 1, "b")
    _until(game, "RESULT")
    assert game.winner_id == "p1"


def test_early_press_disqualifies():
    game = _game()
    assert _answer(game, 1, "a")
    assert game.answers["p1"].time is None
    assert game.drain_sounds() == [("p1", "hit")]
    _signal(game, "a")
    assert not _answer(game, 1, "a")
    _run(game, 0.4)
    _answer(game, 2, "a")
    _until(game, "RESULT")
    assert game.winner_id == "p2"


def test_everyone_early_skips_the_signal():
    game = _game()
    for n in (1, 2, 3):
        _answer(game, n, "b")
    game.update(0.01)
    assert game.phase == "RESULT" and game.winner_id is None


def test_releases_and_centering_are_not_answers():
    game = _game()
    player = game.reactors["p1"].player
    assert not game.handle_input(player, "release", button="a")
    assert not game.handle_input(player, "direction_change", direction="none")
    assert not game.handle_input(player, "press", button="z")
    assert not game.handle_input(_player(9), "press", button="a")
    assert game.answers == {}


def test_trap_punishes_any_press_and_has_no_winner():
    game = _game()
    _signal(game, rx.TRAP)
    _run(game, 0.3)
    _answer(game, 1, "a")
    _answer(game, 2, "down")
    _until(game, "RESULT")
    assert game.winner_id is None
    assert game.drain_sounds() == [("p1", "hit"), ("p2", "hit")]
    assert game._outcome(game.reactors["p1"])[0] == "¡Picó!"
    assert game._outcome(game.reactors["p3"])[0] == "¡Aguantó!"


def test_nobody_answers_and_the_round_times_out():
    game = _game()
    _signal(game)
    _run(game, rx.SIGNAL_TIME - 0.05)
    assert game.phase == "SIGNAL"
    _run(game, rx.MAX_COMPENSATION + 0.1)
    assert game.phase == "RESULT" and game.winner_id is None


def test_latency_compensation_beats_arrival_order():
    game = _game()
    _rtt(game, 2, 0.16)  # 80 ms de ida
    _rtt(game, 1, 0.01)
    _signal(game)
    _run(game, 0.30)
    _answer(game, 1, "a")  # llega antes: 0,295 s
    _run(game, 0.05)
    _answer(game, 2, "a")  # llega después, pero reaccionó en 0,27 s
    _until(game, "RESULT")
    assert game.winner_id == "p2"
    assert game.answers["p2"].time == pytest.approx(0.27)
    assert game.answers["p1"].time == pytest.approx(0.295)


def test_latency_compensation_is_capped():
    player = _player(1)
    assert rx.ReflexesMinigame.compensation(player) == 0.0  # sin medida
    player.rtt = 0.06
    assert rx.ReflexesMinigame.compensation(player) == pytest.approx(0.03)
    player.rtt = 30.0
    assert rx.ReflexesMinigame.compensation(player) == rx.MAX_COMPENSATION
    player.rtt = -1.0
    assert rx.ReflexesMinigame.compensation(player) == 0.0


def test_press_sent_before_the_signal_is_early_even_if_it_arrives_after():
    game = _game()
    _rtt(game, 1, 0.16)
    _signal(game)
    _run(game, 0.05)
    _answer(game, 1, "a")
    assert game.answers["p1"].time is None


def test_late_answer_within_the_margin_still_counts():
    game = _game()
    _rtt(game, 1, 0.2)
    _signal(game)
    _run(game, rx.SIGNAL_TIME + 0.05)
    assert _answer(game, 1, "a")
    assert not _answer(game, 2, "a")  # sin retardo que descontar, ya es tarde
    _until(game, "RESULT")
    assert game.winner_id == "p1"


def test_clock_only_advances_with_update():
    game = _game()
    _signal(game)
    _run(game, 0.25)
    game.update(100.0)  # un parón del host no cuenta más que un fotograma
    _answer(game, 1, "a")
    assert game.answers["p1"].time == pytest.approx(0.30)


def test_game_ends_after_eight_rounds_requesting_pings():
    game = _game()
    assert game.drain_pings() == ["p1", "p2", "p3"]
    pings = 3
    for _ in range(20000):
        game.update(0.01)
        pings += len(game.drain_pings())
        if game.is_finished():
            break
    assert game.is_finished() and game.round == 8
    assert pings == 8 * 3
    elapsed = game.elapsed
    game.update(0.05)
    assert game.elapsed == elapsed and not _answer(game, 1, "a")


def test_scores_by_wins_then_mean_time():
    game = _game(6)
    stats = [(1, [0.5]), (3, [0.4]), (1, [0.3]), (0, [0.2]), (0, []), (0, [])]
    for reactor, (wins, times) in zip(game.reactors.values(), stats):
        reactor.wins, reactor.times = wins, times
    scores = game.get_scores()
    assert [s.player.id for s in scores] == ["p2", "p3", "p1", "p4", "p5", "p6"]
    assert [s.round_score for s in scores] == [100, 60, 40, 20, 0, 0]
    assert [s.rank for s in scores] == [1, 2, 3, 4, 5, 5]


def test_disconnect_stops_waiting_for_that_player():
    game = _game()
    _signal(game)
    _run(game, 0.3)
    _answer(game, 1, "a")
    _answer(game, 2, "a")
    game.disconnect_player("p3")
    game.update(0.01)
    assert game.phase == "RESULT" and not game.is_finished()
    assert game._outcome(game.reactors["p3"])[0] == "Sin señal"


def test_player_who_reconnects_plays_again():
    game = _game()
    game.disconnect_player("p3")
    game.disconnect_player("p9")
    _signal(game)
    _run(game, 0.3)
    assert _answer(game, 3, "a")
    assert game.reactors["p3"].connected


def test_disconnect_down_to_one_player_finishes():
    game = _game()
    game.disconnect_player("p1")
    assert not game.is_finished()
    game.disconnect_player("p2")
    assert game.is_finished()
    assert len(game.get_scores()) == 3


def test_pause_voids_the_visible_signal():
    game = _game()
    _answer(game, 3, "a")  # adelantado: sigue fuera
    _signal(game)
    _run(game, 0.3)
    _answer(game, 1, "a")
    game.on_pause()
    assert game.phase == "WAITING" and list(game.answers) == ["p3"]
    assert not _answer(game, 2, "up")  # en pausa la cruceta no cuenta
    assert "p2" not in game.answers
    game.on_resume()
    _signal(game)
    _run(game, 0.3)
    _answer(game, 2, "a")
    _until(game, "RESULT")
    assert game.round == 1 and game.winner_id == "p2"
    assert game.reactors["p1"].times == []


def test_screen_manager_pause_ignores_presses_and_sends_pings():
    pygame.init()
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    pinged: list[str] = []
    manager.ping_listener = pinged.append
    players = [_player(1), _player(2)]
    players[0].is_capitan = True
    manager.start_minigame(rx.REFLEXES_INFO, now=0.0)
    manager.start_game(now=0.0, players=players)
    manager.update(0.02)
    assert pinged == ["p1", "p2"]

    assert manager.toggle_pause() is True
    manager.handle_input(players[1], "direction_change", direction="up")
    assert manager.active_game.answers == {}
    assert manager.toggle_pause() is False
    manager.handle_input(players[1], "direction_change", direction="up")
    assert "p2" in manager.active_game.answers

    manager.disconnect_player("p2")
    assert manager.state == ScreenState.RESULTS


def test_rtt_keeps_the_best_recent_sample_and_resets_on_rejoin():
    state = LobbyState()
    player = state.add_player("Ana")
    state.add_player("Luis")
    for rtt in (0.3, 0.02, 0.2):
        state.record_rtt(player.id, rtt)
    assert player.rtt == 0.02
    for _ in range(8):
        state.record_rtt(player.id, 0.1)
    assert player.rtt == 0.1
    state.record_rtt("nadie", 0.1)

    state.set_roster_locked(True)
    state.remove_player(player.id)
    back = state.add_player("Ana", previous_id=player.id)
    assert back.rtt is None


def test_send_ping_rtt_needs_listener_and_player():
    state = LobbyState()
    player = state.add_player("Ana")
    assert not state.send_ping_rtt(player.id)
    seen: list[str] = []
    state.set_ping_listener(seen.append)
    assert state.send_ping_rtt(player.id) and not state.send_ping_rtt("nadie")
    assert seen == [player.id]


@pytest.mark.asyncio
async def test_websocket_ping_rtt_echo_is_measured_once(monkeypatch):
    monkeypatch.setattr(server, "PING_SPACING", 0.0)
    state = LobbyState()
    measured: list[tuple[str, float]] = []
    record = state.record_rtt
    state.record_rtt = lambda pid, rtt: (measured.append((pid, rtt)), record(pid, rtt))

    async def _next(ws, kind: str) -> dict:
        while True:
            data = await asyncio.wait_for(ws.receive_json(), timeout=1.0)
            if data["type"] == kind:
                return data

    async with TestClient(TestServer(create_app(state))) as client:
        ws = await client.ws_connect("/ws")
        await ws.send_json({"type": "join", "name": "Ana"})
        player_id = (await _next(ws, "joined"))["player"]["id"]

        assert state.send_ping_rtt(player_id)
        ids = [(await _next(ws, "ping_rtt"))["id"] for _ in range(server.PING_BURST)]
        for bogus in (999999, "1", {"id": 1}, None):
            await ws.send_json({"type": "ping_rtt", "id": bogus})
        await ws.send_json({"type": "ping_rtt", "id": ids[0]})
        await ws.send_json({"type": "ping_rtt", "id": ids[0]})  # repetido: no cuenta
        await ws.send_json({"type": "ping"})
        await _next(ws, "pong")

        assert [pid for pid, _ in measured] == [player_id]
        assert 0.0 <= measured[0][1] < server.PING_TIMEOUT
        assert state.snapshot()[0].rtt == measured[0][1]
        await ws.close()


def test_web_controller_echoes_ping_rtt():
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / "src/web/app.js").read_text(encoding="utf-8")
    assert 'data.type === "ping_rtt"' in js
    assert 'sendWs({ type: "ping_rtt", id: data.id })' in js


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_render_with_eight_players(size):
    pygame.init()
    game = _game(8)
    screen = pygame.Surface(size)
    scale = size[0] / 1280

    def pixel(x, y):
        return screen.get_at((int(x * scale), int(y * scale)))[:3]

    _answer(game, 8, "a")
    game.render(screen, game.players, 0.0)
    assert pixel(470, 390) == rx.DOT_CREAM  # tarjeta en espera

    symbols = set()
    for signal in rx.SIGNALS + (rx.TRAP,):
        game.signal, game.phase = signal, "SIGNAL"
        game.render(screen, game.players, 0.0)
        assert pixel(470, 390) == rx.CARD_WHITE
        card = pygame.Rect(int(490 * scale), int(240 * scale), int(300 * scale), int(300 * scale))
        symbols.add(pygame.image.tobytes(screen.subsurface(card), "RGB"))
    assert len(symbols) == 7  # cada señal se distingue

    game.phase, game.answers = "WAITING", {}
    _signal(game)
    _run(game, 0.3)
    for n in (1, 2, 3):
        _answer(game, n, "a")
    _answer(game, 4, "b")
    game.disconnect_player("p5")
    _until(game, "RESULT")
    game.render(screen, game.players, 1.0)
    # Octava fila (segunda columna, abajo) dentro de la pantalla.
    assert pixel(700, 250 + 3 * 98 + 8) == rx.CARD_WHITE
    assert math.isfinite(game.reactors["p1"].mean_time)
