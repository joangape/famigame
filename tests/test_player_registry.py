from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

import main
from src import player_registry
from src.player_registry import PlayerRegistry, clean_name, name_key
from src.server import create_app
from src.state import JoinRejected, LobbyState


def _saved(path: Path) -> list[str]:
    return [p["name"] for p in json.loads(path.read_text(encoding="utf-8"))["players"]]


# --- Nombres ---------------------------------------------------------------


@pytest.mark.parametrize(
    "a,b,same",
    [
        ("José", " jose ", True),
        ("JOSÉ", "jose\u0301", True),
        ("Ana  Mari", "ana mari", True),
        ("Ana\u200b", "Ana", True),
        ("Peña", "Pena", False),
        ("PEÑA", "pen\u0303a", True),
        ("Ana", "Anna", False),
        ("Anamari", "Ana Mari", False),
    ],
)
def test_name_comparison(a, b, same):
    assert (name_key(a) == name_key(b)) is same


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("  José ", "José"),
        ("SuperLongPlayerName", "SuperLongPlayerN"),
        ("123456789012345 7", "123456789012345"),
        ("Ana\n\tMari", "Ana Mari"),
        ("   ", ""),
        ("\u200b", ""),
        ("Ana\ud83d", "Ana"),
        ("🦊", "🦊"),
    ],
)
def test_clean_name(raw, expected):
    assert clean_name(raw) == expected


# --- Persistencia ----------------------------------------------------------


def test_names_survive_a_restart_most_recent_first(tmp_path):
    path = tmp_path / "sub" / "players.json"
    registry = PlayerRegistry(path)
    for name in ("Ana", "Peña", "Luis"):
        registry.remember(name)
    registry.remember("ana")  # vuelve: conserva cómo se registró
    assert registry.save()
    assert _saved(path) == ["Ana", "Luis", "Peña"]
    assert PlayerRegistry(path).names() == ["Ana", "Luis", "Peña"]
    assert os.listdir(path.parent) == ["players.json"]


def test_unknown_fields_are_kept(tmp_path):
    path = tmp_path / "players.json"
    path.write_text('{"version": 1, "extra": 5, "players": [{"name": "A"}, {"name": "B", "wins": 3}]}')
    registry = PlayerRegistry(path)
    registry.remember("b")
    registry.save()
    data = json.loads(path.read_text())
    assert data == {"version": 1, "extra": 5, "players": [{"name": "B", "wins": 3}, {"name": "A"}]}


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b"[]",
        b"null",
        b"\xff\xfe\x00",
        b"{}",
        b'{"players": ""}',
        b'{"players": {"name": "A"}}',
        b'{"players": ["A"]}',
        b'{"players": [{"name": 3}]}',
        b'{"players": [{"name": " "}]}',
        b'{"players": [{"name": "A"}, {"name": "a"}]}',
    ],
)
def test_damaged_file_is_set_aside(tmp_path, content):
    path = tmp_path / "players.json"
    (tmp_path / "players.json.corrupt-1").write_bytes(b"anterior")
    path.write_bytes(content)
    registry = PlayerRegistry(path)
    assert registry.names() == []
    assert (tmp_path / "players.json.corrupt-1").read_bytes() == b"anterior"
    assert (tmp_path / "players.json.corrupt-2").read_bytes() == content
    registry.remember("Ana")
    assert registry.save()
    assert _saved(path) == ["Ana"]


def test_unreadable_file_is_never_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "players.json"
    path.write_text('{"players": [{"name": "Ana"}]}')

    def _fail(self):
        raise PermissionError("no")

    monkeypatch.setattr(Path, "read_bytes", _fail)
    registry = PlayerRegistry(path)
    registry.remember("Luis")
    registry.save()
    assert _saved(path) == ["Ana"]


def test_failed_save_keeps_the_old_file_and_retries(tmp_path, monkeypatch):
    path = tmp_path / "players.json"
    registry = PlayerRegistry(path)
    registry.remember("Ana")
    registry.save()
    registry.remember("Luis")
    with monkeypatch.context() as patch:
        patch.setattr(player_registry.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("llena")))
        assert not registry.save()
    assert _saved(path) == ["Ana"]
    assert registry.names() == ["Luis", "Ana"]
    assert registry.save()
    assert _saved(path) == ["Luis", "Ana"]


def test_default_file_is_outside_the_code(monkeypatch):
    monkeypatch.delenv("XDG_DATA_HOME")
    path = main.parse_args([]).players_file
    assert Path(main.__file__).resolve().parent not in path.resolve().parents


# --- Reglas de entrada -----------------------------------------------------


def _reason(state, name, known=False) -> str:
    with pytest.raises(JoinRejected) as info:
        state.add_player(name, known=known)
    return info.value.reason


def test_new_name_must_be_free_even_if_that_player_is_away():
    state = LobbyState()
    player = state.add_player("José")
    assert _reason(state, " jose ") == "name_taken"
    state.remove_player(player.id)
    assert _reason(state, "JOSE") == "name_taken"
    assert state.add_player("jose", known=True).name == "José"


def test_known_player_rejections():
    state = LobbyState()
    assert _reason(state, "Ana", known=True) == "unknown_player"
    assert _reason(state, "", known=True) == "unknown_player"
    state.add_player("Ana")
    assert _reason(state, "Ana", known=True) == "already_connected"
    assert state.known_players() == [{"name": "Ana", "connected": True}]
    assert len(state.snapshot()) == 1


def test_generic_name_is_free_and_gets_registered():
    state = LobbyState()
    state.add_player("jugador 1")
    assert state.registry.suggest_name() == "Jugador 2"
    assert state.add_player("").name == "Jugador 2"
    assert state.registry.names() == ["Jugador 2", "jugador 1"]
    assert state.registry.suggest_name() == "Jugador 3"


def test_during_a_game_only_its_players_return():
    state = LobbyState()
    old = state.add_player("Vieja")
    state.remove_player(old.id)
    ana, luis = state.add_player("Ana"), state.add_player("Luis")
    state.set_roster_locked(True)
    state.remove_player(ana.id)

    assert _reason(state, "Nuevo") == "game_in_progress"
    assert _reason(state, "") == "game_in_progress"
    assert _reason(state, "Vieja", known=True) == "game_in_progress"
    assert _reason(state, "Luis", known=True) == "already_connected"
    assert _reason(state, "Ana") == "name_taken"
    assert "Nuevo" not in state.registry.names()

    assert state.add_player("Ana", known=True) is ana
    assert _reason(state, "Ana", known=True) == "already_connected"


# --- Protocolo -------------------------------------------------------------


async def _next(ws, kind: str) -> dict:
    while True:
        msg = await ws.receive_json(timeout=2)
        if msg["type"] == kind:
            return msg


@pytest.mark.asyncio
async def test_websocket_list_is_kept_up_to_date_and_names_are_saved(tmp_path):
    path = tmp_path / "players.json"
    async with TestClient(TestServer(create_app(LobbyState(PlayerRegistry(path))))) as client:
        watcher = await client.ws_connect("/ws")
        await watcher.send_json({"type": "watch_players"})
        assert await _next(watcher, "known_players") == {
            "type": "known_players",
            "players": [],
            "suggested_name": "Jugador 1",
        }

        phone = await client.ws_connect("/ws")
        await phone.send_json({"type": "join", "name": "Jugador 1", "known": False})
        await _next(phone, "joined")
        update = await _next(watcher, "known_players")
        assert update["players"] == [{"name": "Jugador 1", "connected": True}]
        assert update["suggested_name"] == "Jugador 2"

        # Rechazado con la lista al día, y puede volver a probar sin reconectar.
        await watcher.send_json({"type": "join", "name": "Jugador 1"})
        await _next(watcher, "known_players")
        rejection = await _next(watcher, "join_rejected")
        assert rejection["reason"] == "name_taken" and "Jugador 1" in rejection["message"]
        await watcher.send_json({"type": "join", "name": "Jugador 1", "known": True})
        assert (await _next(watcher, "join_rejected"))["reason"] == "already_connected"

        await phone.close()
        while (await _next(watcher, "known_players"))["players"][0]["connected"]:
            pass
        await watcher.send_json({"type": "join", "name": "Jugador 1", "known": True})
        assert (await _next(watcher, "joined"))["player"]["name"] == "Jugador 1"
        await watcher.close()
    assert PlayerRegistry(path).names() == ["Jugador 1"]


@pytest.mark.asyncio
async def test_websocket_plays_even_if_saving_fails(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    registry = PlayerRegistry()
    registry._path = blocker / "players.json"  # su carpeta no se puede crear
    async with TestClient(TestServer(create_app(LobbyState(registry)))) as client:
        ws = await client.ws_connect("/ws")
        await ws.send_json({"type": "join", "name": "{Ana}"})
        assert (await _next(ws, "joined"))["player"]["name"] == "{Ana}"
        await ws.close()
    assert not registry.save()


def test_names_with_braces_do_not_break_the_rejection():
    from src.server import JOIN_REJECTED_MESSAGES

    assert "{x}" in JOIN_REJECTED_MESSAGES["name_taken"].format(name="{x}")
