from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import math
import random
import threading
import pygame

from src.audio import SoundEngine, get_sound_engine
from src.host_ui import (
    ACCENT_CORAL,
    ACCENT_MINT,
    ACCENT_YELLOW,
    BG_CREAM,
    CARD_WHITE,
    DOT_CREAM,
    INK_DARK,
    _draw_shadow_card,
    _star_points,
    draw_cute_avatar,
    get_scale_factor,
    hex_to_rgb,
)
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
HIT_HAPTIC_PATTERN: list[int] = [200, 80, 200]
BUMP_SOUND_COOLDOWN: float = 0.3
# Separación mínima para considerar que dos jugadores han dejado de tocarse.
BASE_CONTACT_SLOP: float = 6.0

_SQRT_HALF = math.sqrt(0.5)
# Escala mínima con la que se usan sprites en el HUD y los jugadores (ver render).
_MIN_SPRITE_SCALE: float = 0.5
# Color transparente del sprite de la arena: no aparece en ninguna parte de su dibujo.
_ARENA_KEY: tuple[int, int, int] = (255, 0, 255)

_HEART_RELATIVE_POINTS: list[tuple[float, float]] = []
for _i in range(28):
    _t = 2.0 * math.pi * _i / 28
    _hx = 16.0 * (math.sin(_t) ** 3)
    _hy = -(13.0 * math.cos(_t) - 5.0 * math.cos(2 * _t) - 2.0 * math.cos(3 * _t) - math.cos(4 * _t))
    _HEART_RELATIVE_POINTS.append(((_hx / 16.0) * 0.5, (_hy / 17.0) * 0.5 + 0.04))


def _draw_heart(
    surface: pygame.Surface,
    center: tuple[int, int],
    size: int,
    filled: bool = True,
    fill_color: tuple[int, int, int] = ACCENT_CORAL,
    border_color: tuple[int, int, int] = INK_DARK,
    border_width: int = 2,
) -> None:
    cx, cy = center
    s = max(8, size)
    pts = [(cx + rx * s, cy + ry * s) for rx, ry in _HEART_RELATIVE_POINTS]

    if filled:
        pygame.draw.polygon(surface, fill_color, pts)
        if border_width > 0:
            pygame.draw.polygon(surface, border_color, pts, width=border_width)
        hl_x = int(cx - s * 0.2)
        hl_y = int(cy - s * 0.2)
        hl_r = max(1, int(s * 0.08))
        pygame.draw.circle(surface, CARD_WHITE, (hl_x, hl_y), hl_r)
    else:
        pygame.draw.polygon(surface, DOT_CREAM, pts)
        if border_width > 0:
            pygame.draw.polygon(surface, (180, 180, 190), pts, width=border_width)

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


def _gauge_state(st: BombDodgePlayerState | None) -> str:
    """Qué muestra el medidor de dash de la tarjeta: «out», «ready» o «cooldown»."""
    if st is None or st.lives <= 0:
        return "out"
    return "ready" if st.dash_cooldown_remaining <= 0.0 else "cooldown"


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
        self.shake_trauma: float = 0.0
        self._shake_t: float = 0.0
        # Las entradas llegan desde el hilo del servidor y la simulación corre en el principal.
        self._lock = threading.RLock()
        self._haptics: list[tuple[str, list[int]]] = []
        self._sounds: list[tuple[str, str]] = []
        self._contacts: set[frozenset[str]] = set()
        self._bump_ready_at: dict[frozenset[str], float] = {}
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        # Capas ya dibujadas del fondo y la arena (ver render). Se pueden apagar para compararlas
        # píxel a píxel con el dibujado completo (tests/test_bomb_dodge_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._backdrop: pygame.Surface | None = None
        self._backdrop_key: tuple | None = None
        self._scene_layer: pygame.Surface | None = None
        self._arena_sprite: pygame.Surface | None = None
        self._arena_corners: pygame.Surface | None = None
        self._arena_parts: list[pygame.Rect] | None = None
        self._arena_corner_boxes: list[pygame.Rect] = []
        # Temporizador y tarjetas del marcador ya dibujados, por estado (ver _timer_pill, _hud_card).
        self._hud_sprites: dict[tuple, Any] = {}

        super().__init__(
            info=info,
            players=players or [],
            screen_size=screen_size,
            sound_engine=sound_engine,
        )

    def _font(self, size: int, bold: bool = True) -> pygame.font.Font:
        if not pygame.font.get_init():
            pygame.font.init()
        sz = max(10, size)
        key = (sz, bold)
        if key not in self._fonts:
            font = pygame.font.Font(None, int(sz * 1.35))
            font.set_bold(bold)
            self._fonts[key] = font
        return self._fonts[key]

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
        self.shake_trauma = 0.0
        self._shake_t = 0.0
        self._haptics = []
        self._sounds = []
        self._contacts = set()
        self._bump_ready_at = {}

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
        else:
            st.x = float(self.arena_rect.centerx)
        if max_y >= min_y:
            st.y = max(min_y, min(max_y, st.y))
        else:
            st.y = float(self.arena_rect.centery)

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    def _first_contact(
        self, st: BombDodgePlayerState, target_x: float, target_y: float
    ) -> tuple[float, BombDodgePlayerState | None]:
        """
        Fracción (0..1) del trayecto hasta el destino que se puede recorrer sin
        solaparse con otro jugador vivo, y el jugador que corta el paso.
        """
        dx = target_x - st.x
        dy = target_y - st.y
        length_sq = dx * dx + dy * dy
        best_t = 1.0
        blocker: BombDodgePlayerState | None = None
        for other in self.players_state.values():
            if other is st or other.lives <= 0:
                continue
            rel_x = st.x - other.x
            rel_y = st.y - other.y
            approach = rel_x * dx + rel_y * dy
            if approach >= -1e-6:
                continue  # Se aleja o pasa rozando
            gap_sq = rel_x * rel_x + rel_y * rel_y - (st.radius + other.radius) ** 2
            if gap_sq <= 1e-6:
                t = 0.0
            else:
                disc = approach * approach - length_sq * gap_sq
                if disc < 0.0:
                    continue
                t = (-approach - math.sqrt(disc)) / length_sq
            if t < best_t:
                best_t, blocker = t, other
        return best_t, blocker

    def _advance(
        self, st: BombDodgePlayerState, target_x: float, target_y: float
    ) -> BombDodgePlayerState | None:
        """Mueve en línea recta hasta el destino o hasta chocar con otro jugador."""
        t, blocker = self._first_contact(st, target_x, target_y)
        st.x += (target_x - st.x) * t
        st.y += (target_y - st.y) * t
        if blocker is not None:
            self._register_bump(st, blocker)
        return blocker

    def _move_player(
        self, st: BombDodgePlayerState, dx: float, dy: float, slide: bool
    ) -> None:
        """
        Desplaza a un jugador dentro de la arena. Nunca mueve a los demás: si hay
        alguien en medio se detiene al tocarlo y, con `slide`, lo rodea.
        """
        start_x, start_y = st.x, st.y
        st.x, st.y = start_x + dx, start_y + dy
        self._clamp_player(st)
        target_x, target_y = st.x, st.y
        st.x, st.y = start_x, start_y

        blocker = self._advance(st, target_x, target_y)
        if blocker is None or not slide:
            return

        # Del recorrido pendiente solo se conserva la parte tangente al bloqueador.
        nx = st.x - blocker.x
        ny = st.y - blocker.y
        dist = math.hypot(nx, ny)
        if dist <= 0.0:
            return
        nx, ny = nx / dist, ny / dist
        rest_x = target_x - st.x
        rest_y = target_y - st.y
        inward = min(0.0, rest_x * nx + rest_y * ny)
        rest_x -= inward * nx
        rest_y -= inward * ny

        start_x, start_y = st.x, st.y
        st.x, st.y = start_x + rest_x, start_y + rest_y
        self._clamp_player(st)
        target_x, target_y = st.x, st.y
        st.x, st.y = start_x, start_y
        self._advance(st, target_x, target_y)

    def _register_bump(self, a: BombDodgePlayerState, b: BombDodgePlayerState) -> None:
        """Avisa a los dos mandos una sola vez por choque, no en cada fotograma."""
        pair = frozenset((a.player.id, b.player.id))
        if pair in self._contacts:
            return
        self._contacts.add(pair)
        if self.elapsed < self._bump_ready_at.get(pair, 0.0):
            return
        self._bump_ready_at[pair] = self.elapsed + BUMP_SOUND_COOLDOWN
        self._sounds.append((a.player.id, "bump"))
        self._sounds.append((b.player.id, "bump"))

    def _release_contacts(self, slop: float) -> None:
        for pair in list(self._contacts):
            a, b = (self.players_state[player_id] for player_id in pair)
            apart = math.hypot(a.x - b.x, a.y - b.y) > a.radius + b.radius + slop
            if apart or a.lives <= 0 or b.lives <= 0:
                self._contacts.discard(pair)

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
                with self._lock:
                    self._move_player(st, vx * dash_dist, vy * dash_dist, slide=False)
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

        # Decaimiento del trauma del screen shake
        if self.shake_trauma > 0.0:
            self.shake_trauma = max(0.0, self.shake_trauma - 1.6 * clamped_dt)
            self._shake_t += clamped_dt * 30.0

        # 1. Actualizar jugadores
        with self._lock:
            self._release_contacts(BASE_CONTACT_SLOP * scale)
        for st in self.players_state.values():
            if st.dash_cooldown_remaining > 0.0:
                st.dash_cooldown_remaining = max(0.0, st.dash_cooldown_remaining - clamped_dt)

            if st.lives > 0 and st.input_direction != "none":
                vx, vy = DIRECTION_VECTORS.get(st.input_direction, (0.0, 0.0))
                speed = BASE_MOVE_SPEED * scale
                with self._lock:
                    self._move_player(
                        st, vx * speed * clamped_dt, vy * speed * clamped_dt, slide=True
                    )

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
                    self.shake_trauma = min(1.0, self.shake_trauma + 0.45)
                    self.sound_engine.play("explosion")
                    for st in self.players_state.values():
                        if st.lives > 0 and st.player.id not in bomb.damage_dealt:
                            dist = math.hypot(st.x - bomb.target_x, st.y - bomb.target_y)
                            if dist <= bomb.blast_radius:
                                if self.elapsed >= st.invulnerable_until:
                                    st.lives -= 1
                                    self.shake_trauma = min(1.0, self.shake_trauma + 0.3)
                                    bomb.damage_dealt.add(st.player.id)
                                    st.invulnerable_until = (
                                        self.elapsed + INVULNERABILITY_DURATION
                                    )
                                    self.sound_engine.play("hit")
                                    with self._lock:
                                        self._haptics.append(
                                            (st.player.id, list(HIT_HAPTIC_PATTERN))
                                        )
                                        self._sounds.append((st.player.id, "hit"))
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

    def _draw_backdrop(self, surface: pygame.Surface, w: int, h: int, scale: float) -> None:
        """Fondo crema con la trama de puntos (727 círculos a 1280x720)."""
        surface.fill(BG_CREAM)
        step = int(36 * scale)
        dot_r = max(2, int(4 * scale))
        half_step = step // 2
        for y in range(half_step, h, step):
            offset = half_step if ((y // step) % 2 == 1) else 0
            for x in range(half_step + offset, w, step):
                pygame.draw.circle(surface, DOT_CREAM, (x, y), dot_r)

    def _draw_arena(self, surface: pygame.Surface, arena_rect: pygame.Rect, scale: float) -> None:
        """Tarjeta de la arena con sombra sólida, cuadrícula interior y borde de advertencia."""
        _draw_shadow_card(
            surface,
            arena_rect,
            fill=CARD_WHITE,
            radius=int(22 * scale),
            shadow_offset=int(8 * scale),
            border_width=int(5 * scale),
        )

        hazard_inset = int(14 * scale)
        hazard_rect = arena_rect.inflate(-hazard_inset * 2, -hazard_inset * 2)
        grid_step = int(44 * scale)
        for gy in range(hazard_rect.top + grid_step // 2, hazard_rect.bottom, grid_step):
            for gx in range(hazard_rect.left + grid_step // 2, hazard_rect.right, grid_step):
                pygame.draw.circle(surface, (244, 238, 226), (gx, gy), max(1, int(2 * scale)))

        pygame.draw.rect(
            surface,
            DOT_CREAM,
            hazard_rect,
            width=max(2, int(3 * scale)),
            border_radius=int(14 * scale),
        )

    def _blit_scene(
        self, screen: pygame.Surface, w: int, h: int, scale: float, ox: int, oy: int
    ) -> None:
        """
        El fondo (727 círculos), la arena y su cuadrícula (~200 círculos) no cambian durante la
        partida: se dibujan una vez. Sin shake se copia el fondo con la arena ya puesta (una sola
        pasada); con shake la arena se desplaza y se copian el fondo que deja libre y el sprite de
        la arena (ver más abajo).
        """
        key = (w, h, scale, tuple(self.arena_rect))
        if self._backdrop is None or self._backdrop_key != key:
            on_display = pygame.display.get_surface() is not None
            backdrop = pygame.Surface((w, h))
            if on_display:
                backdrop = backdrop.convert()
            self._draw_backdrop(backdrop, w, h, scale)

            scene = backdrop.copy()
            self._draw_arena(scene, self.arena_rect, scale)

            shadow = int(8 * scale)
            arena = pygame.Surface((self.arena_rect.w + shadow, self.arena_rect.h + shadow))
            if on_display:
                arena = arena.convert()
            arena.fill(_ARENA_KEY)
            self._draw_arena(arena, pygame.Rect(0, 0, self.arena_rect.w, self.arena_rect.h), scale)
            # Solo las cuatro esquinas redondeadas (y la sombra) dejan ver el fondo: se copian con
            # el color transparente (más lento) y el resto, que es opaco, se copia a pelo.
            corner = int(22 * scale) + shadow + 1
            corners = arena.copy()
            corners.set_colorkey(_ARENA_KEY)
            self._arena_sprite = arena
            self._arena_corners = corners
            self._arena_parts = self._opaque_parts(arena, corner)

            self._backdrop, self._scene_layer = backdrop, scene
            self._backdrop_key = key
        if ox == 0 and oy == 0:
            screen.blit(self._scene_layer, (0, 0))
            return
        x, y = self.arena_rect.x + ox, self.arena_rect.y + oy
        arena_w, arena_h = self._arena_sprite.get_size()
        if self._arena_parts is None:
            screen.blit(self._backdrop, (0, 0))
            screen.blit(self._arena_corners, (x, y))
            return
        # Con shake solo se copia el fondo que la arena no tapa (las bandas de alrededor y las
        # esquinas) y la arena entera: en total, una pasada de pantalla como sin shake.
        outside = (
            (0, 0, w, y),
            (0, y, x, arena_h),
            (x + arena_w, y, w - x - arena_w, arena_h),
            (0, y + arena_h, w, h - y - arena_h),
        )
        for rx, ry, rw, rh in outside + tuple(
            (x + r.x, y + r.y, r.w, r.h) for r in self._arena_corner_boxes
        ):
            if rw > 0 and rh > 0:
                area = pygame.Rect(rx, ry, rw, rh).clip(screen.get_rect())
                if area.w > 0 and area.h > 0:
                    screen.blit(self._backdrop, area.topleft, area)
        for part in self._arena_parts:
            screen.blit(self._arena_sprite, (x + part.x, y + part.y), part)
        for box in self._arena_corner_boxes:
            screen.blit(self._arena_corners, (x + box.x, y + box.y), box)

    def _opaque_parts(self, arena: pygame.Surface, c: int) -> list[pygame.Rect] | None:
        """
        Divide el sprite de la arena en rectángulos opacos (el centro y las bandas entre las
        esquinas) y cuatro cajas de esquina de c x c (en `_arena_corner_boxes`). Devuelve None si no
        se puede garantizar que las partes opacas no contengan el color transparente (arena muy
        pequeña): se usa entonces el sprite entero con color transparente.
        """
        w, h = arena.get_size()
        self._arena_corner_boxes = []
        if w < 2 * c + 1 or h < 2 * c + 1:
            return None
        parts = [
            pygame.Rect(0, c, w, h - 2 * c),
            pygame.Rect(c, 0, w - 2 * c, c),
            pygame.Rect(c, h - c, w - 2 * c, c),
        ]
        keyed = pygame.mask.from_threshold(arena, _ARENA_KEY, (1, 1, 1, 255))
        for part in parts:
            if keyed.overlap_area(pygame.Mask(part.size, fill=True), part.topleft):
                return None
        self._arena_corner_boxes = [
            pygame.Rect(0, 0, c, c),
            pygame.Rect(w - c, 0, c, c),
            pygame.Rect(0, h - c, c, c),
            pygame.Rect(w - c, h - c, c, c),
        ]
        return parts

    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        """Renderizado completo neobrutalista con sombras de telegrafiado, HUD, animaciones y screen shake."""
        if screen is None:
            return

        w, h = screen.get_size()
        scale = get_scale_factor(w, h)
        # Los sprites se recortan a su caja: en pantallas diminutas el texto, que tiene un tamaño
        # mínimo, se sale de las tarjetas y no se recortaría igual. Ahí se dibuja todo a mano.
        sprites = self.scene_cache_enabled and scale >= _MIN_SPRITE_SCALE

        # 1. Desplazamiento por screen shake
        ox, oy = 0, 0
        if self.shake_trauma > 0.0:
            shake = self.shake_trauma * self.shake_trauma
            max_offset = 12.0 * scale
            ox = int(max_offset * shake * math.sin(self._shake_t * 1.7))
            oy = int(max_offset * shake * math.sin(self._shake_t * 2.3))

        # 2. Fondo neobrutalista con trama de puntos y 3. arena de combate (con el shake la arena
        # se mueve y el fondo no)
        arena_rect = self.arena_rect.move(ox, oy)
        if self.scene_cache_enabled:
            self._blit_scene(screen, w, h, scale, ox, oy)
        else:
            self._draw_backdrop(screen, w, h, scale)
            self._draw_arena(screen, arena_rect, scale)

        # 4. Sombras de telegrafiado en el suelo para bombas en caída
        for bomb in self.bombs:
            if not bomb.detonated:
                fall_dur = max(0.01, bomb.fall_duration)
                prog = min(1.0, max(0.0, bomb.elapsed / fall_dur))
                shadow_r = int((10.0 * scale) + (bomb.blast_radius - 10.0 * scale) * prog)
                bx = int(bomb.target_x + ox)
                by = int(bomb.target_y + oy)

                shadow_w = shadow_r * 2 + 8
                shadow_h = int(shadow_r * 1.5) + 8
                shadow_surf = pygame.Surface((shadow_w, shadow_h), pygame.SRCALPHA)

                alpha = int(70 + 90 * prog)
                shadow_col = (INK_DARK[0], INK_DARK[1], INK_DARK[2], alpha)
                ellipse_rect = pygame.Rect(4, 4, shadow_r * 2, int(shadow_r * 1.5))
                pygame.draw.ellipse(shadow_surf, shadow_col, ellipse_rect)

                if prog > 0.55:
                    warn_alpha = int(140 + 100 * math.sin(now * 25.0))
                    warn_col = (ACCENT_CORAL[0], ACCENT_CORAL[1], ACCENT_CORAL[2], warn_alpha)
                    pygame.draw.ellipse(
                        shadow_surf,
                        warn_col,
                        ellipse_rect,
                        width=max(2, int(3 * scale)),
                    )
                    if prog > 0.75:
                        warn_font = self._font(int(20 * scale), bold=True)
                        warn_text = warn_font.render(
                            "!", True, (ACCENT_CORAL[0], ACCENT_CORAL[1], ACCENT_CORAL[2])
                        )
                        warn_text.set_alpha(warn_alpha)
                        shadow_surf.blit(warn_text, warn_text.get_rect(center=ellipse_rect.center))

                screen.blit(shadow_surf, (bx - shadow_w // 2, by - shadow_h // 2))

        # 5. Avatares de jugadores y etiquetas
        active_render_players = players if players else self.players
        for p in active_render_players:
            st = self.players_state.get(p.id)
            if not st:
                continue

            px = int(st.x + ox)
            py = int(st.y + oy)

            if st.lives <= 0:
                # Jugador eliminado: avatar grisáceo con cruz roja y etiqueta
                if sprites:
                    sprite, sx, sy = self._eliminated_sprite(p, st, scale, now)
                    screen.blit(sprite, (px + sx, py + sy))
                else:
                    self._draw_eliminated(screen, (px, py), p, st, scale, now)
                continue

            # Jugador activo: comprobar parpadeo de invulnerabilidad
            is_invulnerable = now < st.invulnerable_until
            if is_invulnerable:
                blink_phase = (int(math.floor(now * 10.0 + 1e-4)) % 2 == 0)
                if not blink_phase:
                    # En fase apagada, dibujar silueta tenue para el efecto parpadeo
                    dim_surf = (
                        self._dim_sprite(st, scale) if sprites else self._draw_dim(st, scale)
                    )
                    screen.blit(dim_surf, (px - int(st.radius + 2), py - int(st.radius + 2)))
                    continue

            # Rebote sutil al caminar
            bob_y = math.sin(now * 16.0) * (3.0 * scale) if st.input_direction != "none" else 0.0
            if sprites:
                sprite, sx, sy = self._avatar_sprite(p, int(st.radius), now)
                screen.blit(sprite, (px + sx, int(py + bob_y) + sy))
            else:
                draw_cute_avatar(
                    screen,
                    (px, int(py + bob_y)),
                    int(st.radius),
                    color_hex=p.color,
                    shape=p.shape,
                    is_pinging=False,
                    t=now,
                )

            # Placa con nombre del jugador sobre la cabeza
            tag_bottom = int(py + bob_y - st.radius - 4 * scale)
            if sprites:
                sprite, sx, sy = self._name_tag_sprite(p.name, scale)
                screen.blit(sprite, (px + sx, tag_bottom + sy))
            else:
                self._draw_name_tag(screen, px, tag_bottom, p.name, scale)

        # 6. Bombas animadas cayendo del cielo (con chispa en la mecha)
        for bomb in self.bombs:
            if not bomb.detonated:
                fall_dur = max(0.01, bomb.fall_duration)
                prog = min(1.0, max(0.0, bomb.elapsed / fall_dur))
                drop_h = 360.0 * scale
                h_offset = drop_h * ((1.0 - prog) ** 2)
                bx = int(bomb.target_x + ox)
                by = int(bomb.target_y + oy - h_offset)

                bomb_r = int((20.0 * scale) * (0.85 + 0.25 * prog))
                pygame.draw.circle(screen, INK_DARK, (bx, by), bomb_r)

                # Brillo especular
                hl_r = max(2, int(bomb_r * 0.28))
                pygame.draw.circle(
                    screen,
                    CARD_WHITE,
                    (bx - int(bomb_r * 0.35), by - int(bomb_r * 0.35)),
                    hl_r,
                )

                # Cuello metálico
                neck_w = max(6, int(bomb_r * 0.5))
                neck_h = max(4, int(bomb_r * 0.25))
                neck_rect = pygame.Rect(bx - neck_w // 2, by - bomb_r - neck_h + 1, neck_w, neck_h)
                pygame.draw.rect(screen, (130, 130, 145), neck_rect, border_radius=1)
                pygame.draw.rect(screen, INK_DARK, neck_rect, width=1, border_radius=1)

                # Mecha curva
                fuse_start = (bx, neck_rect.top)
                fuse_mid = (bx + int(10 * scale), neck_rect.top - int(8 * scale))
                fuse_tip = (bx + int(14 * scale), neck_rect.top - int(14 * scale))
                pygame.draw.lines(
                    screen,
                    (160, 120, 80),
                    False,
                    [fuse_start, fuse_mid, fuse_tip],
                    max(2, int(2 * scale)),
                )

                # Chispa animada en la punta de la mecha
                spark_pts = _star_points(
                    fuse_tip[0],
                    fuse_tip[1],
                    max(5, int(9 * scale)),
                    max(2, int(4 * scale)),
                    4,
                )
                spark_color = ACCENT_YELLOW if (int(now * 30) % 2 == 0) else ACCENT_CORAL
                pygame.draw.polygon(screen, spark_color, spark_pts)
                pygame.draw.polygon(screen, INK_DARK, spark_pts, width=1)

        # 7. Onda expansiva y partículas de detonación
        for bomb in self.bombs:
            if bomb.detonated and bomb.detonation_elapsed < bomb.explosion_duration:
                d_prog = min(1.0, max(0.0, bomb.detonation_elapsed / bomb.explosion_duration))
                bx = int(bomb.target_x + ox)
                by = int(bomb.target_y + oy)

                cur_r = int(bomb.blast_radius * (0.35 + 0.75 * (d_prog ** 0.5)))
                surf_size = cur_r * 2 + 20
                wave_surf = pygame.Surface((surf_size, surf_size), pygame.SRCALPHA)
                center_pt = (surf_size // 2, surf_size // 2)

                fade = 1.0 - d_prog
                alpha = int(240 * fade)

                # Anillo exterior
                ring_col = (ACCENT_CORAL[0], ACCENT_CORAL[1], ACCENT_CORAL[2], alpha)
                ring_w = max(2, int((6.0 * scale) * fade))
                pygame.draw.circle(wave_surf, ring_col, center_pt, cur_r, width=ring_w)

                # Núcleo interior ígneo
                core_r = max(2, int(cur_r * 0.55 * fade))
                core_col = (ACCENT_YELLOW[0], ACCENT_YELLOW[1], ACCENT_YELLOW[2], int(alpha * 0.8))
                pygame.draw.circle(wave_surf, core_col, center_pt, core_r)

                # Partículas expansivas
                num_particles = 8
                for p_idx in range(num_particles):
                    ang = 2.0 * math.pi * p_idx / num_particles + d_prog * 0.5
                    dist = cur_r * (0.8 + 0.2 * ((p_idx % 3) * 0.5))
                    px_part = center_pt[0] + int(math.cos(ang) * dist)
                    py_part = center_pt[1] + int(math.sin(ang) * dist)
                    part_r = max(2, int((5 * scale) * fade))
                    part_col = CARD_WHITE if (p_idx % 2 == 0) else ACCENT_CORAL
                    pygame.draw.circle(
                        wave_surf,
                        (part_col[0], part_col[1], part_col[2], alpha),
                        (px_part, py_part),
                        part_r,
                    )

                screen.blit(wave_surf, (bx - surf_size // 2, by - surf_size // 2))

        # 8. Barra HUD superior (Temporizador central y tarjetas de estado de jugadores)
        # Temporizador central
        remaining = max(0.0, MATCH_DURATION - self.elapsed)
        timer_str = f"⏱️ {int(math.ceil(remaining))}s"
        pill_w = int(140 * scale)
        pill_h = int(46 * scale)
        pill_rect = pygame.Rect(w // 2 - pill_w // 2, int(16 * scale), pill_w, pill_h)
        pill_fill = ACCENT_CORAL if remaining <= 10.0 else ACCENT_YELLOW
        if sprites:
            screen.blit(
                self._timer_pill(scale, pill_w, pill_h, timer_str, pill_fill), pill_rect.topleft
            )
        else:
            self._draw_timer_pill(screen, pill_rect, scale, timer_str, pill_fill)

        # Tarjetas de estado de jugadores
        if active_render_players:
            card_w = int(210 * scale)
            card_h = int(58 * scale)
            card_y = int(10 * scale)
            card_spacing = int(14 * scale)

            n_p = len(active_render_players)
            left_players = active_render_players[: (n_p + 1) // 2]
            right_players = active_render_players[(n_p + 1) // 2 :]

            player_rects: dict[str, pygame.Rect] = {}
            for idx, p in enumerate(left_players):
                cx_pos = int(20 * scale) + idx * (card_w + card_spacing)
                player_rects[p.id] = pygame.Rect(cx_pos, card_y, card_w, card_h)

            for idx, p in enumerate(right_players):
                cx_pos = (
                    w
                    - int(20 * scale)
                    - (len(right_players) - idx) * card_w
                    - (len(right_players) - 1 - idx) * card_spacing
                )
                player_rects[p.id] = pygame.Rect(cx_pos, card_y, card_w, card_h)

            for p in active_render_players:
                c_rect = player_rects.get(p.id)
                if not c_rect:
                    continue
                st = self.players_state.get(p.id)
                if sprites:
                    screen.blit(self._hud_card(p, st, scale, c_rect.size, now), c_rect.topleft)
                    if _gauge_state(st) == "cooldown":
                        self._draw_gauge(screen, c_rect, st, scale)
                else:
                    self._draw_hud_card(screen, c_rect, p, st, scale, now, with_gauge=True)

    def _draw_eliminated(
        self,
        surface: pygame.Surface,
        center: tuple[int, int],
        p: Player,
        st: BombDodgePlayerState,
        scale: float,
        now: float,
    ) -> None:
        """Avatar grisáceo con cruz roja y la etiqueta «ELIMINADO», centrado en `center`."""
        px, py = center
        draw_cute_avatar(
            surface,
            (px, py),
            int(st.radius),
            color_hex="#8D99AE",
            shape=p.shape,
            is_pinging=False,
            t=now,
        )
        x_sz = int(st.radius * 0.7)
        pygame.draw.line(
            surface,
            ACCENT_CORAL,
            (px - x_sz, py - x_sz),
            (px + x_sz, py + x_sz),
            max(2, int(3 * scale)),
        )
        pygame.draw.line(
            surface,
            ACCENT_CORAL,
            (px - x_sz, py + x_sz),
            (px + x_sz, py - x_sz),
            max(2, int(3 * scale)),
        )
        tag_font = self._font(int(11 * scale), bold=True)
        tag_surf = tag_font.render("ELIMINADO", True, INK_DARK)
        tag_rect = tag_surf.get_rect(centerx=px, top=py + int(st.radius + 4 * scale))
        _draw_shadow_card(
            surface,
            tag_rect.inflate(int(8 * scale), int(4 * scale)),
            fill=DOT_CREAM,
            radius=4,
            shadow_offset=1,
            border_width=1,
        )
        surface.blit(tag_surf, tag_rect)

    def _draw_name_tag(
        self, surface: pygame.Surface, px: int, bottom: int, name: str, scale: float
    ) -> None:
        """Placa con el nombre, centrada en `px` y con su borde inferior (texto) en `bottom`."""
        name_font = self._font(int(12 * scale), bold=True)
        name_surf = name_font.render(name, True, INK_DARK)
        name_bg = name_surf.get_rect(centerx=px, bottom=bottom)
        _draw_shadow_card(
            surface,
            name_bg.inflate(int(10 * scale), int(4 * scale)),
            fill=CARD_WHITE,
            radius=int(6 * scale),
            shadow_offset=max(1, int(2 * scale)),
            border_width=max(1, int(2 * scale)),
        )
        surface.blit(name_surf, name_bg)

    def _anchored_sprite(self, half: int, draw) -> tuple[pygame.Surface, int, int]:
        """
        Dibuja con `draw(superficie, (half, half))` sobre un lienzo transparente y lo recorta a
        lo dibujado. Devuelve el sprite y su posición respecto al punto (half, half).
        """
        canvas = self._new_sprite((2 * half, 2 * half))
        draw(canvas, (half, half))
        box = canvas.get_bounding_rect()
        sprite = canvas.subsurface(box).copy()
        return sprite, box.x - half, box.y - half

    def _eliminated_sprite(
        self, p: Player, st: BombDodgePlayerState, scale: float, now: float
    ) -> tuple[pygame.Surface, int, int]:
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = ("out", scale, st.radius, p.shape, blinking)
        cached = self._hud_sprites.get(key)
        if cached is None:
            half = 2 * max(10, int(st.radius)) + int(40 * scale)
            cached = self._anchored_sprite(
                half, lambda surface, c: self._draw_eliminated(surface, c, p, st, scale, now)
            )
            self._store_sprite(key, cached)
        return cached

    def _avatar_sprite(
        self, p: Player, radius: int, now: float
    ) -> tuple[pygame.Surface, int, int]:
        """
        El avatar son una decena de primitivas y solo cambia al parpadear (su tamaño es fijo): se
        dibuja una vez en un sprite. Son ~0,5 ms por jugador en la Raspberry Pi 3B+.
        """
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = ("avatar", p.color, p.shape, radius, blinking)
        cached = self._hud_sprites.get(key)
        if cached is None:
            cached = self._anchored_sprite(
                2 * max(10, radius),
                lambda surface, c: draw_cute_avatar(
                    surface, c, radius, color_hex=p.color, shape=p.shape, is_pinging=False, t=now
                ),
            )
            self._store_sprite(key, cached)
        return cached

    def _name_tag_sprite(self, name: str, scale: float) -> tuple[pygame.Surface, int, int]:
        """La placa del nombre (texto y tarjeta) solo depende del nombre y de la escala."""
        key = ("tag", scale, name)
        cached = self._hud_sprites.get(key)
        if cached is None:
            # Posición de la placa respecto a (centro, borde inferior) del texto: no depende de ellos.
            text_rect = self._font(int(12 * scale), bold=True).render(name, True, INK_DARK).get_rect()
            text_rect.update(-(text_rect.w // 2), -text_rect.h, text_rect.w, text_rect.h)
            card = text_rect.inflate(int(10 * scale), int(4 * scale))
            shadow = max(1, int(2 * scale))
            sprite = self._new_sprite((card.w + shadow, card.h + shadow))
            self._draw_name_tag(sprite, -card.x, -card.y, name, scale)
            cached = (sprite, card.x, card.y)
            self._store_sprite(key, cached)
        return cached

    def _draw_dim(self, st: BombDodgePlayerState, scale: float) -> pygame.Surface:
        """Silueta tenue de la fase apagada del parpadeo de invulnerabilidad."""
        dim_surf = pygame.Surface((int(st.radius * 2 + 4), int(st.radius * 2 + 4)), pygame.SRCALPHA)
        pygame.draw.circle(
            dim_surf,
            (255, 255, 255, 60),
            (int(st.radius + 2), int(st.radius + 2)),
            int(st.radius),
        )
        pygame.draw.circle(
            dim_surf,
            (INK_DARK[0], INK_DARK[1], INK_DARK[2], 80),
            (int(st.radius + 2), int(st.radius + 2)),
            int(st.radius),
            width=max(1, int(2 * scale)),
        )
        return dim_surf

    def _dim_sprite(self, st: BombDodgePlayerState, scale: float) -> pygame.Surface:
        key = ("dim", scale, st.radius)
        dim_surf = self._hud_sprites.get(key)
        if dim_surf is None:
            dim_surf = self._draw_dim(st, scale)
            if pygame.display.get_surface() is not None:
                dim_surf = dim_surf.convert_alpha()
            self._store_sprite(key, dim_surf)
        return dim_surf

    def _draw_timer_pill(
        self,
        surface: pygame.Surface,
        pill_rect: pygame.Rect,
        scale: float,
        timer_str: str,
        pill_fill: tuple[int, int, int],
    ) -> None:
        _draw_shadow_card(
            surface,
            pill_rect,
            fill=pill_fill,
            radius=int(pill_rect.h // 2),
            shadow_offset=int(4 * scale),
            border_width=int(3 * scale),
        )
        timer_font = self._font(int(22 * scale), bold=True)
        timer_surf = timer_font.render(timer_str, True, INK_DARK)
        surface.blit(timer_surf, timer_surf.get_rect(center=pill_rect.center))

    def _timer_pill(
        self, scale: float, pill_w: int, pill_h: int, timer_str: str, pill_fill: tuple[int, int, int]
    ) -> pygame.Surface:
        """
        El temporizador solo cambia una vez por segundo (y de color en los últimos diez): se dibuja
        una vez por valor en un sprite con transparencia.
        """
        key = ("pill", scale, pill_w, pill_h, timer_str, pill_fill)
        sprite = self._hud_sprites.get(key)
        if sprite is None:
            shadow = int(4 * scale)
            sprite = self._new_sprite((pill_w + shadow, pill_h + shadow))
            self._draw_timer_pill(sprite, pygame.Rect(0, 0, pill_w, pill_h), scale, timer_str, pill_fill)
            self._store_sprite(key, sprite)
        return sprite

    def _new_sprite(self, size: tuple[int, int]) -> pygame.Surface:
        sprite = pygame.Surface(size, pygame.SRCALPHA)
        if pygame.display.get_surface() is not None:
            sprite = sprite.convert_alpha()
        return sprite

    def _store_sprite(self, key: tuple, sprite: pygame.Surface) -> None:
        if len(self._hud_sprites) >= 200:
            self._hud_sprites.clear()
        self._hud_sprites[key] = sprite

    def _hud_card(
        self,
        p: Player,
        st: BombDodgePlayerState | None,
        scale: float,
        size: tuple[int, int],
        now: float,
    ) -> pygame.Surface:
        """
        La tarjeta (marco, avatar, nombre, corazones y el cartel DASH!/OUT) solo cambia con las
        vidas, el parpadeo del avatar o al gastar el dash: se dibuja una vez por estado en un
        sprite. Mientras el dash se recarga el medidor cambia en cada fotograma y se dibuja a
        mano encima. Dibujar las tarjetas cuesta ~6 ms con cuatro jugadores en la Raspberry Pi 3B+.
        """
        lives = st.lives if st else 0
        gauge = _gauge_state(st)
        blinking = (now % 3.6) > 3.45  # el mismo criterio que draw_cute_avatar
        key = ("card", scale, size, p.name, p.color, p.shape, lives, gauge, blinking)
        sprite = self._hud_sprites.get(key)
        if sprite is None:
            shadow = max(2, int(3 * scale))
            sprite = self._new_sprite((size[0] + shadow, size[1] + shadow))
            self._draw_hud_card(
                sprite, pygame.Rect(0, 0, *size), p, st, scale, now, with_gauge=gauge != "cooldown"
            )
            self._store_sprite(key, sprite)
        return sprite

    def _draw_hud_card(
        self,
        surface: pygame.Surface,
        c_rect: pygame.Rect,
        p: Player,
        st: BombDodgePlayerState | None,
        scale: float,
        now: float,
        with_gauge: bool,
    ) -> None:
        is_eliminated = st is None or st.lives <= 0
        card_fill = (245, 245, 248) if is_eliminated else CARD_WHITE

        _draw_shadow_card(
            surface,
            c_rect,
            fill=card_fill,
            radius=int(14 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(3 * scale)),
        )

        # Icono de avatar mini
        avatar_cx = c_rect.x + int(24 * scale)
        avatar_cy = c_rect.centery
        draw_cute_avatar(
            surface,
            (avatar_cx, avatar_cy),
            int(15 * scale),
            color_hex=p.color if not is_eliminated else "#8D99AE",
            shape=p.shape,
            is_pinging=False,
            t=now,
        )

        # Nombre
        p_name = p.name if len(p.name) <= 9 else (p.name[:8] + "…")
        name_f = self._font(int(14 * scale), bold=True)
        name_col = (140, 140, 150) if is_eliminated else INK_DARK
        name_s = name_f.render(p_name, True, name_col)
        surface.blit(name_s, (c_rect.x + int(46 * scale), c_rect.y + int(8 * scale)))

        # 3 Corazones de vida
        lives = st.lives if st else 0
        heart_y = c_rect.y + int(38 * scale)
        for h_idx in range(INITIAL_LIVES):
            hx = c_rect.x + int(54 * scale) + h_idx * int(18 * scale)
            _draw_heart(
                surface,
                (hx, heart_y),
                size=int(14 * scale),
                filled=(h_idx < lives),
                border_width=max(1, int(2 * scale)),
            )

        if with_gauge:
            self._draw_gauge(surface, c_rect, st, scale)

    def _draw_gauge(
        self,
        surface: pygame.Surface,
        c_rect: pygame.Rect,
        st: BombDodgePlayerState | None,
        scale: float,
    ) -> None:
        """Indicador / medidor de recarga de Dash."""
        is_eliminated = st is None or st.lives <= 0
        gauge_w = int(58 * scale)
        gauge_h = int(24 * scale)
        gauge_rect = pygame.Rect(
            c_rect.right - gauge_w - int(8 * scale),
            c_rect.centery - gauge_h // 2,
            gauge_w,
            gauge_h,
        )

        if is_eliminated:
            pygame.draw.rect(
                surface, (220, 220, 225), gauge_rect, border_radius=int(gauge_h // 2)
            )
            pygame.draw.rect(
                surface,
                (150, 150, 160),
                gauge_rect,
                width=1,
                border_radius=int(gauge_h // 2),
            )
            lbl = self._font(int(10 * scale), bold=True).render(
                "OUT", True, (120, 120, 130)
            )
            surface.blit(lbl, lbl.get_rect(center=gauge_rect.center))
        elif st and st.dash_cooldown_remaining <= 0.0:
            pygame.draw.rect(
                surface, ACCENT_MINT, gauge_rect, border_radius=int(gauge_h // 2)
            )
            pygame.draw.rect(
                surface,
                INK_DARK,
                gauge_rect,
                width=max(1, int(2 * scale)),
                border_radius=int(gauge_h // 2),
            )
            lbl = self._font(int(10 * scale), bold=True).render("DASH!", True, INK_DARK)
            surface.blit(lbl, lbl.get_rect(center=gauge_rect.center))
        elif st:
            cd_ratio = max(
                0.0, min(1.0, 1.0 - (st.dash_cooldown_remaining / DASH_COOLDOWN))
            )
            pygame.draw.rect(
                surface, DOT_CREAM, gauge_rect, border_radius=int(gauge_h // 2)
            )
            fill_w = int(gauge_w * cd_ratio)
            if fill_w > 0:
                fill_subrect = pygame.Rect(gauge_rect.x, gauge_rect.y, fill_w, gauge_h)
                pygame.draw.rect(
                    surface,
                    ACCENT_YELLOW,
                    fill_subrect,
                    border_radius=int(gauge_h // 2),
                )
            pygame.draw.rect(
                surface,
                INK_DARK,
                gauge_rect,
                width=max(1, int(2 * scale)),
                border_radius=int(gauge_h // 2),
            )
            cd_text = f"{st.dash_cooldown_remaining:.1f}s"
            lbl = self._font(int(10 * scale), bold=True).render(cd_text, True, INK_DARK)
            surface.blit(lbl, lbl.get_rect(center=gauge_rect.center))
