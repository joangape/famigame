from __future__ import annotations

from dataclasses import dataclass, field
import math
import random
import pygame

from src.audio import SoundEngine, get_sound_engine
from src.host_ui import get_scale_factor
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore
from src.state import Player

MATCH_DURATION: float = 45.0
INITIAL_LIVES: int = 3
DASH_COOLDOWN: float = 1.5
INVULNERABILITY_DURATION: float = 1.5
BASE_MOVE_SPEED: float = 260.0
BASE_DASH_DISTANCE: float = 110.0
BASE_PLAYER_RADIUS: float = 24.0
BASE_BLAST_RADIUS: float = 90.0
SPAWN_INTERVAL_START: float = 1.6
SPAWN_INTERVAL_END: float = 0.4
BASE_FALL_DURATION: float = 1.4

_SQRT_HALF = math.sqrt(0.5)

DIRECTION_VECTORS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "up_left": (-_SQRT_HALF, -_SQRT_HALF),
    "up_right": (_SQRT_HALF, -_SQRT_HALF),
    "down_left": (-_SQRT_HALF, _SQRT_HALF),
    "down_right": (_SQRT_HALF, _SQRT_HALF),
    "none": (0.0, 0.0),
}

TIERED_BASE_SCORES: list[int] = [100, 60, 40, 20]
HEART_BONUS: int = 10

BOMB_DODGE_INFO = MinigameInfo(
    id="bomb_dodge",
    title="¡Esquiva la Bomba!",
    subtitle="¡Cuidado con las explosiones!",
    instructions="¡Esquiva las bombas que caen del cielo! Usa la cruceta para correr y pulsa [A] para hacer un Dash.",
    controls_hint="Cruceta: Moverse | [A]: Impulso (Dash)",
    duration=MATCH_DURATION,
)


@dataclass
class BombDodgePlayerState:
    player: Player
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    lives: int = INITIAL_LIVES
    invulnerable_until: float = 0.0
    dash_cooldown_remaining: float = 0.0
    eliminated_at: float | None = None
    input_direction: str = "none"
    last_facing_direction: str = "up"
    radius: float = BASE_PLAYER_RADIUS


@dataclass
class Bomb:
    target_x: float
    target_y: float
    fall_duration: float = BASE_FALL_DURATION
    elapsed: float = 0.0
    blast_radius: float = BASE_BLAST_RADIUS
    detonated: bool = False
    damage_dealt: set[str] = field(default_factory=set)
    detonation_elapsed: float = 0.0
    explosion_duration: float = 0.4


class BombDodgeMinigame(BaseMinigame):
    """
    Minijuego Esquiva la Bomba (Bomb Dodge).
    Los jugadores se desplazan por una arena cerrada esquivando bombas dinámicas
    que caen a ritmo acelerado. Cuenta con mecánica de dash con cooldown,
    marcos de invulnerabilidad tras ser alcanzado y eliminación al agotar 3 vidas.
    """

    def __init__(
        self,
        info: MinigameInfo = BOMB_DODGE_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        self.arena_rect: pygame.Rect = pygame.Rect(0, 0, 880, 520)
        self.players_state: dict[str, BombDodgePlayerState] = {}
        self.bombs: list[Bomb] = []
        self.elapsed: float = 0.0
        self.bomb_spawn_timer: float = 0.0

        super().__init__(
            info=info,
            players=players or [],
            screen_size=screen_size,
            sound_engine=sound_engine,
        )

    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        self.players = list(players)
        self.screen_size = screen_size
        w, h = screen_size
        scale = get_scale_factor(w, h)

        arena_w = int(880 * scale)
        arena_h = int(520 * scale)
        arena_x = (w - arena_w) // 2
        arena_y = (h - arena_h) // 2 + int(40 * scale)
        self.arena_rect = pygame.Rect(arena_x, arena_y, arena_w, arena_h)

        self.elapsed = 0.0
        self.bomb_spawn_timer = 0.0
        self.bombs = []
        self.players_state = {}

        cx = float(self.arena_rect.centerx)
        cy = float(self.arena_rect.centery)
        n = len(players)
        spawn_offset = 160.0 * scale

        positions: list[tuple[float, float]] = []
        if n == 1:
            positions.append((cx, cy))
        elif n == 2:
            positions.append((cx - spawn_offset, cy))
            positions.append((cx + spawn_offset, cy))
        elif n == 3:
            positions.append((cx, cy - spawn_offset))
            positions.append((cx - spawn_offset, cy + spawn_offset * 0.7))
            positions.append((cx + spawn_offset, cy + spawn_offset * 0.7))
        elif n == 4:
            positions.append((cx - spawn_offset, cy - spawn_offset * 0.7))
            positions.append((cx + spawn_offset, cy - spawn_offset * 0.7))
            positions.append((cx - spawn_offset, cy + spawn_offset * 0.7))
            positions.append((cx + spawn_offset, cy + spawn_offset * 0.7))
        elif n > 4:
            for i in range(n):
                ang = -math.pi / 2 + 2.0 * math.pi * i / n
                positions.append((cx + math.cos(ang) * spawn_offset, cy + math.sin(ang) * spawn_offset))

        for i, player in enumerate(players):
            pos_x, pos_y = positions[i] if i < len(positions) else (cx, cy)
            st = BombDodgePlayerState(
                player=player,
                x=pos_x,
                y=pos_y,
                radius=BASE_PLAYER_RADIUS * scale,
                lives=INITIAL_LIVES,
                invulnerable_until=0.0,
                dash_cooldown_remaining=0.0,
                eliminated_at=None,
                input_direction="none",
                last_facing_direction="up",
            )
            self._clamp_player(st)
            self.players_state[player.id] = st

    def _clamp_player(self, st: BombDodgePlayerState) -> None:
        min_x = self.arena_rect.left + st.radius
        max_x = self.arena_rect.right - st.radius
        min_y = self.arena_rect.top + st.radius
        max_y = self.arena_rect.bottom - st.radius
        if max_x >= min_x:
            st.x = max(min_x, min(max_x, st.x))
        if max_y >= min_y:
            st.y = max(min_y, min(max_y, st.y))

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if player.id not in self.players_state:
            return False
        st = self.players_state[player.id]
        if st.lives <= 0:
            return False

        scale = get_scale_factor(self.screen_size[0], self.screen_size[1])

        if action in ("direction", "direction_change") or direction is not None:
            target_dir = (direction or "none").lower()
            if target_dir not in DIRECTION_VECTORS:
                return False
            st.input_direction = target_dir
            if target_dir != "none":
                st.last_facing_direction = target_dir
            return True

        if (action in ("press", "button_down") or action == "button") and button == "a":
            if st.dash_cooldown_remaining <= 0.0:
                st.dash_cooldown_remaining = DASH_COOLDOWN
                dir_key = (
                    st.input_direction
                    if st.input_direction != "none"
                    else st.last_facing_direction
                )
                vx, vy = DIRECTION_VECTORS.get(dir_key, (0.0, -1.0))
                if vx == 0.0 and vy == 0.0:
                    vx, vy = (0.0, -1.0)
                dash_dist = BASE_DASH_DISTANCE * scale
                st.x += vx * dash_dist
                st.y += vy * dash_dist
                self._clamp_player(st)
                self.sound_engine.play("jump")
                return True
            return False

        return False

    def spawn_bomb(
        self,
        x: float | None = None,
        y: float | None = None,
        fall_duration: float = BASE_FALL_DURATION,
        blast_radius: float | None = None,
    ) -> Bomb:
        scale = get_scale_factor(self.screen_size[0], self.screen_size[1])
        margin = 40.0 * scale
        if x is None:
            min_x = self.arena_rect.left + margin
            max_x = self.arena_rect.right - margin
            target_x = (
                random.uniform(min_x, max_x)
                if max_x > min_x
                else float(self.arena_rect.centerx)
            )
        else:
            target_x = float(x)

        if y is None:
            min_y = self.arena_rect.top + margin
            max_y = self.arena_rect.bottom - margin
            target_y = (
                random.uniform(min_y, max_y)
                if max_y > min_y
                else float(self.arena_rect.centery)
            )
        else:
            target_y = float(y)

        radius = blast_radius if blast_radius is not None else (BASE_BLAST_RADIUS * scale)
        bomb = Bomb(
            target_x=target_x,
            target_y=target_y,
            fall_duration=fall_duration,
            elapsed=0.0,
            blast_radius=radius,
            detonated=False,
        )
        self.bombs.append(bomb)
        return bomb

    def disconnect_player(self, player_id: str) -> None:
        """Marca a un jugador como eliminado inmediatamente si se desconecta durante la partida."""
        if player_id in self.players_state:
            st = self.players_state[player_id]
            if st.lives > 0:
                st.lives = 0
                st.eliminated_at = self.elapsed
                st.input_direction = "none"

    def update(self, dt: float) -> None:
        clamped_dt = min(0.05, max(0.0, dt))
        self.elapsed += clamped_dt
        scale = get_scale_factor(self.screen_size[0], self.screen_size[1])

        # 1. Actualizar jugadores
        for st in self.players_state.values():
            if st.dash_cooldown_remaining > 0.0:
                st.dash_cooldown_remaining = max(0.0, st.dash_cooldown_remaining - clamped_dt)

            if st.lives > 0 and st.input_direction != "none":
                vx, vy = DIRECTION_VECTORS.get(st.input_direction, (0.0, 0.0))
                speed = BASE_MOVE_SPEED * scale
                st.x += vx * speed * clamped_dt
                st.y += vy * speed * clamped_dt
                self._clamp_player(st)

        # 2. Generación dinámica acelerada de bombas
        if self.elapsed < MATCH_DURATION:
            progress = min(1.0, max(0.0, self.elapsed / MATCH_DURATION))
            spawn_interval = (
                SPAWN_INTERVAL_START
                - (SPAWN_INTERVAL_START - SPAWN_INTERVAL_END) * progress
            )
            self.bomb_spawn_timer += clamped_dt
            if self.bomb_spawn_timer >= spawn_interval:
                self.bomb_spawn_timer -= spawn_interval
                self.spawn_bomb()

        # 3. Física de bombas, detonación y colisiones
        active_bombs: list[Bomb] = []
        for bomb in self.bombs:
            if not bomb.detonated:
                bomb.elapsed += clamped_dt
                if bomb.elapsed >= bomb.fall_duration:
                    bomb.detonated = True
                    bomb.detonation_elapsed = 0.0
                    self.sound_engine.play("explosion")
                    for st in self.players_state.values():
                        if st.lives > 0 and st.player.id not in bomb.damage_dealt:
                            dist = math.hypot(st.x - bomb.target_x, st.y - bomb.target_y)
                            if dist <= bomb.blast_radius:
                                if self.elapsed >= st.invulnerable_until:
                                    st.lives -= 1
                                    bomb.damage_dealt.add(st.player.id)
                                    st.invulnerable_until = (
                                        self.elapsed + INVULNERABILITY_DURATION
                                    )
                                    self.sound_engine.play("hit")
                                    if st.lives <= 0:
                                        st.lives = 0
                                        st.eliminated_at = self.elapsed
                                        st.input_direction = "none"
            else:
                bomb.detonation_elapsed += clamped_dt

            if not bomb.detonated or bomb.detonation_elapsed < bomb.explosion_duration:
                active_bombs.append(bomb)

        self.bombs = active_bombs

    def is_finished(self) -> bool:
        if self.elapsed >= MATCH_DURATION:
            return True
        total = len(self.players_state)
        if total == 0:
            return True
        survivors = sum(1 for st in self.players_state.values() if st.lives > 0)
        if total >= 2:
            return survivors <= 1
        return survivors == 0

    def get_scores(self) -> list[PlayerScore]:
        sorted_items = sorted(
            self.players_state.values(),
            key=lambda st: (
                1 if st.lives > 0 else 0,
                st.lives,
                st.eliminated_at if st.eliminated_at is not None else self.elapsed,
            ),
            reverse=True,
        )

        scores: list[PlayerScore] = []
        current_rank = 1
        for i, st in enumerate(sorted_items):
            if i > 0:
                prev_st = sorted_items[i - 1]
                prev_key = (
                    1 if prev_st.lives > 0 else 0,
                    prev_st.lives,
                    prev_st.eliminated_at if prev_st.eliminated_at is not None else self.elapsed,
                )
                curr_key = (
                    1 if st.lives > 0 else 0,
                    st.lives,
                    st.eliminated_at if st.eliminated_at is not None else self.elapsed,
                )
                if curr_key < prev_key:
                    current_rank = i + 1

            rank_idx = current_rank - 1
            if rank_idx < len(TIERED_BASE_SCORES):
                base_pts = TIERED_BASE_SCORES[rank_idx]
            else:
                base_pts = max(0, 20 - 5 * (rank_idx - 3))

            total_round = base_pts + st.lives * HEART_BONUS
            scores.append(
                PlayerScore(
                    player=st.player,
                    round_score=total_round,
                    total_score=total_round,
                    rank=current_rank,
                )
            )

        return scores

    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        """Stub inicial de renderizado. Enriquecido con gráficos neobrutalistas en Task 4."""
        if screen is None:
            return
