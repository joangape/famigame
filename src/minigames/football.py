from __future__ import annotations

from dataclasses import dataclass
import math
import random
import threading

import pygame

from src.audio import SoundEngine
from src.host_ui import (
    ACCENT_CORAL,
    ACCENT_YELLOW,
    CARD_WHITE,
    INK_DARK,
    _draw_shadow_card,
    draw_cute_avatar,
)
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore, _draw_neobrutalist_background
from src.state import Player

# Todo se mide en unidades lógicas de una pantalla de 1280x720 y se escala al dibujar.
FIELD = pygame.Rect(60, 132, 1160, 560)
GOAL_DEPTH: float = 44.0
GOAL_MOUTH: float = 190.0
POST_RADIUS: float = 7.0

PLAYER_RADIUS: float = 24.0
PLAYER_MAX_SPEED: float = 270.0
PLAYER_ACCEL: float = 1600.0
PLAYER_BRAKE: float = 7.0  # frenado exponencial al soltar la cruceta (1/s)
PLAYER_MASS: float = 5.0
PLAYER_RESTITUTION: float = 0.2

BALL_RADIUS: float = 13.0
BALL_MASS: float = 1.0
BALL_ROLLING_FRICTION: float = 160.0  # deceleración constante sobre el césped (u/s²)
BALL_DRAG: float = 0.35  # resistencia proporcional a la velocidad (1/s)
BALL_MAX_SPEED: float = 950.0
WALL_RESTITUTION: float = 0.8
CONTACT_RESTITUTION: float = 0.5

# Zona de impacto: igual para todos y circular alrededor del jugador.
KICK_REACH: float = 18.0
KICK_RADIUS: float = PLAYER_RADIUS + BALL_RADIUS + KICK_REACH
KICK_SPEED: float = 620.0
KICK_COOLDOWN: float = 0.35

GOALS_TO_WIN: int = 3
CELEBRATION_TIME: float = 2.0
MAX_SUBSTEP: float = 1.0 / 240.0

LEFT = "left"
RIGHT = "right"
TEAM_NAMES = {LEFT: "ROJO", RIGHT: "AZUL"}
TEAM_COLORS = {LEFT: ACCENT_CORAL, RIGHT: (56, 189, 248)}

WIN_POINTS: int = 100
LOSE_POINTS: int = 40
DRAW_POINTS: int = 60
KICK_HAPTIC: list[int] = [25]
GOAL_HAPTIC: list[int] = [60, 40, 60]

FOOTBALL_INFO = MinigameInfo(
    id="football",
    title="¡Partido de Fútbol!",
    subtitle="¡Gana el primer equipo que marque 3 goles!",
    instructions="Muévete con la cruceta, empuja la pelota y chuta con [A]. Gana el primer equipo que marque 3 goles.",
    controls_hint="Cruceta: Moverse | [A]: Chutar",
    duration=5.0,
)

DIRECTION_VECTORS: dict[str, tuple[float, float]] = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "none": (0.0, 0.0),
}


@dataclass
class Footballer:
    player: Player
    team: str
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    direction: str = "none"
    kick_cooldown: float = 0.0
    kick_flash: float = 0.0
    connected: bool = True


@dataclass
class Ball:
    x: float = float(FIELD.centerx)
    y: float = float(FIELD.centery)
    vx: float = 0.0
    vy: float = 0.0


def _goal_line(side: str) -> float:
    return float(FIELD.left if side == LEFT else FIELD.right)


def _posts() -> list[tuple[float, float]]:
    top = FIELD.centery - GOAL_MOUTH / 2
    bottom = FIELD.centery + GOAL_MOUTH / 2
    return [(x, y) for x in (FIELD.left, FIELD.right) for y in (top, bottom)]


class FootballMinigame(BaseMinigame):
    """
    Fútbol por equipos. Los jugadores empujan la pelota al chocar con ella y la
    chutan con [A] si está dentro de su zona de impacto. Gana quien marque 3 goles.
    """

    def __init__(
        self,
        info: MinigameInfo = FOOTBALL_INFO,
        players: list[Player] | None = None,
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        # Las entradas llegan desde el hilo del servidor mientras el principal simula.
        self._lock = threading.RLock()
        self._fonts: dict[int, pygame.font.Font] = {}
        super().__init__(
            info=info,
            players=players or [],
            screen_size=screen_size,
            sound_engine=sound_engine,
        )

    # ------------------------------------------------------------------ estado

    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        with self._lock:
            self.players = list(players)
            self.screen_size = screen_size
            self.elapsed = 0.0
            self.goals = {LEFT: 0, RIGHT: 0}
            self.celebration = 0.0
            self.last_scorer: str | None = None
            self.ball = Ball()
            self._haptics: list[tuple[str, list[int]]] = []
            self._sounds: list[tuple[str, str]] = []

            shuffled = list(self.players)
            random.shuffle(shuffled)
            half = len(shuffled) // 2
            groups = [shuffled[:half], shuffled[half:]]
            random.shuffle(groups)  # el jugador sobrante cae en cualquiera de los dos
            self.set_teams([p.id for p in groups[0]], [p.id for p in groups[1]])

    def set_teams(self, left_ids: list[str], right_ids: list[str]) -> None:
        """Asigna los equipos y coloca a todos para el saque inicial."""
        with self._lock:
            by_id = {p.id: p for p in self.players}
            self.footballers: dict[str, Footballer] = {}
            for team, ids in ((LEFT, left_ids), (RIGHT, right_ids)):
                for pid in ids:
                    self.footballers[pid] = Footballer(by_id[pid], team, 0.0, 0.0)
            self._kickoff()

    def team_of(self, player_id: str) -> str | None:
        f = self.footballers.get(player_id)
        return f.team if f else None

    def _kickoff(self) -> None:
        self.ball = Ball()
        for team in (LEFT, RIGHT):
            members = [f for f in self.footballers.values() if f.team == team]
            per_column = 3
            for i, f in enumerate(members):
                column, row = divmod(i, per_column)
                rows = min(per_column, len(members) - column * per_column)
                depth = FIELD.width * (0.30 - 0.13 * column)
                f.x = FIELD.centerx - depth if team == LEFT else FIELD.centerx + depth
                f.y = FIELD.top + FIELD.height * (row + 1) / (rows + 1)
                f.vx = f.vy = 0.0
                f.kick_cooldown = 0.0

    # ------------------------------------------------------------------ entradas

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        with self._lock:
            f = self.footballers.get(player.id)
            if f is None or not f.connected or self.is_finished():
                return False

            if action in ("direction", "direction_change") or direction is not None:
                target = (direction or "none").lower()
                if target not in DIRECTION_VECTORS:
                    return False
                f.direction = target
                return True

            if action in ("press", "button_down", "button") and button == "a":
                return self._kick(f)
            return False

    def _kick(self, f: Footballer) -> bool:
        if f.kick_cooldown > 0.0 or self.celebration > 0.0:
            return False
        f.kick_cooldown = KICK_COOLDOWN
        f.kick_flash = 0.2
        dx, dy = self.ball.x - f.x, self.ball.y - f.y
        dist = math.hypot(dx, dy)
        if dist > KICK_RADIUS:
            return True  # chut al aire: gasta el turno, no mueve la pelota
        nx, ny = (dx / dist, dy / dist) if dist > 1e-6 else (1.0 if f.team == LEFT else -1.0, 0.0)
        # Misma fuerza para todos; la carrera del jugador suma un poco de efecto.
        self.ball.vx = nx * KICK_SPEED + f.vx * 0.4
        self.ball.vy = ny * KICK_SPEED + f.vy * 0.4
        self._cap_ball_speed()
        self._haptics.append((f.player.id, list(KICK_HAPTIC)))
        self.sound_engine.play("shoot")
        return True

    def disconnect_player(self, player_id: str) -> None:
        with self._lock:
            f = self.footballers.get(player_id)
            if f is not None:
                f.connected = False
                f.direction = "none"
                f.vx = f.vy = 0.0

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        with self._lock:
            pending, self._haptics = self._haptics, []
            return pending

    def drain_sounds(self) -> list[tuple[str, str]]:
        with self._lock:
            pending, self._sounds = self._sounds, []
            return pending

    # ------------------------------------------------------------------ física

    def update(self, dt: float) -> None:
        dt = min(0.05, max(0.0, dt))
        with self._lock:
            if self.is_finished():
                return
            self.elapsed += dt
            for f in self.footballers.values():
                f.kick_cooldown = max(0.0, f.kick_cooldown - dt)
                f.kick_flash = max(0.0, f.kick_flash - dt)

            if self.celebration > 0.0:
                self.celebration = max(0.0, self.celebration - dt)
                if self.celebration == 0.0 and not self._match_over():
                    self._kickoff()
                return

            steps = max(1, math.ceil(dt / MAX_SUBSTEP))
            h = dt / steps
            for _ in range(steps):
                self._step(h)
                if self.celebration > 0.0:
                    break

    def _active(self) -> list[Footballer]:
        return [f for f in self.footballers.values() if f.connected]

    def _step(self, h: float) -> None:
        active = self._active()
        for f in active:
            self._move_player(f, h)
        # Varias pasadas para que los grupos de jugadores se separen bien.
        for _ in range(3):
            for i, a in enumerate(active):
                for b in active[i + 1:]:
                    self._collide_players(a, b)
            for f in active:
                self._clamp_player(f)
        for f in active:
            self._collide_player_ball(f)
        self._move_ball(h)

    def _move_player(self, f: Footballer, h: float) -> None:
        dx, dy = DIRECTION_VECTORS.get(f.direction, (0.0, 0.0))
        if dx or dy:
            f.vx += dx * PLAYER_ACCEL * h
            f.vy += dy * PLAYER_ACCEL * h
            speed = math.hypot(f.vx, f.vy)
            if speed > PLAYER_MAX_SPEED:
                f.vx *= PLAYER_MAX_SPEED / speed
                f.vy *= PLAYER_MAX_SPEED / speed
        else:
            damping = math.exp(-PLAYER_BRAKE * h)
            f.vx *= damping
            f.vy *= damping
        f.x += f.vx * h
        f.y += f.vy * h

    @staticmethod
    def _clamp_player(f: Footballer) -> None:
        r = PLAYER_RADIUS
        if f.x < FIELD.left + r:
            f.x, f.vx = FIELD.left + r, max(0.0, f.vx)
        elif f.x > FIELD.right - r:
            f.x, f.vx = FIELD.right - r, min(0.0, f.vx)
        if f.y < FIELD.top + r:
            f.y, f.vy = FIELD.top + r, max(0.0, f.vy)
        elif f.y > FIELD.bottom - r:
            f.y, f.vy = FIELD.bottom - r, min(0.0, f.vy)

    @staticmethod
    def _collide_players(a: Footballer, b: Footballer) -> None:
        dx, dy = b.x - a.x, b.y - a.y
        dist = math.hypot(dx, dy)
        overlap = 2 * PLAYER_RADIUS - dist
        if overlap <= 0.0:
            return
        nx, ny = (dx / dist, dy / dist) if dist > 1e-6 else (1.0, 0.0)
        a.x -= nx * overlap / 2
        a.y -= ny * overlap / 2
        b.x += nx * overlap / 2
        b.y += ny * overlap / 2
        approach = (a.vx - b.vx) * nx + (a.vy - b.vy) * ny
        if approach > 0.0:  # masas iguales: cada uno recibe la mitad del impulso
            j = (1 + PLAYER_RESTITUTION) * approach / 2
            a.vx -= j * nx
            a.vy -= j * ny
            b.vx += j * nx
            b.vy += j * ny

    def _collide_player_ball(self, f: Footballer) -> None:
        ball = self.ball
        dx, dy = ball.x - f.x, ball.y - f.y
        dist = math.hypot(dx, dy)
        overlap = PLAYER_RADIUS + BALL_RADIUS - dist
        if overlap <= 0.0:
            return
        nx, ny = (dx / dist, dy / dist) if dist > 1e-6 else (1.0, 0.0)
        ball.x += nx * overlap
        ball.y += ny * overlap
        approach = (f.vx - ball.vx) * nx + (f.vy - ball.vy) * ny
        if approach > 0.0:
            inv = 1 / PLAYER_MASS + 1 / BALL_MASS
            j = (1 + CONTACT_RESTITUTION) * approach / inv
            ball.vx += j / BALL_MASS * nx
            ball.vy += j / BALL_MASS * ny
            f.vx -= j / PLAYER_MASS * nx
            f.vy -= j / PLAYER_MASS * ny
            self._cap_ball_speed()

    def _cap_ball_speed(self) -> None:
        speed = math.hypot(self.ball.vx, self.ball.vy)
        if speed > BALL_MAX_SPEED:
            self.ball.vx *= BALL_MAX_SPEED / speed
            self.ball.vy *= BALL_MAX_SPEED / speed

    def _move_ball(self, h: float) -> None:
        ball = self.ball
        speed = math.hypot(ball.vx, ball.vy)
        if speed > 0.0:
            new_speed = max(0.0, speed * math.exp(-BALL_DRAG * h) - BALL_ROLLING_FRICTION * h)
            ball.vx *= new_speed / speed
            ball.vy *= new_speed / speed
        ball.x += ball.vx * h
        ball.y += ball.vy * h

        r = BALL_RADIUS
        in_mouth = abs(ball.y - FIELD.centery) < GOAL_MOUTH / 2 - r
        inside_goal = ball.x < FIELD.left or ball.x > FIELD.right

        if inside_goal:
            # Dentro de la portería: rebota en la red (fondo y laterales).
            side = LEFT if ball.x < FIELD.left else RIGHT
            back = FIELD.left - GOAL_DEPTH + r if side == LEFT else FIELD.right + GOAL_DEPTH - r
            if (side == LEFT and ball.x < back) or (side == RIGHT and ball.x > back):
                ball.x, ball.vx = back, -ball.vx * 0.3
            top, bottom = FIELD.centery - GOAL_MOUTH / 2 + r, FIELD.centery + GOAL_MOUTH / 2 - r
            if ball.y < top:
                ball.y, ball.vy = top, abs(ball.vy) * 0.3
            elif ball.y > bottom:
                ball.y, ball.vy = bottom, -abs(ball.vy) * 0.3
            if abs(ball.x - _goal_line(side)) >= r:  # la pelota entera ha cruzado la línea
                self._score(RIGHT if side == LEFT else LEFT)
            return

        if ball.y < FIELD.top + r:
            ball.y, ball.vy = FIELD.top + r, abs(ball.vy) * WALL_RESTITUTION
        elif ball.y > FIELD.bottom - r:
            ball.y, ball.vy = FIELD.bottom - r, -abs(ball.vy) * WALL_RESTITUTION
        if not in_mouth:
            if ball.x < FIELD.left + r:
                ball.x, ball.vx = FIELD.left + r, abs(ball.vx) * WALL_RESTITUTION
            elif ball.x > FIELD.right - r:
                ball.x, ball.vx = FIELD.right - r, -abs(ball.vx) * WALL_RESTITUTION

        for px, py in _posts():
            dx, dy = ball.x - px, ball.y - py
            dist = math.hypot(dx, dy)
            overlap = r + POST_RADIUS - dist
            if overlap > 0.0 and dist > 1e-6:
                nx, ny = dx / dist, dy / dist
                ball.x += nx * overlap
                ball.y += ny * overlap
                normal_speed = ball.vx * nx + ball.vy * ny
                if normal_speed < 0.0:
                    ball.vx -= (1 + WALL_RESTITUTION) * normal_speed * nx
                    ball.vy -= (1 + WALL_RESTITUTION) * normal_speed * ny

    def _score(self, team: str) -> None:
        self.goals[team] += 1
        self.last_scorer = team
        self.celebration = CELEBRATION_TIME
        for f in self.footballers.values():
            f.direction = "none"
            f.vx = f.vy = 0.0
            if f.connected and f.team == team:
                self._haptics.append((f.player.id, list(GOAL_HAPTIC)))
        self.sound_engine.play("score")

    # ------------------------------------------------------------------ resultado

    def _teams_present(self) -> set[str]:
        return {f.team for f in self._active()}

    def _match_over(self) -> bool:
        return max(self.goals.values()) >= GOALS_TO_WIN

    def winner(self) -> str | None:
        """Equipo ganador, o None si hay empate o la partida sigue."""
        with self._lock:
            for team in (LEFT, RIGHT):
                if self.goals[team] >= GOALS_TO_WIN:
                    return team
            present = self._teams_present()
            if len(present) == 1 and len(self.footballers) > 1:
                return present.pop()
            return None

    def is_finished(self) -> bool:
        with self._lock:
            if self._match_over():
                return self.celebration == 0.0  # se ve el último gol antes de acabar
            # Si un equipo se queda sin nadie, la partida termina.
            return len(self._teams_present()) < 2

    def get_scores(self) -> list[PlayerScore]:
        with self._lock:
            winner = self.winner()
            entries = []
            for f in self.footballers.values():
                if not f.connected:
                    points, place = 0, 2
                elif winner is None:
                    points, place = DRAW_POINTS, 0
                elif f.team == winner:
                    points, place = WIN_POINTS, 0
                else:
                    points, place = LOSE_POINTS, 1
                entries.append((place, f.player.number, f.player, points))
            entries.sort(key=lambda e: (e[0], e[1]))
            scores: list[PlayerScore] = []
            rank = 1
            for i, (place, _, player, points) in enumerate(entries):
                if i > 0 and place > entries[i - 1][0]:
                    rank = i + 1
                scores.append(PlayerScore(player=player, round_score=points, total_score=points, rank=rank))
            return scores

    # ------------------------------------------------------------------ dibujo

    def _font(self, size: int) -> pygame.font.Font:
        size = max(10, size)
        if size not in self._fonts:
            if not pygame.font.get_init():
                pygame.font.init()
            font = pygame.font.Font(None, int(size * 1.35))
            font.set_bold(True)
            self._fonts[size] = font
        return self._fonts[size]

    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        if screen is None:
            return
        with self._lock:
            w, h = screen.get_size()
            s = min(w / 1280.0, h / 720.0)
            ox, oy = (w - 1280 * s) / 2, (h - 720 * s) / 2

            def pt(x: float, y: float) -> tuple[int, int]:
                return int(ox + x * s), int(oy + y * s)

            def rect(r: pygame.Rect | tuple) -> pygame.Rect:
                r = pygame.Rect(r)
                left, top = pt(r.left, r.top)
                return pygame.Rect(left, top, int(r.width * s), int(r.height * s))

            _draw_neobrutalist_background(screen, w, h)
            self._render_field(screen, s, pt, rect)
            self._render_players(screen, s, pt, now)
            self._render_ball(screen, s, pt)
            self._render_hud(screen, s, pt, now)
            if self.celebration > 0.0 and self.last_scorer:
                self._render_goal_banner(screen, s, pt)

    def _render_field(self, screen, s, pt, rect) -> None:
        line = max(2, int(3 * s))
        grass, stripe = (126, 214, 160), (114, 202, 148)
        top = FIELD.centery - GOAL_MOUTH / 2

        for side, x in ((LEFT, FIELD.left - GOAL_DEPTH), (RIGHT, FIELD.right)):
            goal = rect((x, top, GOAL_DEPTH, GOAL_MOUTH))
            pygame.draw.rect(screen, CARD_WHITE, goal)
            step = max(6, int(12 * s))
            for gx in range(goal.left, goal.right, step):
                pygame.draw.line(screen, (200, 200, 210), (gx, goal.top), (gx, goal.bottom), 1)
            for gy in range(goal.top, goal.bottom, step):
                pygame.draw.line(screen, (200, 200, 210), (goal.left, gy), (goal.right, gy), 1)
            pygame.draw.rect(screen, TEAM_COLORS[side], goal, width=max(3, int(5 * s)))

        field = rect(FIELD)
        _draw_shadow_card(screen, field, fill=grass, radius=0,
                          shadow_offset=int(8 * s), border_width=0)
        band = FIELD.width / 10
        for i in range(0, 10, 2):
            pygame.draw.rect(screen, stripe, rect((FIELD.left + i * band, FIELD.top, band, FIELD.height)))

        white = CARD_WHITE
        pygame.draw.line(screen, white, pt(FIELD.centerx, FIELD.top), pt(FIELD.centerx, FIELD.bottom), line)
        pygame.draw.circle(screen, white, pt(*FIELD.center), int(80 * s), line)
        pygame.draw.circle(screen, white, pt(*FIELD.center), max(3, int(5 * s)))
        for side in (LEFT, RIGHT):
            area_w, area_h = 120, 300
            x = FIELD.left if side == LEFT else FIELD.right - area_w
            pygame.draw.rect(screen, white, rect((x, FIELD.centery - area_h / 2, area_w, area_h)), line)

        pygame.draw.rect(screen, INK_DARK, field, width=max(3, int(5 * s)))
        # Hueco de la portería en la banda de fondo.
        for x in (FIELD.left, FIELD.right):
            pygame.draw.line(screen, white, pt(x, top), pt(x, top + GOAL_MOUTH), max(3, int(5 * s)))
        for px, py in _posts():
            pygame.draw.circle(screen, CARD_WHITE, pt(px, py), max(3, int(POST_RADIUS * s)))
            pygame.draw.circle(screen, INK_DARK, pt(px, py), max(3, int(POST_RADIUS * s)), max(1, int(2 * s)))

    def _render_players(self, screen, s, pt, now) -> None:
        for f in self.footballers.values():
            if not f.connected:
                continue
            center = pt(f.x, f.y)
            color = TEAM_COLORS[f.team]
            zone = int(KICK_RADIUS * s)
            ring = pygame.Surface((zone * 2 + 4, zone * 2 + 4), pygame.SRCALPHA)
            alpha = 200 if f.kick_flash > 0.0 else (90 if f.kick_cooldown == 0.0 else 40)
            pygame.draw.circle(ring, (*color, alpha), (zone + 2, zone + 2), zone, max(2, int(3 * s)))
            screen.blit(ring, (center[0] - zone - 2, center[1] - zone - 2))

            radius = int(PLAYER_RADIUS * s)
            pygame.draw.circle(screen, color, (center[0], center[1] + int(4 * s)), radius + int(5 * s))
            pygame.draw.circle(screen, INK_DARK, (center[0], center[1] + int(4 * s)), radius + int(5 * s),
                               max(1, int(2 * s)))
            draw_cute_avatar(screen, center, radius, color_hex=f.player.color,
                             shape=f.player.shape, is_pinging=False, t=now)
            name = self._font(int(12 * s)).render(f.player.name[:10], True, INK_DARK)
            tag = name.get_rect(centerx=center[0], top=center[1] + radius + int(8 * s))
            pygame.draw.rect(screen, CARD_WHITE, tag.inflate(int(8 * s), int(2 * s)), border_radius=6)
            screen.blit(name, tag)

    def _render_ball(self, screen, s, pt) -> None:
        center = pt(self.ball.x, self.ball.y)
        r = max(4, int(BALL_RADIUS * s))
        shadow = (center[0] + int(3 * s), center[1] + int(4 * s))
        pygame.draw.circle(screen, (90, 160, 120), shadow, r)
        pygame.draw.circle(screen, CARD_WHITE, center, r)
        # Los parches giran con el recorrido de la pelota.
        spin = (self.ball.x + self.ball.y) / BALL_RADIUS
        for i in range(3):
            a = spin + i * 2 * math.pi / 3
            pygame.draw.circle(screen, INK_DARK,
                               (int(center[0] + math.cos(a) * r * 0.5), int(center[1] + math.sin(a) * r * 0.5)),
                               max(2, int(r * 0.28)))
        pygame.draw.circle(screen, INK_DARK, center, r, max(1, int(2 * s)))

    def _render_hud(self, screen, s, pt, now) -> None:
        board = pygame.Rect(0, 0, int(380 * s), int(64 * s))
        board.midtop = pt(640, 22)
        _draw_shadow_card(screen, board, fill=CARD_WHITE, radius=int(16 * s),
                          shadow_offset=int(5 * s), border_width=max(2, int(4 * s)))
        half = board.width // 2
        for i, team in enumerate((LEFT, RIGHT)):
            part = pygame.Rect(board.x + i * half, board.y, half, board.height).inflate(-int(10 * s), -int(10 * s))
            pygame.draw.rect(screen, TEAM_COLORS[team], part, border_radius=int(10 * s))
            label = self._font(int(18 * s)).render(TEAM_NAMES[team], True, INK_DARK)
            goals = self._font(int(34 * s)).render(str(self.goals[team]), True, INK_DARK)
            if team == LEFT:
                screen.blit(label, label.get_rect(midleft=(part.left + int(12 * s), part.centery)))
                screen.blit(goals, goals.get_rect(midright=(part.right - int(12 * s), part.centery)))
            else:
                screen.blit(goals, goals.get_rect(midleft=(part.left + int(12 * s), part.centery)))
                screen.blit(label, label.get_rect(midright=(part.right - int(12 * s), part.centery)))

        hint = self._font(int(14 * s)).render(f"¡Gana el primero en marcar {GOALS_TO_WIN}!", True, INK_DARK)
        screen.blit(hint, hint.get_rect(midtop=(board.centerx, board.bottom + int(10 * s))))

        # Plantillas a cada lado del marcador.
        for team in (LEFT, RIGHT):
            members = [f for f in self.footballers.values() if f.team == team]
            for i, f in enumerate(members):
                step = 34
                x = 640 - 230 - i * step if team == LEFT else 640 + 230 + i * step
                draw_cute_avatar(screen, pt(x, 54), int(14 * s),
                                 color_hex=f.player.color if f.connected else "#8D99AE",
                                 shape=f.player.shape, is_pinging=False, t=now)
                pygame.draw.line(screen, TEAM_COLORS[team], pt(x - 12, 76), pt(x + 12, 76), max(2, int(4 * s)))

    def _render_goal_banner(self, screen, s, pt) -> None:
        card = pygame.Rect(0, 0, int(560 * s), int(130 * s))
        card.center = pt(*FIELD.center)
        _draw_shadow_card(screen, card, fill=ACCENT_YELLOW, radius=int(24 * s),
                          shadow_offset=int(10 * s), border_width=max(3, int(6 * s)))
        title = self._font(int(52 * s)).render("¡GOOOL!", True, INK_DARK)
        screen.blit(title, title.get_rect(center=(card.centerx, card.centery - int(18 * s))))
        team = self.last_scorer or LEFT
        sub = self._font(int(20 * s)).render(f"Marca el equipo {TEAM_NAMES[team]}", True, INK_DARK)
        pill = sub.get_rect(center=(card.centerx, card.centery + int(36 * s))).inflate(int(24 * s), int(8 * s))
        pygame.draw.rect(screen, TEAM_COLORS[team], pill, border_radius=pill.height // 2)
        pygame.draw.rect(screen, INK_DARK, pill, width=max(1, int(2 * s)), border_radius=pill.height // 2)
        screen.blit(sub, sub.get_rect(center=pill.center))
