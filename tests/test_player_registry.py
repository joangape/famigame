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
from src.state import Rejected, LobbyState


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
    with pytest.raises(Rejected) as info:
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


# --- Renombrar y borrar (TASK-036) -----------------------------------------


def _why(action, *args) -> str:
    with pytest.raises(Rejected) as info:
        action(*args)
    return info.value.reason


def test_rename_and_forget_persist_and_keep_other_data(tmp_path):
    path = tmp_path / "players.json"
    path.write_text('{"players": [{"name": "Ana", "wins": 3}, {"name": "Leo"}, {"name": "Mia"}]}')
    registry = PlayerRegistry(path)
    registry.rename("ana", "Anita")
    registry.forget("LEO")
    registry.forget("Nadie")
    assert registry.save()
    assert json.loads(path.read_text())["players"] == [{"name": "Anita", "wins": 3}, {"name": "Mia"}]


def test_player_renames_itself_to_a_free_name():
    state = LobbyState()
    away = state.add_player("Luis")
    state.remove_player(away.id)
    ana, leo = state.add_player("Ana"), state.add_player("Leo")

    assert _why(state.rename_player, ana.id, "LEO") == "name_taken"
    assert _why(state.rename_player, ana.id, "luis") == "name_taken"
    assert _why(state.rename_player, ana.id, "  ") == "empty_name"
    assert _why(state.rename_player, "nadie", "Eva") == "unknown_player"
    assert ana.name == "Ana"

    state.rename_player(ana.id, " aná ")  # su propio nombre, corregido
    assert ana.name == "aná"
    state.rename_player(ana.id, "Eva")
    assert state.registry.names() == ["Leo", "Eva", "Luis"]
    assert state.add_player("Ana").name == "Ana"  # el anterior queda libre
    assert leo.name == "Leo"


def test_only_the_captain_deletes_others_and_never_connected_ones():
    state = LobbyState()
    away = state.add_player("Luis")
    state.remove_player(away.id)
    captain, other = state.add_player("Ana"), state.add_player("Leo")

    assert _why(state.delete_known_player, other.id, "Luis") == "forbidden"
    assert _why(state.delete_known_player, "nadie", "Luis") == "forbidden"
    assert _why(state.delete_known_player, captain.id, "Leo") == "already_connected"
    assert _why(state.delete_known_player, captain.id, "Ana") == "already_connected"
    assert _why(state.delete_known_player, captain.id, "Eva") == "unknown_player"
    assert state.delete_known_player(captain.id, "luis") == "Luis"
    assert state.registry.names() == ["Leo", "Ana"]


def test_delete_self_leaves_and_passes_the_captaincy():
    state = LobbyState()
    events = []
    state.set_event_listener(lambda kind, player: events.append((kind, player.name)))
    captain, other = state.add_player("Ana"), state.add_player("Leo")
    assert state.delete_self(captain.id) == "Ana"
    assert state.registry.names() == ["Leo"]
    assert state.get_capitan_id() == other.id
    assert events[-1] == ("leave", "Ana")
    assert _why(state.delete_self, captain.id) == "unknown_player"


def test_nothing_is_managed_during_a_game():
    state = LobbyState()
    away = state.add_player("Luis")
    state.remove_player(away.id)
    captain = state.add_player("Ana")
    state.set_roster_locked(True)
    assert _why(state.rename_player, captain.id, "Eva") == "game_in_progress"
    assert _why(state.delete_known_player, captain.id, "Luis") == "game_in_progress"
    assert _why(state.delete_self, captain.id) == "game_in_progress"
    assert state.registry.names() == ["Ana", "Luis"]


def test_every_manage_rejection_has_a_message():
    from src.server import MANAGE_REJECTED_MESSAGES

    assert set(MANAGE_REJECTED_MESSAGES) == {
        "name_taken", "empty_name", "already_connected", "unknown_player", "game_in_progress", "forbidden",
    }


@pytest.mark.asyncio
async def test_websocket_rename_and_delete(tmp_path):
    path = tmp_path / "players.json"
    path.write_text('{"version": 1, "players": [{"name": "Luis"}]}')
    state = LobbyState(PlayerRegistry(path))
    async with TestClient(TestServer(create_app(state))) as client:
        outsider = await client.ws_connect("/ws")
        for request in ({"type": "delete_self"}, {"type": "delete_player", "name": "Luis"}, {"type": "rename", "name": "X"}):
            await outsider.send_json(request)  # sin entrar no se puede nada
        await outsider.send_json({"type": "watch_players"})
        assert [p["name"] for p in (await _next(outsider, "known_players"))["players"]] == ["Luis"]

        captain, other = await client.ws_connect("/ws"), await client.ws_connect("/ws")
        for ws, name in ((captain, "Ana"), (other, "Leo")):
            await ws.send_json({"type": "join", "name": name})
            await _next(ws, "joined")

        await other.send_json({"type": "delete_player", "name": "Luis"})
        rejection = await _next(other, "manage_rejected")
        assert rejection["reason"] == "forbidden" and rejection["message"]
        await other.send_json({"type": "rename", "name": 7})
        assert (await _next(other, "manage_rejected"))["reason"] == "empty_name"

        await captain.send_json({"type": "watch_players"})
        await _next(captain, "known_players")
        await captain.send_json({"type": "delete_player", "name": "Luis"})
        assert (await _next(captain, "player_deleted"))["name"] == "Luis"
        assert [p["name"] for p in (await _next(captain, "known_players"))["players"]] == ["Leo", "Ana"]

        await captain.send_json({"type": "rename", "name": "Eva"})
        assert (await _next(captain, "renamed"))["player"]["name"] == "Eva"
        while (await _next(other, "role_update"))["capitan_name"] != "Eva":
            pass

        # Quien se borra sale, y puede volver a entrar por la misma conexión.
        await captain.send_json({"type": "delete_self"})
        assert (await _next(captain, "self_deleted"))["name"] == "Eva"
        while not (await _next(other, "role_update"))["is_capitan"]:
            pass
        assert [p.name for p in state.snapshot()] == ["Leo"]
        await captain.send_json({"type": "join", "name": "Eva"})
        assert (await _next(captain, "joined"))["player"]["name"] == "Eva"
        for ws in (outsider, captain, other):
            await ws.close()
    assert PlayerRegistry(path).names() == ["Eva", "Leo"]
