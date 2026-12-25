from __future__ import annotations

import pygame
import pytest
from aiohttp.test_utils import TestClient, TestServer

from src.audio import SoundEngine
from src.screen_manager import HostScreenManager, ScreenState
from src.server import create_app
from src.state import JoinRejected, LobbyState


@pytest.fixture
def table():
    """Gestor y estado conectados como en main.py, con dos jugadores."""
    pygame.init()
    state = LobbyState()
    manager = HostScreenManager("http://x", sound_engine=SoundEngine(auto_init=False))
    manager.roster_lock_listener = state.set_roster_locked
    state.set_pause_listener(manager.toggle_pause)
    state.set_input_listener(manager.handle_input)
    state.set_event_listener(manager.handle_player_event)
    capitan, other = state.add_player("Ana"), state.add_player("Luis")
    manager.render(pygame.Surface((1280, 720)), state.snapshot(), 0.0)
    return manager, state, capitan, other


def _press(state, player, button="a"):
    state.update_player_input(player.id, "press", button=button)


def _move(state, player, direction):
    state.update_player_input(player.id, "direction_change", direction=direction)


def _to_select(manager, state, capitan):
    _press(state, capitan)
    manager.update(manager.lobby_renderer.launch_started_at + 0.6)
    assert manager.state == ScreenState.GAME_SELECT


def _play(manager, state, capitan):
    _press(state, capitan)  # elegir
    _press(state, capitan)  # saltar instrucciones
    manager.start_game(players=state.snapshot())
    assert manager.state == ScreenState.GAME


def test_captain_chooses_game(table):
    manager, state, capitan, other = table
    _to_select(manager, state, capitan)
    _move(state, other, "right")
    _press(state, other)
    assert manager.state == ScreenState.GAME_SELECT
    _move(state, capitan, "right")
    _press(state, capitan)
    assert manager.current_minigame.id == "disk_shooter"


def test_roster_is_locked_until_back_to_lobby(table):
    manager, state, capitan, other = table
    _to_select(manager, state, capitan)
    with pytest.raises(JoinRejected):
        state.add_player("Intruso")

    state.remove_player(other.id)
    back = state.add_player("Luis", known=True)
    assert (back.id, back.color) == (other.id, other.color)
    assert len(state.snapshot()) == 2

    _press(state, capitan, "b")
    assert manager.state == ScreenState.LOBBY
    assert state.add_player("Intruso") is not None


def _finish(game) -> None:
    if hasattr(game, "goals"):
        game.goals["left"] = 3  # el fútbol termina por goles, no por tiempo
    elif any(hasattr(game, attr) for attr in ("tanks", "holder_id", "wrestlers", "reactors", "snakes", "racers")):
        for player in game.players[1:]:  # tanques, patata, sumo...: queda uno
            game.disconnect_player(player.id)
    else:
        game.elapsed = 999.0


def test_podium_after_every_game_then_scores_reset(table):
    manager, state, capitan, other = table
    _to_select(manager, state, capitan)
    games = [g.id for g in manager.minigame_manager.get_registered()]
    assert len(games) == 17

    for i, game_id in enumerate(games):
        assert manager.select_renderer.selected_game.id == game_id
        _play(manager, state, capitan)
        _finish(manager.active_game)
        manager.update(1.0 + i)
        assert manager.state == ScreenState.RESULTS
        assert manager.is_final_round == (i == len(games) - 1)
        _press(state, capitan)
        if i == 0:
            _press(state, capitan, "b")
            assert manager.state == ScreenState.GAME_SELECT  # con puntos ya no se vuelve

    assert manager.state == ScreenState.PODIUM
    _press(state, capitan)
    assert manager.state == ScreenState.LOBBY
    assert manager.played_ids == set()
    assert manager.minigame_manager.get_player_score(capitan.id) == 0


def test_pause_freezes_game_and_resumes(table):
    manager, state, capitan, other = table
    assert state.trigger_pause(capitan.id) == "unavailable"
    _to_select(manager, state, capitan)
    _play(manager, state, capitan)

    assert state.trigger_pause(other.id) == "forbidden"
    _move(state, other, "up")
    assert state.trigger_pause(capitan.id) == "paused"

    before = manager.active_game.elapsed
    manager.update(5.0)
    assert manager.active_game.elapsed == before

    _press(state, other)  # no dispara ni hace dash
    assert manager.active_game.players_state[other.id].dash_cooldown_remaining == 0.0
    _move(state, other, "none")  # soltar durante la pausa sí cuenta
    assert manager.active_game.players_state[other.id].input_direction == "none"

    manager.render(pygame.Surface((1280, 720)), state.snapshot(), 5.0)
    _press(state, capitan)  # opción por defecto: reanudar
    assert not manager.paused and manager.state == ScreenState.GAME


@pytest.mark.parametrize(
    "steps,expected", [(1, ScreenState.COUNTDOWN), (2, ScreenState.LOBBY)]
)
def test_pause_restart_and_exit(table, steps, expected):
    manager, state, capitan, _ = table
    _to_select(manager, state, capitan)
    _play(manager, state, capitan)
    state.trigger_pause(capitan.id)
    for _ in range(steps):
        _move(state, capitan, "down")
    _press(state, capitan)

    assert manager.state == expected
    assert not manager.paused and manager.active_game is None
    if expected == ScreenState.LOBBY:
        assert state.add_player("Nuevo") is not None


def test_disconnect_while_paused_waits_for_resume(table):
    manager, state, capitan, other = table
    _to_select(manager, state, capitan)
    _play(manager, state, capitan)
    state.trigger_pause(capitan.id)
    state.remove_player(other.id)
    assert manager.state == ScreenState.GAME and manager.paused
    state.trigger_pause(capitan.id)
    manager.update(1.0)
    assert manager.state == ScreenState.RESULTS


@pytest.mark.asyncio
async def test_websocket_pause_and_rejection():
    state = LobbyState()
    state.set_pause_listener(lambda: True)
    async with TestClient(TestServer(create_app(state))) as client:

        async def _join():
            ws = await client.ws_connect("/ws")
            await ws.send_json({"type": "join"})
            return ws

        async def _next(ws, *types):
            while True:
                msg = await ws.receive_json(timeout=2)
                if msg["type"] in types:
                    return msg

        capitan = await _join()
        await _next(capitan, "joined")
        await capitan.send_json({"type": "pause"})
        assert (await _next(capitan, "pause_state"))["status"] == "paused"

        state.set_roster_locked(True)
        late = await _join()
        assert (await _next(late, "join_rejected"))["message"]
        assert len(state.snapshot()) == 1
        await capitan.close()
        await late.close()
