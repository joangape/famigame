from __future__ import annotations

from enum import Enum
import functools
import threading
import time
from typing import Callable
import pygame

from src.audio import SoundEngine, get_sound_engine
from src.host_ui import (
    ACCENT_CORAL,
    ACCENT_MINT,
    ACCENT_YELLOW,
    CARD_WHITE,
    INK_DARK,
    LobbyRenderer,
    _draw_shadow_card,
    draw_cute_avatar,
    hex_to_rgb,
)
from src.minigames.bomb_dodge import (
    BOMB_DODGE_INFO,
    BombDodgeMinigame,
)
from src.minigames.catcher import CATCHER_INFO, CatcherMinigame
from src.minigames.disk_shooter import (
    DISK_SHOOTER_INFO,
    DiskShooterMinigame,
)
from src.minigames.firefighters import FIREFIGHTERS_INFO, FirefightersMinigame
from src.minigames.fishing import FISHING_INFO, FishingMinigame
from src.minigames.football import FOOTBALL_INFO, FootballMinigame
from src.minigames.hot_potato import HOT_POTATO_INFO, HotPotatoMinigame
from src.minigames.king_of_the_hill import (
    KING_OF_THE_HILL_INFO,
    KingOfTheHillMinigame,
)
from src.minigames.manager import MinigameManager
from src.minigames.coop import TeamResult
from src.minigames.memory_race import MEMORY_RACE_INFO, MemoryRaceMinigame
from src.minigames.moving_day import MOVING_DAY_INFO, MovingDayMinigame
from src.minigames.paint_floor import PAINT_FLOOR_INFO, PaintFloorMinigame
from src.minigames.reflexes import REFLEXES_INFO, ReflexesMinigame
from src.minigames.sinking_floor import SINKING_FLOOR_INFO, SinkingFloorMinigame
from src.minigames.snakes import SNAKES_INFO, SnakesMinigame
from src.minigames.sumo import SUMO_INFO, SumoMinigame
from src.minigames.tank_battle import TANK_BATTLE_INFO, TankBattleMinigame
from src.network import HOTSPOT_SSID, NetworkSetup
from src.minigames.treadmill_dash import (
    TREADMILL_DASH_INFO,
    TreadmillDashMinigame,
)
from src.screens import (
    CountdownRenderer,
    GameSelectRenderer,
    IntroRenderer,
    LeaderboardRenderer,
    MinigameInfo,
    NetworkRenderer,
    PauseDialogRenderer,
    PlayerScore,
    PodiumRenderer,
    _draw_neobrutalist_background,
)
from src.state import Player


class ScreenState(str, Enum):
    NETWORK = "network"
    LOBBY = "lobby"
    GAME_SELECT = "game_select"
    INTRO = "intro"
    COUNTDOWN = "countdown"
    GAME = "game"
    RESULTS = "results"
    PODIUM = "podium"


DEFAULT_DEMO_MINIGAME = MinigameInfo(
    id="demo",
    title="¡MINIJUEGO DEMO!",
    subtitle="Partida Rápida",
    instructions="¡Prepárate para competir!",
    controls_hint="Cruceta: Moverse | [A] Acción",
    duration=3.0,
)


def _synchronized(method):
    """Las entradas llegan desde el hilo del servidor mientras el principal dibuja."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class HostScreenManager:
    def __init__(
        self,
        url: str,
        min_players: int = 2,
        sound_engine: SoundEngine | None = None,
        minigame_manager: MinigameManager | None = None,
    ) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self._lock = threading.RLock()
        self.url = url
        self.min_players = min_players
        self.sound_engine = sound_engine or get_sound_engine()
        self.state: ScreenState = ScreenState.LOBBY

        if minigame_manager is None:
            self.minigame_manager = MinigameManager(sound_engine=self.sound_engine)
            self.minigame_manager.register(BombDodgeMinigame, BOMB_DODGE_INFO)
            self.minigame_manager.register(DiskShooterMinigame, DISK_SHOOTER_INFO)
            self.minigame_manager.register(TreadmillDashMinigame, TREADMILL_DASH_INFO)
            self.minigame_manager.register(FootballMinigame, FOOTBALL_INFO)
            self.minigame_manager.register(TankBattleMinigame, TANK_BATTLE_INFO)
            self.minigame_manager.register(SinkingFloorMinigame, SINKING_FLOOR_INFO)
            self.minigame_manager.register(PaintFloorMinigame, PAINT_FLOOR_INFO)
            self.minigame_manager.register(HotPotatoMinigame, HOT_POTATO_INFO)
            self.minigame_manager.register(SumoMinigame, SUMO_INFO)
            self.minigame_manager.register(ReflexesMinigame, REFLEXES_INFO)
            self.minigame_manager.register(SnakesMinigame, SNAKES_INFO)
            self.minigame_manager.register(CatcherMinigame, CATCHER_INFO)
            self.minigame_manager.register(MemoryRaceMinigame, MEMORY_RACE_INFO)
            self.minigame_manager.register(KingOfTheHillMinigame, KING_OF_THE_HILL_INFO)
            self.minigame_manager.register(FishingMinigame, FISHING_INFO)
            self.minigame_manager.register(MovingDayMinigame, MOVING_DAY_INFO)
            self.minigame_manager.register(FirefightersMinigame, FIREFIGHTERS_INFO)
        else:
            self.minigame_manager = minigame_manager
            if not self.minigame_manager.get_registered():
                self.minigame_manager.register(BombDodgeMinigame, BOMB_DODGE_INFO)

        # Screen renderers
        self.lobby_renderer = LobbyRenderer(url, sound_engine=self.sound_engine)
        self.intro_renderer = IntroRenderer()
        self.countdown_renderer = CountdownRenderer(duration=3.0)
        self.leaderboard_renderer = LeaderboardRenderer()
        self.podium_renderer = PodiumRenderer()
        self.select_renderer = GameSelectRenderer()
        self.pause_renderer = PauseDialogRenderer()
        self.network_renderer = NetworkRenderer()
        self.network_setup: NetworkSetup | None = None
        self._build_url: Callable[[bool], str] | None = None

        # State tracking
        self.current_minigame: MinigameInfo | None = None
        self.played_ids: set[str] = set()
        self.paused: bool = False
        self._paused_at: float = 0.0
        self.roster_lock_listener: Callable[[bool], None] | None = None
        self.intro_start_time: float = 0.0
        self.countdown_start_time: float = 0.0
        self.countdown_duration: float = 3.0
        self._last_countdown_stage: int | None = None
        self.scores: list[PlayerScore] = []
        self.is_final_round: bool = False
        self._cached_players: list[Player] = []
        self._screen_size: tuple[int, int] = (1280, 720)
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self.active_game: object | None = None
        self.haptic_listener: Callable[[str, list[int]], None] | None = None
        self.sound_listener: Callable[[str, str], None] | None = None
        self.ping_listener: Callable[[str], None] | None = None
        self._last_update_time: float = time.time()

    def _font(self, size: int, bold: bool = True) -> pygame.font.Font:
        sz = max(10, size)
        key = (sz, bold)
        if key not in self._fonts:
            font = pygame.font.Font(None, int(sz * 1.35))
            font.set_bold(bold)
            self._fonts[key] = font
        return self._fonts[key]

    @_synchronized
    def wait_for_network(
        self, setup: NetworkSetup, build_url: Callable[[bool], str]
    ) -> None:
        """Muestra la preparación de la WiFi antes del lobby. `build_url(es_hotspot)`."""
        self.network_setup = setup
        self._build_url = build_url
        self.state = ScreenState.NETWORK

    def _leave_network_screen(self) -> None:
        setup = self.network_setup
        self.url = self._build_url(setup.hotspot)
        self.lobby_renderer.set_url(self.url)
        self.lobby_renderer.network = setup.info
        self.state = ScreenState.LOBBY

    def open_game_select(self) -> None:
        """Cierra la lista de jugadores y muestra los juegos disponibles."""
        self.lobby_renderer.cancel_launch()
        self.active_game = None
        self.current_minigame = None
        self.paused = False
        self.select_renderer.set_games(
            self.minigame_manager.get_registered(), self.played_ids
        )
        self.state = ScreenState.GAME_SELECT
        if self.roster_lock_listener is not None:
            self.roster_lock_listener(True)

    @_synchronized
    def toggle_pause(self) -> bool | None:
        """Retorna el nuevo estado de pausa, o None si no hay partida en curso."""
        if self.state != ScreenState.GAME:
            return None
        if self.paused:
            self.paused = False
        else:
            self.paused = True
            self._paused_at = time.time()
            self.pause_renderer.reset()
        hook = getattr(self.active_game, "on_pause" if self.paused else "on_resume", None)
        if hook is not None:
            hook()
        self.sound_engine.play("click")
        return self.paused

    def restart_minigame(self) -> None:
        self.paused = False
        self.active_game = None
        self.start_countdown(now=time.time())

    def _complete_round(self) -> None:
        game = self.active_game
        scores = game.get_scores() if hasattr(game, "get_scores") else []
        if self.current_minigame is not None:
            self.played_ids.add(self.current_minigame.id)
        is_final = all(
            info.id in self.played_ids for info in self.minigame_manager.get_registered()
        )
        team = game.get_team_result() if hasattr(game, "get_team_result") else None
        self.finish_minigame(
            self.minigame_manager.record_round_scores(scores),
            is_final=is_final,
            team_result=team,
        )

    def start_minigame(self, minigame: MinigameInfo, now: float | None = None) -> None:
        t = time.time() if now is None else now
        self.current_minigame = minigame
        self.active_game = None
        self.intro_renderer.set_minigame(minigame)
        self.intro_start_time = t
        self._last_update_time = t
        self.state = ScreenState.INTRO
        self.sound_engine.play("start")

    def start_countdown(self, now: float | None = None) -> None:
        t = self._last_update_time if now is None else now
        self.countdown_start_time = t
        self._last_countdown_stage = None
        self.state = ScreenState.COUNTDOWN

    def start_game(
        self, now: float | None = None, players: list[Player] | None = None
    ) -> None:
        t = time.time() if now is None else now
        self.state = ScreenState.GAME
        self._last_update_time = t
        if players is not None:
            self._cached_players = list(players)
        if self.active_game is None and self.current_minigame is not None:
            try:
                self.active_game = self.minigame_manager.create_game(
                    self.current_minigame.id,
                    self._cached_players,
                    self._screen_size,
                    sound_engine=self.sound_engine,
                )
            except KeyError:
                self.active_game = None

    def finish_minigame(
        self,
        scores: list[PlayerScore],
        is_final: bool = False,
        team_result: TeamResult | None = None,
    ) -> None:
        self.paused = False
        self.scores = scores
        self.is_final_round = is_final
        self.leaderboard_renderer.set_scores(scores, is_final=is_final, team_result=team_result)
        self.state = ScreenState.RESULTS
        self.sound_engine.play("score")

    def show_podium(self, standings: list[PlayerScore] | None = None) -> None:
        podium_scores = standings if standings is not None else self.scores
        self.podium_renderer.set_standings(podium_scores)
        self.state = ScreenState.PODIUM
        self.sound_engine.play("win")

    @_synchronized
    def reset_to_lobby(self) -> None:
        """Vuelve al inicio: reabre la lista de jugadores y reinicia el torneo."""
        self.state = ScreenState.LOBBY
        self.lobby_renderer.cancel_launch()
        self.current_minigame = None
        self.scores = []
        self.is_final_round = False
        self.active_game = None
        self.paused = False
        self.played_ids.clear()
        self.minigame_manager.reset_scores()
        if self.roster_lock_listener is not None:
            self.roster_lock_listener(False)

    @_synchronized
    def disconnect_player(self, player_id: str) -> None:
        """Notifica al minijuego activo de la desconexión de un jugador."""
        game = self.active_game
        if game is not None and hasattr(game, "disconnect_player"):
            game.disconnect_player(player_id)
            # En pausa, el final se resuelve al reanudar.
            if (
                self.state == ScreenState.GAME
                and not self.paused
                and hasattr(game, "is_finished")
                and game.is_finished()
            ):
                self._complete_round()

    def handle_player_event(self, event_type: str, player: Player) -> None:
        """Maneja eventos de ciclo de vida del jugador (p.ej. leave/disconnect)."""
        if event_type == "leave":
            self.disconnect_player(player.id)

    @_synchronized
    def update(self, now: float) -> None:
        dt = min(0.05, max(0.001, now - self._last_update_time))
        self._last_update_time = now

        if self.state == ScreenState.NETWORK:
            # Con error se espera a que alguien lo lea y pulse Enter.
            if self.network_setup.finished and not self.network_setup.error:
                self._leave_network_screen()

        elif self.state == ScreenState.LOBBY:
            if self.lobby_renderer.is_launching and self.lobby_renderer.launch_started_at is not None:
                if (now - self.lobby_renderer.launch_started_at) >= 0.5:
                    self.open_game_select()

        elif self.state == ScreenState.INTRO:
            if self.current_minigame is not None:
                elapsed = now - self.intro_start_time
                if elapsed >= self.current_minigame.duration:
                    self.start_countdown(now=now)

        elif self.state == ScreenState.COUNTDOWN:
            elapsed = now - self.countdown_start_time
            remaining = self.countdown_duration - elapsed

            # Sonidos de cuenta atrás (3, 2, 1, ¡YA!)
            if remaining > 2.0:
                stage = 3
            elif remaining > 1.0:
                stage = 2
            elif remaining > 0.0:
                stage = 1
            else:
                stage = 0  # ¡YA!

            if stage != self._last_countdown_stage:
                self._last_countdown_stage = stage
                if stage > 0:
                    self.sound_engine.play("countdown_tick")
                else:
                    self.sound_engine.play("countdown_go")

            if remaining <= -0.5:
                self.start_game(now=now)

        elif self.state == ScreenState.GAME and not self.paused:
            if self.active_game is not None:
                if hasattr(self.active_game, "update"):
                    self.active_game.update(dt)
                if hasattr(self.active_game, "drain_haptics"):
                    for player_id, pattern in self.active_game.drain_haptics():
                        if self.haptic_listener is not None:
                            self.haptic_listener(player_id, pattern)
                if hasattr(self.active_game, "drain_sounds"):
                    for player_id, name in self.active_game.drain_sounds():
                        if self.sound_listener is not None:
                            self.sound_listener(player_id, name)
                if hasattr(self.active_game, "drain_pings"):
                    for player_id in self.active_game.drain_pings():
                        if self.ping_listener is not None:
                            self.ping_listener(player_id)
                if hasattr(self.active_game, "is_finished") and self.active_game.is_finished():
                    self._complete_round()

    def _handle_pause_input(
        self,
        player: Player,
        action: str,
        direction: str | None,
        button: str | None,
    ) -> bool:
        game = self.active_game
        if not player.is_capitan:
            # Las direcciones se siguen registrando para no dejar teclas "pegadas".
            if action == "direction_change" and hasattr(game, "handle_input"):
                game.handle_input(player, action, direction=direction, button=button)
            return False

        if hasattr(game, "handle_input"):
            game.handle_input(player, "direction_change", direction="none")

        if action == "direction_change":
            if self.pause_renderer.move(direction):
                self.sound_engine.play("click")
                return True
            return False

        if action != "press":
            return False
        if button == "b":
            self.toggle_pause()
            return True
        if button != "a":
            return False

        choice = self.pause_renderer.selected_option
        if choice == PauseDialogRenderer.RESUME:
            self.toggle_pause()
        elif choice == PauseDialogRenderer.RESTART:
            self.sound_engine.play("click")
            self.restart_minigame()
        else:
            self.sound_engine.play("click")
            self.reset_to_lobby()
        return True

    @_synchronized
    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if self.state == ScreenState.NETWORK:
            if self.network_setup.error and action == "press" and button == "a":
                self._leave_network_screen()
                return True
            return False

        elif self.state == ScreenState.LOBBY:
            return self.lobby_renderer.handle_input(
                player,
                action,
                direction=direction,
                button=button,
                players=self._cached_players,
            )

        elif self.state == ScreenState.GAME_SELECT:
            if not player.is_capitan:
                return False
            if action == "direction_change":
                if self.select_renderer.move(direction):
                    self.sound_engine.play("click")
                    return True
                return False
            if action == "press" and button == "a":
                game = self.select_renderer.selected_game
                if game is None:
                    return False
                self.start_minigame(game, now=self._last_update_time)
                return True
            # Con el torneo empezado no se vuelve atrás: se perderían los puntos.
            if action == "press" and button == "b" and not self.played_ids:
                self.sound_engine.play("click")
                self.reset_to_lobby()
                return True
            return False

        elif self.state == ScreenState.INTRO:
            handled = self.intro_renderer.handle_input(
                player, action, direction=direction, button=button
            )
            if handled:
                self.sound_engine.play("click")
                self.start_countdown()
                return True
            return False

        elif self.state == ScreenState.COUNTDOWN:
            return False

        elif self.state == ScreenState.GAME:
            if self.paused:
                return self._handle_pause_input(player, action, direction, button)
            if self.active_game is not None and hasattr(self.active_game, "handle_input"):
                return bool(self.active_game.handle_input(player, action, direction=direction, button=button))
            if player.is_capitan and action == "press" and button == "a":
                # Demo simulation: assign descending scores
                demo_scores = [
                    PlayerScore(
                        p,
                        round_score=max(10, 100 - i * 20),
                        total_score=max(10, 100 - i * 20),
                    )
                    for i, p in enumerate(self._cached_players)
                ]
                self.finish_minigame(demo_scores, is_final=self.is_final_round)
                return True
            return False

        elif self.state == ScreenState.RESULTS:
            handled = self.leaderboard_renderer.handle_input(
                player, action, direction=direction, button=button
            )
            if handled:
                self.sound_engine.play("click")
                if self.is_final_round:
                    self.show_podium()
                else:
                    self.open_game_select()
                return True
            return False

        elif self.state == ScreenState.PODIUM:
            handled = self.podium_renderer.handle_input(
                player, action, direction=direction, button=button
            )
            if handled:
                self.sound_engine.play("click")
                self.reset_to_lobby()
                return True
            return False

        return False

    def _render_game_arena_card(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
    ) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)

        _draw_neobrutalist_background(screen, w, h)

        card_w = int(min(860 * scale, w * 0.88))
        card_h = int(min(480 * scale, h * 0.72))
        card_x = (w - card_w) // 2
        card_y = int(45 * scale)
        card_rect = pygame.Rect(card_x, card_y, card_w, card_h)

        radius = int(22 * scale)
        shadow_offset = max(4, int(8 * scale))
        border_w = max(3, int(4 * scale))
        _draw_shadow_card(
            screen,
            card_rect,
            fill=CARD_WHITE,
            radius=radius,
            shadow_offset=shadow_offset,
            border_width=border_w,
        )

        # Header banner
        banner_h = int(76 * scale)
        banner_rect = pygame.Rect(card_rect.x, card_rect.y, card_rect.width, banner_h)
        pygame.draw.rect(
            screen,
            ACCENT_MINT,
            banner_rect,
            border_top_left_radius=radius,
            border_top_right_radius=radius,
        )
        pygame.draw.line(
            screen,
            INK_DARK,
            (banner_rect.left, banner_rect.bottom),
            (banner_rect.right, banner_rect.bottom),
            border_w,
        )

        title_font = self._font(int(36 * scale), bold=True)
        title_surf = title_font.render("¡EN JUEGO!", True, INK_DARK)
        screen.blit(title_surf, title_surf.get_rect(center=banner_rect.center))

        # Minigame info
        game_title = self.current_minigame.title if self.current_minigame else "Minijuego en curso..."
        game_font = self._font(int(26 * scale), bold=True)
        game_surf = game_font.render(game_title, True, INK_DARK)
        screen.blit(
            game_surf,
            game_surf.get_rect(centerx=card_rect.centerx, centery=card_rect.y + int(130 * scale)),
        )

        sub_font = self._font(int(18 * scale), bold=False)
        sub_surf = sub_font.render("¡Compite por la victoria con tus mandos móviles!", True, INK_DARK)
        screen.blit(
            sub_surf,
            sub_surf.get_rect(centerx=card_rect.centerx, centery=card_rect.y + int(170 * scale)),
        )

        # Draw player avatars in arena
        if players:
            avatar_area_y = card_rect.y + int(260 * scale)
            spacing = min(card_w // (len(players) + 1), int(100 * scale))
            start_x = card_rect.centerx - ((len(players) - 1) * spacing) // 2
            avatar_size = max(18, int(28 * scale))

            for i, p in enumerate(players):
                ax = start_x + i * spacing
                draw_cute_avatar(
                    screen,
                    (ax, avatar_area_y),
                    avatar_size,
                    p.color,
                    p.shape,
                    is_pinging=False,
                    t=now,
                )
                name_font = self._font(int(14 * scale), bold=True)
                name_surf = name_font.render(p.name[:10], True, INK_DARK)
                screen.blit(
                    name_surf,
                    name_surf.get_rect(centerx=ax, centery=avatar_area_y + int(40 * scale)),
                )

        # Captain control hint pill
        hint_w = int(min(520 * scale, card_w * 0.85))
        hint_h = int(48 * scale)
        hint_rect = pygame.Rect(
            card_rect.centerx - hint_w // 2,
            card_rect.bottom - hint_h - int(24 * scale),
            hint_w,
            hint_h,
        )
        _draw_shadow_card(
            screen,
            hint_rect,
            fill=ACCENT_YELLOW,
            radius=int(14 * scale),
            shadow_offset=max(2, int(4 * scale)),
            border_width=max(2, int(3 * scale)),
        )

        hint_font = self._font(int(16 * scale), bold=True)
        hint_text = "👑 Capitán: [A] Simular Fin de Partida"
        hint_surf = hint_font.render(hint_text, True, INK_DARK)
        screen.blit(hint_surf, hint_surf.get_rect(center=hint_rect.center))

    @_synchronized
    def render(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
    ) -> None:
        self._screen_size = screen.get_size()
        self._cached_players = list(players)

        if self.state == ScreenState.NETWORK:
            setup = self.network_setup
            self.network_renderer.render(
                screen, setup.phase, setup.seconds_left, HOTSPOT_SSID, error=setup.error
            )

        elif self.state == ScreenState.LOBBY:
            self.lobby_renderer.render(screen, players, now)

        elif self.state == ScreenState.GAME_SELECT:
            self.select_renderer.render(screen, players, now)

        elif self.state == ScreenState.INTRO:
            elapsed = now - self.intro_start_time
            self.intro_renderer.render(screen, players, now, elapsed=elapsed)

        elif self.state == ScreenState.COUNTDOWN:
            elapsed = now - self.countdown_start_time
            remaining = self.countdown_duration - elapsed
            self.countdown_renderer.render(screen, players, now, remaining=remaining)

        elif self.state == ScreenState.GAME:
            frame_time = self._paused_at if self.paused else now
            if self.active_game is not None and hasattr(self.active_game, "render"):
                if hasattr(self.active_game, "init") and not getattr(self.active_game, "players", None) and players:
                    self.active_game.init(players, self._screen_size)
                self.active_game.render(screen, players, frame_time)
            else:
                self._render_game_arena_card(screen, players, frame_time)
            if self.paused:
                self.pause_renderer.render(screen)

        elif self.state == ScreenState.RESULTS:
            self.leaderboard_renderer.render(screen, players, now)

        elif self.state == ScreenState.PODIUM:
            self.podium_renderer.render(screen, players, now)
