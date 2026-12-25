from __future__ import annotations

import argparse
import errno
from pathlib import Path
import re
import socket
import sys
import time

import pygame

from src.audio import get_sound_engine
from src.boot_intro import BootIntro
from src.host_ui import HostScreenManager, LobbyRenderer
from src.network import (
    HOTSPOT_IP,
    NetworkSetup,
    describe_network,
    can_manage_network,
)
from src.player_registry import PlayerRegistry, default_players_file
from src.server import get_local_ip, start_background_server
from src.state import LobbyState, Player

TOGGLE_FULLSCREEN_EVENT = pygame.event.custom_type()


def parse_resolution(res_str: str) -> tuple[int, int]:
    m = re.match(r"^(\d+)x(\d+)$", res_str.strip())
    if not m:
        raise argparse.ArgumentTypeError(
            f"Invalid resolution format: '{res_str}'. Expected 'WIDTHxHEIGHT' (e.g. 1920x1080)."
        )
    w, h = int(m.group(1)), int(m.group(2))
    if w < 960 or h < 540:
        raise argparse.ArgumentTypeError(
            f"Resolution {w}x{h} too small. Minimum supported resolution is 960x540."
        )
    return w, h


def find_free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


def is_raspberry_pi(model_file: Path = Path("/proc/device-tree/model")) -> bool:
    try:
        return "Raspberry Pi" in model_file.read_text(errors="ignore")
    except OSError:
        return False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Famigame - Lobby Host")
    parser.add_argument("--port", type=int, default=8080, help="HTTP/WS server port")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Bind host address")
    parser.add_argument("--fullscreen", action="store_true", help="Launch in fullscreen mode")
    parser.add_argument(
        "--resolution",
        type=str,
        default="1280x720",
        help="Display resolution WIDTHxHEIGHT (e.g. 1280x720, 1920x1080)",
    )
    parser.add_argument(
        "--fhd",
        action="store_true",
        help="Shortcut for 1920x1080 resolution",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=0,
        help="Run for N frames then exit cleanly (0 = run indefinitely)",
    )
    parser.add_argument(
        "--debug-gamepad",
        action="store_true",
        help="Print controller input signals to console in real time",
    )
    parser.add_argument(
        "--mute",
        action="store_true",
        help="Launch host with all audio muted",
    )
    parser.add_argument(
        "--volume",
        type=int,
        default=100,
        help="Master volume percentage (0-100, default: 100)",
    )
    parser.add_argument(
        "--no-wifi-setup",
        action="store_true",
        help="Do not touch the WiFi (by default the famigame_wifi hotspot is created if there is no network)",
    )
    parser.add_argument(
        "--players-file",
        type=Path,
        default=default_players_file(),
        help="File where known players are remembered (default: %(default)s)",
    )
    parser.add_argument(
        "--intro",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Play the boot animation before the lobby (default: only in fullscreen)",
    )
    args = parser.parse_args(argv)
    if args.intro is None:
        args.intro = args.fullscreen
    if args.fhd:
        args.resolution = "1920x1080"
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        res_w, res_h = parse_resolution(args.resolution)
    except argparse.ArgumentTypeError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 2

    state = LobbyState(PlayerRegistry(args.players_file))
    # En la Pi el juego ocupa siempre toda la pantalla: no hay ventana a la que cambiar.
    state.fullscreen_available = not is_raspberry_pi()

    actual_port = args.port
    try:
        start_background_server(state, host=args.host, port=actual_port)
    except OSError as err:
        if err.errno != errno.EADDRINUSE:
            raise
        actual_port = find_free_port(args.host)
        start_background_server(state, host=args.host, port=actual_port)
        print(f"Puerto {args.port} ocupado: se usa el {actual_port}.", file=sys.stderr)

    url = f"http://{get_local_ip()}:{actual_port}"

    pygame.init()
    flags = pygame.FULLSCREEN if args.fullscreen else 0
    screen = pygame.display.set_mode((res_w, res_h), flags)
    pygame.display.set_caption("Famigame - Lobby")
    if args.fullscreen:
        pygame.mouse.set_visible(False)

    sound_engine = get_sound_engine()
    if args.mute:
        sound_engine.set_muted(True)
    sound_engine.set_master_volume(max(0, min(100, args.volume)) / 100.0)

    manager = HostScreenManager(url, sound_engine=sound_engine)
    manager.haptic_listener = state.send_haptic
    manager.roster_lock_listener = state.set_roster_locked
    state.set_pause_listener(manager.toggle_pause)
    manager.sound_listener = state.send_sound
    manager.ping_listener = state.send_ping_rtt

    def _on_player_event(event_type: str, player: Player) -> None:
        sound_engine.play(event_type)
        manager.handle_player_event(event_type, player)
        if event_type == "leave" and not state.snapshot():
            manager.reset_to_lobby()

    state.set_event_listener(_on_player_event)

    intro = BootIntro((res_w, res_h), sound_engine) if args.intro else None

    def _intro_running() -> bool:
        return intro is not None and not intro.finished

    network_setup = None
    if not args.no_wifi_setup and can_manage_network():

        def _build_url(hotspot: bool) -> str:
            return f"http://{HOTSPOT_IP if hotspot else get_local_ip()}:{actual_port}"

        network_setup = NetworkSetup()
        manager.wait_for_network(network_setup, _build_url)
        network_setup.start()
    else:
        manager.lobby_renderer.network = describe_network()

    def _on_input(player: Player, action: str, direction: str | None, button: str | None) -> None:
        if args.debug_gamepad:
            if action == "direction_change":
                print(f"🎮 [GAMEPAD] {player.name} ({player.id}) | direction -> {direction}", flush=True)
            elif action in ("press", "release"):
                print(f"🎮 [GAMEPAD] {player.name} ({player.id}) | button {button.upper() if button else '?'} -> {action}", flush=True)
            else:
                print(f"🎮 [GAMEPAD] {player.name} ({player.id}) | {action} (dir={direction}, btn={button})", flush=True)
        if _intro_running():
            if action == "press":
                intro.skip()
            return
        manager.handle_input(player, action, direction, button)

    state.set_input_listener(_on_input)
    if args.debug_gamepad:
        print("🎮 Gamepad debug mode active: listening for controller signals...", flush=True)

    def _on_fullscreen_toggle() -> None:
        try:
            pygame.event.post(pygame.event.Event(TOGGLE_FULLSCREEN_EVENT))
        except Exception:
            pass

    state.set_fullscreen_listener(_on_fullscreen_toggle)

    def _get_active_capitan() -> Player:
        for p in state.snapshot():
            if p.is_capitan:
                return p
        return Player(
            id="host",
            number=0,
            name="Host",
            color="#FFFFFF",
            shape="star",
            connected_at=0.0,
            last_ping_at=0.0,
            is_capitan=True,
        )

    clock = pygame.time.Clock()
    frames_rendered = 0
    running = True

    while running:
        now = time.time()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == TOGGLE_FULLSCREEN_EVENT:
                try:
                    pygame.display.toggle_fullscreen()
                except pygame.error:
                    pass
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                elif event.key in (pygame.K_f, pygame.K_F11):
                    pygame.display.toggle_fullscreen()
                elif _intro_running():
                    intro.skip()
                elif event.key == pygame.K_p:
                    manager.toggle_pause()
                elif event.key == pygame.K_UP:
                    manager.handle_input(_get_active_capitan(), "direction_change", direction="up")
                elif event.key == pygame.K_DOWN:
                    manager.handle_input(_get_active_capitan(), "direction_change", direction="down")
                elif event.key == pygame.K_LEFT:
                    manager.handle_input(_get_active_capitan(), "direction_change", direction="left")
                elif event.key == pygame.K_RIGHT:
                    manager.handle_input(_get_active_capitan(), "direction_change", direction="right")
                elif event.key in (pygame.K_RETURN, pygame.K_SPACE):
                    manager.handle_input(_get_active_capitan(), "press", button="a")
                elif event.key in (pygame.K_b, pygame.K_BACKSPACE):
                    manager.handle_input(_get_active_capitan(), "press", button="b")
            elif event.type == pygame.KEYUP:
                if event.key in (pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT):
                    manager.handle_input(_get_active_capitan(), "direction_change", direction="none")

        manager.update(now)
        if _intro_running():
            intro.render(screen)
        else:
            manager.render(screen, state.snapshot(), now)
        pygame.display.flip()
        clock.tick(60)

        frames_rendered += 1
        if args.frames > 0 and frames_rendered >= args.frames:
            running = False

    sound_engine.stop_all()
    pygame.quit()
    if network_setup is not None:
        network_setup.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
