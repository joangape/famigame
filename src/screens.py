from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import TYPE_CHECKING
import pygame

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
    draw_crown_icon,
    draw_cute_avatar,
    hex_to_rgb,
)
from src.state import Player

if TYPE_CHECKING:
    from src.minigames.coop import TeamResult


_BACKGROUND_CACHE: dict[tuple[int, int], pygame.Surface] = {}
_BACKGROUND_CACHE_MAX = 4


def _draw_neobrutalist_background_uncached(screen: pygame.Surface, w: int, h: int) -> None:
    screen.fill(BG_CREAM)
    step = 36
    for y in range(18, h, step):
        offset = (step // 2) if ((y // step) % 2 == 1) else 0
        for x in range(18 + offset, w, step):
            pygame.draw.circle(screen, DOT_CREAM, (x, y), 4)


def _neobrutalist_background(w: int, h: int) -> pygame.Surface:
    """Fondo de puntos ya dibujado (727 círculos a 1280x720) para ese tamaño."""
    key = (w, h)
    background = _BACKGROUND_CACHE.get(key)
    if background is None:
        background = pygame.Surface((w, h))
        _draw_neobrutalist_background_uncached(background, w, h)
        if pygame.display.get_surface():
            background = background.convert()
        if len(_BACKGROUND_CACHE) >= _BACKGROUND_CACHE_MAX:
            _BACKGROUND_CACHE.clear()
        _BACKGROUND_CACHE[key] = background
    return background


def _draw_neobrutalist_background(screen: pygame.Surface, w: int, h: int) -> None:
    # El fondo no cambia entre fotogramas: se dibuja una vez por tamaño y se copia.
    screen.blit(_neobrutalist_background(w, h), (0, 0))


def _render_wrapped_text(
    surface: pygame.Surface,
    text: str,
    font: pygame.font.Font,
    color: tuple[int, int, int],
    rect: pygame.Rect,
    line_spacing: int = 4,
) -> None:
    words = text.split(" ")
    lines: list[str] = []
    current_line = ""
    for word in words:
        test_line = f"{current_line} {word}".strip()
        if font.size(test_line)[0] <= rect.width:
            current_line = test_line
        else:
            if current_line:
                lines.append(current_line)
            current_line = word
    if current_line:
        lines.append(current_line)

    line_h = font.get_linesize()
    total_h = len(lines) * line_h + max(0, len(lines) - 1) * line_spacing
    start_y = rect.y + max(0, (rect.height - total_h) // 2)
    for i, line in enumerate(lines):
        line_surf = font.render(line, True, color)
        line_rect = line_surf.get_rect(
            centerx=rect.centerx,
            top=start_y + i * (line_h + line_spacing),
        )
        surface.blit(line_surf, line_rect)


@dataclass
class MinigameInfo:
    id: str
    title: str
    subtitle: str
    instructions: str
    controls_hint: str
    duration: float = 3.0
    cooperative: bool = False  # todos forman un solo equipo (EPIC-07)


class IntroRenderer:
    def __init__(self, minigame: MinigameInfo | None = None) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.minigame: MinigameInfo | None = minigame
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        # Copia ya dibujada de todo lo que no cambia entre fotogramas (ver _scene).
        self.scene_cache_enabled: bool = True
        self._scene_cache: dict[tuple, tuple] = {}

    def set_minigame(self, minigame: MinigameInfo) -> None:
        self.minigame = minigame

    def _font(self, size: int, bold: bool = True) -> pygame.font.Font:
        sz = max(10, size)
        key = (sz, bold)
        if key not in self._fonts:
            font = pygame.font.Font(None, int(sz * 1.35))
            font.set_bold(bold)
            self._fonts[key] = font
        return self._fonts[key]

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if player.is_capitan and action == "press" and button == "a":
            return True
        return False

    def render(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
        elapsed: float = 0.0,
    ) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)

        if not self.minigame:
            _draw_neobrutalist_background(screen, w, h)
            return

        scene = None
        if self.scene_cache_enabled:
            scene, card_rect, prog_rect, skip_rect = self._cached_scene(w, h, scale)
        else:
            card_rect, prog_rect, skip_rect = self._layout(w, h, scale)
        if scene is not None:
            screen.blit(scene, (0, 0))
        else:
            _draw_neobrutalist_background(screen, w, h)
            self._draw_card(screen, w, h, scale, card_rect, prog_rect)
        self._draw_progress_fill(screen, scale, card_rect, prog_rect, elapsed)
        if scene is None:
            self._draw_skip_hint(screen, scale, card_rect, skip_rect)

        # Player avatars at bottom
        if players:
            self._render_players_strip(screen, players, card_rect.bottom, w, h, scale, now)

    def _layout(
        self, w: int, h: int, scale: float
    ) -> tuple[pygame.Rect, pygame.Rect, pygame.Rect]:
        card_w = int(min(860 * scale, w * 0.88))
        card_h = int(min(470 * scale, h * 0.70))
        card_rect = pygame.Rect((w - card_w) // 2, int(35 * scale), card_w, card_h)
        # Las alturas dependen de los textos: se repiten las cuentas de _draw_card.
        sub_font = self._font(int(14 * scale), bold=True)
        sub_h = sub_font.render(self.minigame.subtitle.upper(), True, INK_DARK).get_height()  # type: ignore[union-attr]
        badge_h = sub_h + int(6 * scale) * 2
        banner_bottom = card_rect.y + int(76 * scale)
        badge_bottom = banner_bottom + int(12 * scale) + badge_h
        instr_bottom = badge_bottom + int(12 * scale) + int(130 * scale)
        ctrl_bottom = instr_bottom + int(12 * scale) + int(44 * scale)
        prog_top = ctrl_bottom + int(16 * scale)
        prog_rect = pygame.Rect(
            card_rect.x + int(32 * scale),
            prog_top,
            int(card_w * 0.58),
            int(22 * scale),
        )
        skip_rect = pygame.Rect(
            card_rect.right - int(170 * scale),
            prog_top - int(4 * scale),
            int(145 * scale),
            int(30 * scale),
        )
        return card_rect, prog_rect, skip_rect

    @staticmethod
    def _fill_touches_skip(prog_rect: pygame.Rect, skip_rect: pygame.Rect, scale: float) -> bool:
        shadow = max(2, int(3 * scale))
        covered = skip_rect.union(skip_rect.move(shadow, shadow))
        return prog_rect.colliderect(covered)

    def _cached_scene(
        self, w: int, h: int, scale: float
    ) -> tuple[pygame.Surface | None, pygame.Rect, pygame.Rect, pygame.Rect]:
        """Fondo, tarjeta, pista de la barra y cartel «Saltar»: no cambian entre fotogramas.

        La escena es ``None`` si la barra de progreso toca el cartel «Saltar»: la barra se
        rellena antes que el cartel, así que el orden importa y se dibuja todo cada vez.
        """
        info = self.minigame
        key = (w, h, info.title, info.subtitle, info.instructions, info.controls_hint)  # type: ignore[union-attr]
        entry = self._scene_cache.get(key)
        if entry is None:
            card_rect, prog_rect, skip_rect = self._layout(w, h, scale)
            scene = None
            if not self._fill_touches_skip(prog_rect, skip_rect, scale):
                scene = pygame.Surface((w, h))
                _draw_neobrutalist_background(scene, w, h)
                self._draw_card(scene, w, h, scale, card_rect, prog_rect)
                self._draw_skip_hint(scene, scale, card_rect, skip_rect)
                if pygame.display.get_surface():
                    scene = scene.convert()
            if len(self._scene_cache) >= 2:
                self._scene_cache.clear()
            entry = (scene, card_rect, prog_rect, skip_rect)
            self._scene_cache[key] = entry
        return entry

    def _draw_card(
        self,
        screen: pygame.Surface,
        w: int,
        h: int,
        scale: float,
        card_rect: pygame.Rect,
        prog_rect: pygame.Rect,
    ) -> None:
        card_w = card_rect.width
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

        # Title banner
        banner_h = int(76 * scale)
        banner_rect = pygame.Rect(card_rect.x, card_rect.y, card_rect.width, banner_h)
        pygame.draw.rect(
            screen,
            ACCENT_YELLOW,
            banner_rect,
            border_top_left_radius=radius,
            border_top_right_radius=radius,
        )
        pygame.draw.rect(
            screen,
            INK_DARK,
            banner_rect,
            width=border_w,
            border_top_left_radius=radius,
            border_top_right_radius=radius,
        )

        # Pop stars on the banner
        star_r_out = max(8, int(15 * scale))
        star_r_in = max(4, int(7 * scale))
        for sx in (banner_rect.x + int(36 * scale), banner_rect.right - int(36 * scale)):
            pts = _star_points(sx, banner_rect.centery, star_r_out, star_r_in, 5)
            pygame.draw.polygon(screen, CARD_WHITE, pts)
            pygame.draw.polygon(screen, INK_DARK, pts, width=max(2, int(2 * scale)))

        title_surf = self._font(int(32 * scale), bold=True).render(
            self.minigame.title, True, INK_DARK
        )
        screen.blit(title_surf, title_surf.get_rect(center=banner_rect.center))

        # Subtitle badge (category / mode)
        sub_top = banner_rect.bottom + int(12 * scale)
        sub_font = self._font(int(14 * scale), bold=True)
        sub_text_surf = sub_font.render(self.minigame.subtitle.upper(), True, INK_DARK)
        badge_pad_x = int(18 * scale)
        badge_pad_y = int(6 * scale)
        badge_w = sub_text_surf.get_width() + badge_pad_x * 2
        badge_h = sub_text_surf.get_height() + badge_pad_y * 2
        badge_rect = pygame.Rect(
            card_rect.centerx - badge_w // 2,
            sub_top,
            badge_w,
            badge_h,
        )
        _draw_shadow_card(
            screen,
            badge_rect,
            fill=ACCENT_MINT,
            radius=int(10 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(2 * scale)),
        )
        screen.blit(sub_text_surf, sub_text_surf.get_rect(center=badge_rect.center))

        # Instructions box
        instr_top = badge_rect.bottom + int(12 * scale)
        instr_w = int(card_w - 60 * scale)
        instr_h = int(130 * scale)
        instr_rect = pygame.Rect(
            card_rect.centerx - instr_w // 2,
            instr_top,
            instr_w,
            instr_h,
        )
        _draw_shadow_card(
            screen,
            instr_rect,
            fill=BG_CREAM,
            radius=int(14 * scale),
            shadow_offset=0,
            border_width=max(2, int(2 * scale)),
        )

        header_font = self._font(int(13 * scale), bold=True)
        hdr_surf = header_font.render("¿CÓMO SE JUEGA?", True, ACCENT_CORAL)
        screen.blit(
            hdr_surf,
            hdr_surf.get_rect(
                centerx=instr_rect.centerx,
                top=instr_rect.top + int(8 * scale),
            ),
        )

        instr_text_rect = pygame.Rect(
            instr_rect.x + int(14 * scale),
            instr_rect.top + int(32 * scale),
            instr_rect.width - int(28 * scale),
            instr_rect.height - int(40 * scale),
        )
        body_font = self._font(int(18 * scale), bold=True)
        _render_wrapped_text(
            screen,
            self.minigame.instructions,
            body_font,
            INK_DARK,
            instr_text_rect,
            line_spacing=int(4 * scale),
        )

        # Controls hint box
        ctrl_top = instr_rect.bottom + int(12 * scale)
        ctrl_w = instr_w
        ctrl_h = int(44 * scale)
        ctrl_rect = pygame.Rect(
            card_rect.centerx - ctrl_w // 2,
            ctrl_top,
            ctrl_w,
            ctrl_h,
        )
        _draw_shadow_card(
            screen,
            ctrl_rect,
            fill=CARD_WHITE,
            radius=int(12 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(2 * scale)),
        )
        ctrl_font = self._font(int(15 * scale), bold=True)
        ctrl_surf = ctrl_font.render(
            f"🎮 {self.minigame.controls_hint}", True, INK_DARK
        )
        screen.blit(ctrl_surf, ctrl_surf.get_rect(center=ctrl_rect.center))

        pygame.draw.rect(
            screen,
            BG_CREAM,
            prog_rect,
            border_radius=int(11 * scale),
        )
        pygame.draw.rect(
            screen,
            INK_DARK,
            prog_rect,
            width=max(2, int(2 * scale)),
            border_radius=int(11 * scale),
        )

    def _draw_progress_fill(
        self,
        screen: pygame.Surface,
        scale: float,
        card_rect: pygame.Rect,
        prog_rect: pygame.Rect,
        elapsed: float,
    ) -> None:
        prog_w = prog_rect.width
        prog_h = prog_rect.height
        dur = max(0.1, self.minigame.duration)
        ratio = min(1.0, max(0.0, elapsed / dur))
        if ratio > 0.0:
            fill_w = max(int(prog_h), int(prog_w * ratio))
            fill_rect = pygame.Rect(
                prog_rect.x,
                prog_rect.y,
                min(fill_w, prog_w),
                prog_h,
            )
            pygame.draw.rect(
                screen,
                ACCENT_CORAL,
                fill_rect,
                border_radius=int(11 * scale),
            )
            pygame.draw.rect(
                screen,
                INK_DARK,
                fill_rect,
                width=max(2, int(2 * scale)),
                border_radius=int(11 * scale),
            )

    def _draw_skip_hint(
        self,
        screen: pygame.Surface,
        scale: float,
        card_rect: pygame.Rect,
        skip_rect: pygame.Rect,
    ) -> None:
        # Captain skip hint
        _draw_shadow_card(
            screen,
            skip_rect,
            fill=ACCENT_YELLOW,
            radius=int(10 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(2 * scale)),
        )
        draw_crown_icon(
            screen,
            (skip_rect.x + int(16 * scale), skip_rect.centery),
            size=int(14 * scale),
        )
        skip_font = self._font(int(13 * scale), bold=True)
        skip_surf = skip_font.render("[A] Saltar", True, INK_DARK)
        screen.blit(
            skip_surf,
            skip_surf.get_rect(
                left=skip_rect.x + int(32 * scale),
                centery=skip_rect.centery,
            ),
        )

    def _render_players_strip(
        self,
        screen: pygame.Surface,
        players: list[Player],
        top_y: int,
        w: int,
        h: int,
        scale: float,
        now: float,
    ) -> None:
        avail_h = h - top_y
        if avail_h < 40:
            return

        cy = top_y + avail_h // 2
        avatar_r = max(12, int(24 * scale))
        spacing = min(int(100 * scale), (w - int(80 * scale)) // max(1, len(players)))
        start_x = (w - spacing * (len(players) - 1)) // 2

        for i, p in enumerate(players):
            cx = start_x + i * spacing
            bounce = int(math.sin(now * 4.0 + i * 0.8) * (4 * scale))
            draw_cute_avatar(
                screen,
                (cx, cy + bounce),
                avatar_r,
                p.color,
                p.shape,
                is_pinging=False,
                t=now,
            )
            if p.is_capitan:
                draw_crown_icon(
                    screen,
                    (cx, cy + bounce - avatar_r - int(8 * scale)),
                    size=int(14 * scale),
                )


class CountdownRenderer:
    def __init__(self, duration: float = 3.0) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.duration = duration
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self.scene_cache_enabled: bool = True
        self._scene_cache: dict[tuple[int, int], pygame.Surface] = {}

    def _font(self, size: int, bold: bool = True) -> pygame.font.Font:
        sz = max(10, size)
        key = (sz, bold)
        if key not in self._fonts:
            font = pygame.font.Font(None, int(sz * 1.35))
            font.set_bold(bold)
            self._fonts[key] = font
        return self._fonts[key]

    def _draw_backdrop(self, screen: pygame.Surface, w: int, h: int, scale: float) -> None:
        _draw_neobrutalist_background(screen, w, h)
        # Subtitle / banner above countdown
        sub_font = self._font(int(26 * scale), bold=True)
        sub_surf = sub_font.render("¡PREPÁRATE!", True, INK_DARK)
        screen.blit(
            sub_surf,
            sub_surf.get_rect(centerx=w // 2, centery=int(h // 2 - 180 * scale)),
        )

    def get_countdown_display(
        self, remaining: float
    ) -> tuple[str, tuple[int, int, int], float]:
        if remaining > 2.0:
            label = "3"
            color = ACCENT_CORAL
            progress = 3.0 - remaining
        elif remaining > 1.0:
            label = "2"
            color = ACCENT_YELLOW
            progress = 2.0 - remaining
        elif remaining > 0.0:
            label = "1"
            color = ACCENT_MINT
            progress = 1.0 - remaining
        else:
            label = "¡YA!"
            color = ACCENT_YELLOW
            progress = min(1.0, max(0.0, abs(remaining) / 0.5))

        # Scale pulse: pop big on arrival and settle smoothly
        t = max(0.0, min(1.0, progress))
        if t < 0.4:
            pulse = 1.0 + 0.35 * math.cos(t * (math.pi / 0.4) * 0.5)
        else:
            pulse = 1.0
        return label, color, float(pulse)

    def render(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
        remaining: float,
    ) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)

        label, color, pulse = self.get_countdown_display(remaining)

        cx = w // 2
        cy = h // 2

        if self.scene_cache_enabled:
            # Fondo y «¡PREPÁRATE!» no cambian: una sola copia ya dibujada.
            scene = self._scene_cache.get((w, h))
            if scene is None:
                scene = pygame.Surface((w, h))
                self._draw_backdrop(scene, w, h, scale)
                if pygame.display.get_surface():
                    scene = scene.convert()
                self._scene_cache.clear()
                self._scene_cache[(w, h)] = scene
            screen.blit(scene, (0, 0))
        else:
            self._draw_backdrop(screen, w, h, scale)

        # Rotating pop stars around center
        num_stars = 8
        orbit_r = int(190 * scale * min(1.2, pulse))
        star_r_out = max(8, int(18 * scale * pulse))
        star_r_in = max(4, int(8 * scale * pulse))
        star_colors = [ACCENT_YELLOW, ACCENT_CORAL, ACCENT_MINT]

        for i in range(num_stars):
            angle = now * 1.8 + i * (2.0 * math.pi / num_stars)
            sx = cx + math.cos(angle) * orbit_r
            sy = cy + math.sin(angle) * orbit_r
            star_col = star_colors[i % len(star_colors)]
            pts = _star_points(sx, sy, star_r_out, star_r_in, 5)
            pygame.draw.polygon(screen, star_col, pts)
            pygame.draw.polygon(screen, INK_DARK, pts, width=max(2, int(3 * scale)))

        # Giant countdown circle card
        badge_r = int(120 * scale * pulse)
        shadow_off = max(4, int(10 * scale))
        border_w = max(4, int(6 * scale))

        # Shadow circle
        pygame.draw.circle(
            screen,
            INK_DARK,
            (cx + shadow_off, cy + shadow_off),
            badge_r,
        )
        # Main circle
        pygame.draw.circle(screen, color, (cx, cy), badge_r)
        pygame.draw.circle(screen, INK_DARK, (cx, cy), badge_r, width=border_w)

        # Inner ring accent
        inner_r = max(6, int(badge_r - 12 * scale))
        pygame.draw.circle(
            screen,
            CARD_WHITE,
            (cx, cy),
            inner_r,
            width=max(2, int(2 * scale)),
        )

        # Giant countdown number / text
        font_sz = int((110 if len(label) <= 2 else 72) * scale * pulse)
        count_font = self._font(font_sz, bold=True)
        text_surf = count_font.render(label, True, INK_DARK)
        screen.blit(text_surf, text_surf.get_rect(center=(cx, cy)))

        # Connected players waiting at bottom
        if players:
            avail_h = h - (cy + badge_r + shadow_off)
            if avail_h > 40:
                play_y = cy + badge_r + avail_h // 2
                avatar_r = max(12, int(24 * scale))
                spacing = min(int(90 * scale), (w - int(80 * scale)) // max(1, len(players)))
                start_x = (w - spacing * (len(players) - 1)) // 2
                for i, p in enumerate(players):
                    px = start_x + i * spacing
                    bounce = int(math.sin(now * 5.0 + i * 1.0) * (5 * scale))
                    draw_cute_avatar(
                        screen,
                        (px, play_y + bounce),
                        avatar_r,
                        p.color,
                        p.shape,
                        is_pinging=False,
                        t=now,
                    )
                    if p.is_capitan:
                        draw_crown_icon(
                            screen,
                            (px, play_y + bounce - avatar_r - int(8 * scale)),
                            size=int(14 * scale),
                        )


@dataclass
class _RowGeometry:
    """Dónde va el avatar de una fila de resultados y qué se pinta después que él."""

    row_rect: pygame.Rect
    shadow: int
    avatar_cx: int
    avatar_cy: int
    avatar_r: int
    after_avatar: list[pygame.Rect] = field(default_factory=list)
    footer: pygame.Rect = field(default_factory=lambda: pygame.Rect(0, 0, 0, 0))


@dataclass
class PlayerScore:
    player: Player
    round_score: int
    total_score: int
    rank: int = 1


def _greeting(player: Player | None, now: float, scale: float) -> tuple[bool, int]:
    """Indica si el jugador está saludando y cuánto salta en este fotograma."""
    if player is None or not 0.0 <= now - player.last_ping_at < 1.2:
        return False, 0
    jump = abs(math.sin((now - player.last_ping_at) * math.pi * 3.5)) * 14 * scale
    return True, int(jump)


def _draw_hello_bubble(
    screen: pygame.Surface, font: pygame.font.Font, center: tuple[int, int], scale: float
) -> None:
    text = font.render("¡HOLA!", True, INK_DARK)
    bubble = text.get_rect(center=center).inflate(int(18 * scale), int(10 * scale))
    _draw_shadow_card(screen, bubble, fill=ACCENT_YELLOW, radius=int(10 * scale),
                      shadow_offset=max(1, int(3 * scale)),
                      border_width=max(1, int(2 * scale)))
    screen.blit(text, text.get_rect(center=bubble.center))


class LeaderboardRenderer:
    def __init__(self) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.scores: list[PlayerScore] = []
        self.is_final: bool = False
        self.team_result: TeamResult | None = None
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self.scene_cache_enabled: bool = True
        self._scene_cache: dict[tuple, tuple | None] = {}

    def _font(self, size: int, bold: bool = True) -> pygame.font.Font:
        sz = max(10, size)
        key = (sz, bold)
        if key not in self._fonts:
            font = pygame.font.Font(None, int(sz * 1.35))
            font.set_bold(bold)
            self._fonts[key] = font
        return self._fonts[key]

    def set_scores(
        self,
        scores: list[PlayerScore],
        is_final: bool = False,
        team_result: TeamResult | None = None,
    ) -> None:
        self.is_final = is_final
        self.team_result = team_result
        sorted_scores = sorted(scores, key=lambda s: s.total_score, reverse=True)
        for i, s in enumerate(sorted_scores):
            s.rank = i + 1
        self.scores = sorted_scores

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if player.is_capitan and action == "press" and button == "a":
            return True
        return False

    def render(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
    ) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)
        live = {p.id: p for p in players}

        scene = None
        if self.scene_cache_enabled and not any(
            _greeting(live.get(s.player.id), now, scale)[0] for s in self.scores[:8]
        ):
            scene = self._cached_scene(w, h, scale)
        if scene is not None:
            # Todo lo estático ya está dibujado: solo falta lo que se mueve.
            screen.blit(scene[0], (0, 0))
            self._draw_rows_dynamic(screen, scene[1], live, now, scale)
        else:
            _draw_neobrutalist_background(screen, w, h)
            self._draw_static(screen, w, h, scale, live, now)

    def _scene_key(self, w: int, h: int) -> tuple:
        team = self.team_result
        team_key = (
            None
            if team is None
            else (team.success, team.stars, team.headline, tuple(team.details))
        )
        rows = tuple(
            (s.player.id, s.player.name, s.rank, s.round_score, s.total_score)
            for s in self.scores
        )
        return (w, h, self.is_final, team_key, rows)

    def _cached_scene(
        self, w: int, h: int, scale: float
    ) -> tuple[pygame.Surface, list[_RowGeometry]] | None:
        """Escena sin avatares ni coronas, con la lista de dónde van.

        Es ``None`` (se dibuja todo cada vez) si un avatar tocase algo que el original
        dibuja después que él: el orden dejaría de importar solo si no se solapan.
        """
        key = self._scene_key(w, h)
        if key in self._scene_cache:
            return self._scene_cache[key]
        scene = pygame.Surface((w, h))
        _draw_neobrutalist_background(scene, w, h)
        rows = self._draw_static(scene, w, h, scale, None, 0.0)
        entry = None
        if self._avatars_clear(rows, scale):
            if pygame.display.get_surface():
                scene = scene.convert()
            entry = (scene, rows)
        if len(self._scene_cache) >= 2:
            self._scene_cache.clear()
        self._scene_cache[key] = entry
        return entry

    @staticmethod
    def _avatars_clear(rows: list[_RowGeometry], scale: float) -> bool:
        """Comprueba que el avatar (y su corona) no se solapan con lo que se pinta después."""
        for i, g in enumerate(rows):
            reach = int(g.avatar_r * 1.15) + 3
            crown = int(g.avatar_r + 12 * scale) + 4
            sway = int(2 * scale) + 2
            box = pygame.Rect(
                g.avatar_cx - max(reach, int(7 * scale) + 6),
                g.avatar_cy - max(reach, crown) - sway,
                2 * max(reach, int(7 * scale) + 6),
                max(reach, crown) + reach + 2 * sway,
            )
            for later in g.after_avatar:
                if box.colliderect(later):
                    return False
            for other in rows[i + 1:]:
                if box.colliderect(other.row_rect.inflate(2 * other.shadow, 2 * other.shadow)):
                    return False
            if box.colliderect(g.footer):
                return False
        return True

    def _draw_rows_dynamic(
        self,
        screen: pygame.Surface,
        rows: list[_RowGeometry],
        live: dict[str, Player],
        now: float,
        scale: float,
    ) -> None:
        for i, (s, g) in enumerate(zip(self.scores[:8], rows)):
            bounce = int(math.sin(now * 3.5 + i * 0.7) * (2 * scale))
            self._draw_row_avatar(screen, s, g, bounce, False, now, scale)

    @staticmethod
    def _draw_row_avatar(
        screen: pygame.Surface,
        s: PlayerScore,
        g: _RowGeometry,
        bounce: int,
        is_pinging: bool,
        now: float,
        scale: float,
    ) -> None:
        draw_cute_avatar(
            screen,
            (g.avatar_cx, g.avatar_cy + bounce),
            g.avatar_r,
            s.player.color,
            s.player.shape,
            is_pinging=is_pinging,
            t=now,
        )
        if s.player.is_capitan:
            draw_crown_icon(
                screen,
                (g.avatar_cx, g.avatar_cy + bounce - g.avatar_r - int(5 * scale)),
                size=int(11 * scale),
            )

    def _draw_static(
        self,
        screen: pygame.Surface,
        w: int,
        h: int,
        scale: float,
        live: dict[str, Player] | None,
        now: float,
    ) -> list[_RowGeometry]:
        """Dibuja la pantalla (sin fondo). Con ``live`` también pinta avatares y saludos
        en su sitio original; con ``None`` los omite y solo devuelve dónde van."""
        card_w = int(min(920 * scale, w * 0.92))
        # Con cartel de equipo hace falta más alto para que quepan las filas.
        team = self.team_result
        card_h = int(min(660 * scale, h * 0.93) if team else min(580 * scale, h * 0.88))
        card_x = (w - card_w) // 2
        card_y = int(24 * scale)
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

        banner_h = int(68 * scale)
        banner_rect = pygame.Rect(card_rect.x, card_rect.y, card_rect.width, banner_h)
        banner_color = ACCENT_CORAL if self.is_final else ACCENT_YELLOW
        pygame.draw.rect(
            screen,
            banner_color,
            banner_rect,
            border_top_left_radius=radius,
            border_top_right_radius=radius,
        )
        pygame.draw.rect(
            screen,
            INK_DARK,
            banner_rect,
            width=border_w,
            border_top_left_radius=radius,
            border_top_right_radius=radius,
        )

        star_r_out = max(8, int(15 * scale))
        star_r_in = max(4, int(7 * scale))
        for sx in (banner_rect.x + int(36 * scale), banner_rect.right - int(36 * scale)):
            pts = _star_points(sx, banner_rect.centery, star_r_out, star_r_in, 5)
            pygame.draw.polygon(screen, CARD_WHITE, pts)
            pygame.draw.polygon(screen, INK_DARK, pts, width=max(2, int(2 * scale)))

        title_text = "CLASIFICACIÓN GENERAL" if self.is_final else "RESULTADOS DE RONDA"
        title_surf = self._font(int(26 * scale), bold=True).render(
            title_text, True, INK_DARK
        )
        screen.blit(title_surf, title_surf.get_rect(center=banner_rect.center))

        team_h = 0
        if team is not None:
            team_rect = pygame.Rect(
                card_x + int(16 * scale), banner_rect.bottom + int(10 * scale),
                card_w - int(32 * scale), int(92 * scale),
            )
            self._render_team_banner(screen, team, team_rect, scale)
            team_h = team_rect.height + int(10 * scale)

        geometry: list[_RowGeometry] = []
        visible_scores = self.scores[:8]
        if visible_scores:
            max_score = max([s.total_score for s in self.scores] + [1])
            if max_score <= 0:
                max_score = 1

            content_top = banner_rect.bottom + team_h + int(12 * scale)
            footer_h = int(50 * scale)
            avail_h = card_rect.bottom - footer_h - content_top
            n = len(visible_scores)
            row_gap = max(4, int(8 * scale))
            row_h = min(int(50 * scale), (avail_h - (n - 1) * row_gap) // n)
            row_h = max(int(36 * scale), row_h)
            row_w = card_w - int(32 * scale)
            row_x = card_x + int(16 * scale)

            for i, s in enumerate(visible_scores):
                row_y = content_top + i * (row_h + row_gap)
                row_rect = pygame.Rect(row_x, row_y, row_w, row_h)

                _draw_shadow_card(
                    screen,
                    row_rect,
                    fill=CARD_WHITE,
                    radius=int(10 * scale),
                    shadow_offset=max(2, int(3 * scale)),
                    border_width=max(2, int(2 * scale)),
                )

                # Rank badge
                badge_w = int(48 * scale)
                badge_h = int(row_h - 10 * scale)
                badge_rect = pygame.Rect(
                    row_x + int(8 * scale),
                    row_y + int(5 * scale),
                    badge_w,
                    badge_h,
                )
                if s.rank == 1:
                    badge_fill = ACCENT_YELLOW
                elif s.rank == 2:
                    badge_fill = (56, 189, 248)  # #38BDF8 Silver/Cyan
                elif s.rank == 3:
                    badge_fill = ACCENT_CORAL
                else:
                    badge_fill = BG_CREAM

                _draw_shadow_card(
                    screen,
                    badge_rect,
                    fill=badge_fill,
                    radius=int(8 * scale),
                    shadow_offset=max(1, int(2 * scale)),
                    border_width=max(1, int(2 * scale)),
                )
                rank_surf = self._font(int(14 * scale), bold=True).render(
                    f"#{s.rank}", True, INK_DARK
                )
                screen.blit(rank_surf, rank_surf.get_rect(center=badge_rect.center))

                # Avatar
                avatar_r = max(10, int(row_h * 0.34))
                avatar_cx = badge_rect.right + int(10 * scale) + avatar_r
                avatar_cy = row_rect.centery
                geo = _RowGeometry(
                    row_rect=row_rect,
                    shadow=max(2, int(3 * scale)),
                    avatar_cx=avatar_cx,
                    avatar_cy=avatar_cy,
                    avatar_r=avatar_r,
                )
                geometry.append(geo)
                is_pinging = False
                if live is not None:
                    bounce = int(math.sin(now * 3.5 + i * 0.7) * (2 * scale))
                    is_pinging, jump = _greeting(live.get(s.player.id), now, scale)
                    bounce -= jump // 2  # las filas son bajas: salto más corto que en el podio
                    self._draw_row_avatar(screen, s, geo, bounce, is_pinging, now, scale)

                # Name
                name_x = avatar_cx + avatar_r + int(10 * scale)
                name_surf = self._font(int(16 * scale), bold=True).render(
                    s.player.name, True, INK_DARK
                )
                name_rect = name_surf.get_rect(left=name_x, centery=row_rect.centery)
                screen.blit(name_surf, name_rect)
                geo.after_avatar.append(name_rect)

                # Total score (right side)
                total_surf = self._font(int(16 * scale), bold=True).render(
                    f"{s.total_score} pts", True, INK_DARK
                )
                total_x = row_rect.right - int(14 * scale) - total_surf.get_width()
                total_rect = total_surf.get_rect(left=total_x, centery=row_rect.centery)
                screen.blit(total_surf, total_rect)
                geo.after_avatar.append(total_rect)

                # Round score badge (+X pts)
                rnd_str = f"+{s.round_score} pts" if s.round_score >= 0 else f"{s.round_score} pts"
                rnd_surf = self._font(int(13 * scale), bold=True).render(
                    rnd_str, True, INK_DARK
                )
                rnd_pad_x = int(12 * scale)
                rnd_w = rnd_surf.get_width() + rnd_pad_x * 2
                rnd_h = int(24 * scale)
                rnd_x = total_x - int(10 * scale) - rnd_w
                rnd_y = row_rect.centery - rnd_h // 2
                rnd_rect = pygame.Rect(rnd_x, rnd_y, rnd_w, rnd_h)
                sh = max(1, int(2 * scale))
                geo.after_avatar.append(rnd_rect.inflate(2 * sh, 2 * sh))
                rnd_fill = ACCENT_MINT if s.round_score > 0 else BG_CREAM
                _draw_shadow_card(
                    screen,
                    rnd_rect,
                    fill=rnd_fill,
                    radius=int(6 * scale),
                    shadow_offset=max(1, int(2 * scale)),
                    border_width=max(1, int(2 * scale)),
                )
                screen.blit(rnd_surf, rnd_surf.get_rect(center=rnd_rect.center))

                # Progress bar
                bar_left = max(name_rect.right + int(14 * scale), row_x + int(row_w * 0.42))
                bar_right = rnd_x - int(14 * scale)
                bar_w = bar_right - bar_left
                if bar_w > int(30 * scale):
                    bar_h = max(8, int(14 * scale))
                    bar_y = row_rect.centery - bar_h // 2
                    bar_bg_rect = pygame.Rect(bar_left, bar_y, bar_w, bar_h)
                    geo.after_avatar.append(bar_bg_rect)
                    pygame.draw.rect(screen, BG_CREAM, bar_bg_rect, border_radius=int(bar_h // 2))
                    pygame.draw.rect(
                        screen,
                        INK_DARK,
                        bar_bg_rect,
                        width=max(1, int(2 * scale)),
                        border_radius=int(bar_h // 2),
                    )
                    ratio = max(0.0, min(1.0, s.total_score / max_score))
                    fill_w = int(bar_w * ratio)
                    if fill_w > 0:
                        fill_rect = pygame.Rect(
                            bar_left,
                            bar_y,
                            max(int(bar_h), min(fill_w, bar_w)),
                            bar_h,
                        )
                        fill_col = (
                            ACCENT_YELLOW
                            if s.rank == 1
                            else (ACCENT_CORAL if s.rank == 2 else ACCENT_MINT)
                        )
                        pygame.draw.rect(
                            screen,
                            fill_col,
                            fill_rect,
                            border_radius=int(bar_h // 2),
                        )
                        pygame.draw.rect(
                            screen,
                            INK_DARK,
                            fill_rect,
                            width=max(1, int(2 * scale)),
                            border_radius=int(bar_h // 2),
                        )

                # Al final de la fila para que la barra de progreso no lo tape.
                if is_pinging:
                    _draw_hello_bubble(
                        screen,
                        self._font(int(14 * scale)),
                        (name_rect.right + int(42 * scale), row_rect.centery),
                        scale,
                    )


        # Footer with Captain prompt ("[A] Continuar")
        foot_w = int(180 * scale)
        foot_h = int(34 * scale)
        foot_rect = pygame.Rect(
            card_rect.centerx - foot_w // 2,
            card_rect.bottom - int(44 * scale),
            foot_w,
            foot_h,
        )
        _draw_shadow_card(
            screen,
            foot_rect,
            fill=ACCENT_YELLOW,
            radius=int(10 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(2 * scale)),
        )
        foot_box = foot_rect.inflate(2 * max(2, int(3 * scale)), 2 * max(2, int(3 * scale)))
        for geo in geometry:
            geo.footer = foot_box
        draw_crown_icon(
            screen,
            (foot_rect.x + int(18 * scale), foot_rect.centery),
            size=int(14 * scale),
        )
        foot_surf = self._font(int(13 * scale), bold=True).render(
            "[A] Continuar", True, INK_DARK
        )
        screen.blit(
            foot_surf,
            foot_surf.get_rect(
                left=foot_rect.x + int(36 * scale),
                centery=foot_rect.centery,
            ),
        )
        return geometry


    def _render_team_banner(
        self, screen: pygame.Surface, team: TeamResult, rect: pygame.Rect, scale: float
    ) -> None:
        """Cartel de los juegos cooperativos: titular, estrellas y detalles."""
        _draw_shadow_card(
            screen, rect,
            fill=ACCENT_MINT if team.success else ACCENT_CORAL,
            radius=int(14 * scale), shadow_offset=max(2, int(4 * scale)),
            border_width=max(2, int(3 * scale)),
        )
        stars_w = int(190 * scale)
        text_w = rect.width - stars_w - int(32 * scale)
        size = int(30 * scale)
        font = self._font(size)
        while font.size(team.headline)[0] > text_w and size > 12:
            size -= 2
            font = self._font(size)
        left = rect.x + int(20 * scale)
        headline = font.render(team.headline, True, INK_DARK)
        screen.blit(headline, headline.get_rect(midleft=(left, rect.y + int(32 * scale))))
        details = self._font(int(17 * scale)).render("   ·   ".join(team.details), True, INK_DARK)
        screen.blit(details, details.get_rect(midleft=(left, rect.y + int(68 * scale))))

        outer = 25 * scale
        for i in range(3):
            cx = rect.right - stars_w + int((36 + i * 58) * scale)
            points = _star_points(cx, rect.centery, outer, outer * 0.48, 5)
            pygame.draw.polygon(screen, ACCENT_YELLOW if i < team.stars else CARD_WHITE, points)
            pygame.draw.polygon(screen, INK_DARK, points, width=max(2, int(3 * scale)))


class PodiumRenderer:
    def __init__(self) -> None:
        if not pygame.font.get_init():
            pygame.font.init()
        self.standings: list[PlayerScore] = []
        self._fonts: dict[tuple[int, bool], pygame.font.Font] = {}
        self.scene_cache_enabled: bool = True
        self._scene_cache: dict[tuple, tuple | None] = {}

    def _font(self, size: int, bold: bool = True) -> pygame.font.Font:
        sz = max(10, size)
        key = (sz, bold)
        if key not in self._fonts:
            font = pygame.font.Font(None, int(sz * 1.35))
            font.set_bold(bold)
            self._fonts[key] = font
        return self._fonts[key]

    def set_standings(self, standings: list[PlayerScore]) -> None:
        sorted_scores = sorted(standings, key=lambda s: s.total_score, reverse=True)
        for i, s in enumerate(sorted_scores):
            s.rank = i + 1
        self.standings = sorted_scores[:3]

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        if player.is_capitan and action == "press" and button == "a":
            return True
        return False

    def render(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
    ) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)
        live = {p.id: p for p in players}

        scene = None
        if self.scene_cache_enabled and self._calm(live, players, now, scale):
            scene = self._cached_scene(w, h, scale)
        if scene is not None and not self._others_clear(scene, players, w, h, scale):
            scene = None
        if scene is not None:
            self._render_cached(screen, players, now, scale, scene)
            return

        _draw_neobrutalist_background(screen, w, h)
        self._draw_confetti(screen, w, h, scale, now)
        self._draw_banner(screen, w, scale, now, self._banner_text())

        slots, ground_y, ped_w = self._layout(w, h, scale)
        greetings: list[tuple[int, int]] = []
        for score, ped_cx, ped_h, ped_col, rank_badge in slots:
            ped_top = ground_y - ped_h
            self._draw_pedestal(screen, score, ped_cx, ped_top, ped_w, ped_h, ped_col,
                                rank_badge, scale)
            self._draw_slot_avatar(screen, score, ped_cx, ped_top, now, live, scale, greetings)
            self._draw_name_badge(screen, score, ped_cx, ped_top, scale)
        self._draw_others(screen, slots, players, w, ground_y, now, scale, greetings)

        # Los bocadillos van al final para que nada los tape.
        for center in greetings:
            _draw_hello_bubble(screen, self._font(int(16 * scale)), center, scale)

        self._draw_footer(screen, w, h, scale)

    # --- partes que se repiten en el camino con y sin caché ---

    def _banner_text(self) -> str:
        if self.standings:
            winner_name = self.standings[0].player.name.upper()
            return f"¡{winner_name} ES EL CAMPEÓN!"
        return "¡PODIO DE CAMPEONES!"

    def _layout(
        self, w: int, h: int, scale: float
    ) -> tuple[list[tuple[PlayerScore, int, int, tuple[int, int, int], str]], int, int]:
        ground_y = h - int(88 * scale)
        cx = w // 2
        ped_w = int(min(220 * scale, w * 0.26))
        ped_gap = int(24 * scale)

        h_1 = int(230 * scale)  # 1st: Gold
        h_2 = int(165 * scale)  # 2nd: Silver/Cyan
        h_3 = int(115 * scale)  # 3rd: Coral/Bronze

        # Build active pedestal slots
        # Order: 2nd, 3rd (if present), then 1st on top
        slots = []
        if len(self.standings) >= 2:
            slots.append(
                (self.standings[1], cx - ped_w - ped_gap, h_2, (56, 189, 248), "#2")
            )
        if len(self.standings) >= 3:
            slots.append(
                (self.standings[2], cx + ped_w + ped_gap, h_3, ACCENT_CORAL, "#3")
            )
        if len(self.standings) >= 1:
            slots.append(
                (self.standings[0], cx, h_1, ACCENT_YELLOW, "#1")
            )
        return slots, ground_y, ped_w

    def _draw_confetti(
        self,
        screen: pygame.Surface,
        w: int,
        h: int,
        scale: float,
        now: float,
        boxes: list[pygame.Rect] | None = None,
    ) -> None:
        # Celebratory floating stars & confetti
        particle_colors = [
            ACCENT_YELLOW,
            ACCENT_CORAL,
            ACCENT_MINT,
            (56, 189, 248),
            CARD_WHITE,
        ]
        for i in range(20):
            seed_x = ((i * 47) % 94 + 3) / 100.0
            drift = math.sin(now * 2.2 + i * 1.1) * (18 * scale)
            px = int(w * seed_x + drift)
            speed = 40 + (i % 5) * 14
            py = int(((now * speed + i * 48) % (h + 60)) - 30)
            col = particle_colors[i % len(particle_colors)]
            if i % 2 == 0:
                s_out = max(6, int((10 + (i % 4) * 3) * scale))
                s_in = max(3, s_out // 2)
                pts = _star_points(px, py, s_out, s_in, 5)
                pygame.draw.polygon(screen, col, pts)
                pygame.draw.polygon(screen, INK_DARK, pts, width=max(1, int(2 * scale)))
                if boxes is not None:
                    boxes.append(pygame.Rect(px - s_out - 3, py - s_out - 3,
                                             2 * s_out + 6, 2 * s_out + 6))
            else:
                sz = max(6, int((8 + (i % 3) * 3) * scale))
                c_rect = pygame.Rect(px - sz // 2, py - sz // 2, sz, sz)
                pygame.draw.rect(screen, col, c_rect, border_radius=max(1, int(2 * scale)))
                pygame.draw.rect(
                    screen,
                    INK_DARK,
                    c_rect,
                    width=max(1, int(1.5 * scale)),
                    border_radius=max(1, int(2 * scale)),
                )
                if boxes is not None:
                    boxes.append(c_rect.inflate(6, 6))

    def _banner_rect(self, w: int, scale: float, now: float) -> pygame.Rect:
        banner_w = int(min(780 * scale, w * 0.90))
        banner_h = int(74 * scale)
        bounce = int(math.sin(now * 3.5) * (6 * scale))
        return pygame.Rect(
            (w - banner_w) // 2,
            int(28 * scale) + bounce,
            banner_w,
            banner_h,
        )

    def _draw_banner(
        self,
        screen: pygame.Surface,
        w: int,
        scale: float,
        now: float,
        title_text: str,
        title_surf: pygame.Surface | None = None,
    ) -> None:
        # Winner banner at top
        banner_rect = self._banner_rect(w, scale, now)
        _draw_shadow_card(
            screen,
            banner_rect,
            fill=ACCENT_YELLOW,
            radius=int(18 * scale),
            shadow_offset=max(3, int(6 * scale)),
            border_width=max(3, int(4 * scale)),
        )

        for bx in (banner_rect.x + int(32 * scale), banner_rect.right - int(32 * scale)):
            pts = _star_points(
                bx,
                banner_rect.centery,
                max(8, int(16 * scale)),
                max(4, int(8 * scale)),
                5,
            )
            pygame.draw.polygon(screen, CARD_WHITE, pts)
            pygame.draw.polygon(screen, INK_DARK, pts, width=max(2, int(2 * scale)))

        if title_surf is None:
            title_surf = self._font(int(24 * scale), bold=True).render(
                title_text, True, INK_DARK
            )
        screen.blit(title_surf, title_surf.get_rect(center=banner_rect.center))

    def _draw_pedestal(
        self,
        screen: pygame.Surface,
        score: PlayerScore,
        ped_cx: int,
        ped_top: int,
        ped_w: int,
        ped_h: int,
        ped_col: tuple[int, int, int],
        rank_badge: str,
        scale: float,
        bounds: _Bounds | None = None,
    ) -> None:
        ped_rect = pygame.Rect(ped_cx - ped_w // 2, ped_top, ped_w, ped_h)

        ped_shadow = max(3, int(6 * scale))
        _draw_shadow_card(
            screen,
            ped_rect,
            fill=ped_col,
            radius=int(14 * scale),
            shadow_offset=ped_shadow,
            border_width=max(3, int(4 * scale)),
        )
        if bounds is not None:
            bounds.append(ped_rect.inflate(ped_shadow, ped_shadow).move(ped_shadow // 2, ped_shadow // 2))

        # Rank badge on pedestal face
        badge_sz = int(48 * scale)
        badge_rect = pygame.Rect(
            ped_cx - badge_sz // 2,
            ped_top + int(14 * scale),
            badge_sz,
            badge_sz,
        )
        _draw_shadow_card(
            screen,
            badge_rect,
            fill=CARD_WHITE,
            radius=int(10 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(2 * scale)),
        )
        r_surf = self._font(int(22 * scale), bold=True).render(
            rank_badge, True, INK_DARK
        )
        r_rect = r_surf.get_rect(center=badge_rect.center)
        screen.blit(r_surf, r_rect)

        # Score on pedestal face
        pts_surf = self._font(int(17 * scale), bold=True).render(
            f"{score.total_score} pts", True, INK_DARK
        )
        pts_rect = pts_surf.get_rect(
            centerx=ped_cx,
            top=badge_rect.bottom + int(10 * scale),
        )
        screen.blit(pts_surf, pts_rect)
        if bounds is not None:
            sh = max(2, int(3 * scale))
            bounds.append(badge_rect.inflate(sh, sh).move(sh // 2, sh // 2))
            bounds.append(r_rect)
            bounds.append(pts_rect)
            bounds.texts += [r_rect, pts_rect]

    def _draw_slot_avatar(
        self,
        screen: pygame.Surface,
        score: PlayerScore,
        ped_cx: int,
        ped_top: int,
        now: float,
        live: dict[str, Player],
        scale: float,
        greetings: list[tuple[int, int]],
    ) -> None:
        # Avatar above pedestal
        avatar_r = max(14, int((40 if score.rank == 1 else 34) * scale))
        bounce_amt = int(math.sin(now * 4.0 + score.rank * 1.5) * (4 * scale))
        avatar_cx = ped_cx
        avatar_cy = ped_top - avatar_r - int(38 * scale) + bounce_amt
        is_pinging, jump = _greeting(live.get(score.player.id), now, scale)
        avatar_cy -= jump
        if is_pinging:
            greetings.append((avatar_cx + avatar_r + int(34 * scale), avatar_cy - avatar_r // 2))
        draw_cute_avatar(
            screen,
            (avatar_cx, avatar_cy),
            avatar_r,
            score.player.color,
            score.player.shape,
            is_pinging=is_pinging,
            t=now,
        )

        # Winner crown for 1st place
        if score.rank == 1:
            draw_crown_icon(
                screen,
                (avatar_cx, avatar_cy - avatar_r - int(14 * scale)),
                size=int(26 * scale),
            )
        elif score.player.is_capitan:
            draw_crown_icon(
                screen,
                (avatar_cx, avatar_cy - avatar_r - int(8 * scale)),
                size=int(12 * scale),
            )

    def _draw_name_badge(
        self,
        screen: pygame.Surface,
        score: PlayerScore,
        ped_cx: int,
        ped_top: int,
        scale: float,
        bounds: _Bounds | None = None,
    ) -> None:
        name_font = self._font(int(15 * scale), bold=True)
        name_surf = name_font.render(score.player.name, True, INK_DARK)
        name_pad_x = int(12 * scale)
        name_pad_y = int(4 * scale)
        name_w = name_surf.get_width() + name_pad_x * 2
        name_h = name_surf.get_height() + name_pad_y * 2
        name_rect = pygame.Rect(
            ped_cx - name_w // 2,
            ped_top - int(28 * scale),
            name_w,
            name_h,
        )
        _draw_shadow_card(
            screen,
            name_rect,
            fill=CARD_WHITE,
            radius=int(8 * scale),
            shadow_offset=max(1, int(2 * scale)),
            border_width=max(1, int(2 * scale)),
        )
        screen.blit(name_surf, name_surf.get_rect(center=name_rect.center))
        if bounds is not None:
            sh = max(1, int(2 * scale))
            bounds.append(name_rect.inflate(sh, sh).move(sh // 2, sh // 2))
            bounds.append(name_surf.get_rect(center=name_rect.center))
            bounds.texts.append(name_surf.get_rect(center=name_rect.center))

    @staticmethod
    def _others_of(
        slots: list, players: list[Player]
    ) -> list[Player]:
        on_podium = {score.player.id for score, *_ in slots}
        return [p for p in players if p.id not in on_podium]

    def _others_positions(
        self, slots: list, players: list[Player], w: int, ground_y: int, scale: float
    ) -> list[tuple[Player, int, int]]:
        positions = []
        for i, player in enumerate(self._others_of(slots, players)):
            column = int((90 + (i // 2 % 2) * 110) * scale)
            x = column if i % 2 == 0 else w - column
            y = ground_y - int((30 + (i // 4) * 120) * scale)
            positions.append((player, x, y))
        return positions

    def _draw_others(
        self,
        screen: pygame.Surface,
        slots: list,
        players: list[Player],
        w: int,
        ground_y: int,
        now: float,
        scale: float,
        greetings: list[tuple[int, int]],
    ) -> None:
        # El resto de jugadores, repartidos a los lados, también pueden saludar.
        for player, x, y in self._others_positions(slots, players, w, ground_y, scale):
            is_pinging, jump = _greeting(player, now, scale)
            y -= jump
            radius = int(28 * scale)
            draw_cute_avatar(screen, (x, y), radius, player.color, player.shape,
                             is_pinging=is_pinging, t=now)
            name = self._font(int(14 * scale)).render(player.name[:10], True, INK_DARK)
            screen.blit(name, name.get_rect(centerx=x, centery=y + jump + int(44 * scale)))
            if is_pinging:
                greetings.append((x, y - radius - int(22 * scale)))

    def _footer_rect(self, w: int, h: int, scale: float) -> pygame.Rect:
        foot_w = int(220 * scale)
        foot_h = int(36 * scale)
        return pygame.Rect((w - foot_w) // 2, h - int(48 * scale), foot_w, foot_h)

    def _draw_footer(
        self,
        screen: pygame.Surface,
        w: int,
        h: int,
        scale: float,
        bounds: _Bounds | None = None,
    ) -> None:
        # Footer with Captain prompt ("[A] Volver al Lobby")
        foot_rect = self._footer_rect(w, h, scale)
        _draw_shadow_card(
            screen,
            foot_rect,
            fill=ACCENT_YELLOW,
            radius=int(10 * scale),
            shadow_offset=max(2, int(3 * scale)),
            border_width=max(2, int(2 * scale)),
        )
        crown_size = int(14 * scale)
        draw_crown_icon(
            screen,
            (foot_rect.x + int(18 * scale), foot_rect.centery),
            size=crown_size,
        )
        foot_surf = self._font(int(13 * scale), bold=True).render(
            "[A] Volver al Lobby", True, INK_DARK
        )
        foot_text = foot_surf.get_rect(
            left=foot_rect.x + int(36 * scale),
            centery=foot_rect.centery,
        )
        screen.blit(foot_surf, foot_text)
        if bounds is not None:
            # Con escalas diminutas la corona y el texto se salen de la tarjeta.
            reach = max(6, crown_size // 2) + max(5, int(crown_size * 0.7)) + 4
            crown_cx, crown_cy = foot_rect.x + int(18 * scale), foot_rect.centery
            bounds.append(pygame.Rect(crown_cx - reach, crown_cy - reach, 2 * reach, 2 * reach))
            bounds.append(foot_text)
            bounds.texts.append(foot_text)

    # --- camino con caché ---

    def _calm(self, live: dict[str, Player], players: list[Player], now: float, scale: float) -> bool:
        """Nadie saluda: sin bocadillos ni saltos, lo que se mueve está acotado."""
        return not any(
            0.0 <= now - p.last_ping_at < 1.2 for p in players
        ) and not any(
            _greeting(live.get(s.player.id), now, scale)[0] for s in self.standings
        )

    def _cached_scene(self, w: int, h: int, scale: float) -> tuple | None:
        """Capa estática del podio: pedestales, insignias, puntos, nombres y pie.

        Devuelve (escena opaca con fondo, capa transparente solo con lo estático, cajas de
        lo estático, título renderizado) o ``None`` si algo que se mueve (cartel, avatares)
        pisaría lo que el original pinta después que ello.
        """
        key = (w, h, tuple(
            (s.player.id, s.player.name, s.rank, s.total_score) for s in self.standings
        ))
        if key in self._scene_cache:
            return self._scene_cache[key]
        slots, ground_y, ped_w = self._layout(w, h, scale)
        bounds: list[pygame.Rect] = []
        # Cada elemento se dibuja a la vez en la escena opaca y en la capa transparente.
        fg = pygame.Surface((w, h), pygame.SRCALPHA)
        scene = pygame.Surface((w, h))
        _draw_neobrutalist_background(scene, w, h)
        slot_boxes: list[tuple[pygame.Rect, pygame.Rect]] = []
        for target in (scene, fg):
            tb = _Bounds()
            slot_boxes = []
            for score, ped_cx, ped_h, ped_col, rank_badge in slots:
                ped_top = ground_y - ped_h
                n0 = len(tb)
                self._draw_pedestal(target, score, ped_cx, ped_top, ped_w, ped_h, ped_col,
                                    rank_badge, scale, tb)
                n1 = len(tb)
                self._draw_name_badge(target, score, ped_cx, ped_top, scale, tb)
                slot_boxes.append((_union(tb[n0:n1]), _union(tb[n1:])))
            f0 = len(tb)
            self._draw_footer(target, w, h, scale, tb)
            footer_parts = tb[f0:]
            bounds = tb
        footer = self._footer_rect(w, h, scale)
        sh = max(2, int(3 * scale))
        footer_box = _union([footer.inflate(sh, sh).move(sh // 2, sh // 2), *footer_parts])
        bounds.append(footer_box)
        entry = None
        if self._motion_clear(slots, ground_y, slot_boxes, footer_box, w, scale) and _opaque_under(
            fg, bounds.texts
        ):
            if pygame.display.get_surface():
                scene = scene.convert()
                fg = fg.convert_alpha()
            title = self._font(int(24 * scale), bold=True).render(
                self._banner_text(), True, INK_DARK
            )
            entry = (scene, fg, bounds, title, slots, ground_y)
        if len(self._scene_cache) >= 2:
            self._scene_cache.clear()
        self._scene_cache[key] = entry
        return entry

    def _motion_clear(
        self,
        slots: list,
        ground_y: int,
        slot_boxes: list[tuple[pygame.Rect, pygame.Rect]],
        footer_box: pygame.Rect,
        w: int,
        scale: float,
    ) -> bool:
        """El cartel y los avatares van por encima de la capa estática: no deben tocar nada
        que el original dibuje después que ellos."""
        everything = [b for pair in slot_boxes for b in pair] + [footer_box]
        # El cartel (con su sombra y su rebote) se dibuja antes que todo lo estático.
        banner = self._banner_rect(w, scale, 0.0)
        reach = int(6 * scale) + max(3, int(6 * scale)) + 4
        banner_box = pygame.Rect(
            banner.x - 4, banner.y - reach, banner.w + reach + 4, banner.h + 2 * reach
        )
        if any(banner_box.colliderect(b) for b in everything):
            return False
        for i, (score, ped_cx, ped_h, _col, _badge) in enumerate(slots):
            avatar_r = max(14, int((40 if score.rank == 1 else 34) * scale))
            base_cy = ground_y - ped_h - avatar_r - int(38 * scale)
            reach_x = int(avatar_r * 1.12) + 3
            up = avatar_r + int(14 * scale) + int(0.35 * 26 * scale) + int(4 * scale) + 8
            down = int(avatar_r * 1.12) + 2 + int(4 * scale)
            box = pygame.Rect(ped_cx - reach_x, base_cy - up, 2 * reach_x, up + down)
            # Se dibujan después del avatar: su propia placa de nombre, los pedestales
            # siguientes y el pie.
            later = [slot_boxes[i][1], footer_box]
            later += [b for pair in slot_boxes[i + 1:] for b in pair]
            if any(box.colliderect(b) for b in later):
                return False
        return True

    def _others_clear(
        self, entry: tuple, players: list[Player], w: int, h: int, scale: float
    ) -> bool:
        """Los jugadores de los lados se pintan antes que el pie: no deben tocarlo."""
        slots, ground_y, footer_box = entry[4], entry[5], entry[2][-1]
        radius = int(28 * scale)
        for _player, x, y in self._others_positions(slots, players, w, ground_y, scale):
            reach = int(radius * 1.12) + 3
            box = pygame.Rect(x - reach, y - reach, 2 * reach, 2 * reach + int(44 * scale) + int(14 * scale))
            if box.colliderect(footer_box):
                return False
        return True

    def _render_cached(
        self,
        screen: pygame.Surface,
        players: list[Player],
        now: float,
        scale: float,
        entry: tuple,
    ) -> None:
        w, h = screen.get_size()
        scene, fg, bounds, title, slots, ground_y = entry
        screen.blit(scene, (0, 0))
        boxes: list[pygame.Rect] = []
        self._draw_confetti(screen, w, h, scale, now, boxes)
        # El confeti va debajo de los pedestales: donde toca algo estático se vuelve a pegar
        # la capa transparente, solo en ese trozo.
        screen_rect = screen.get_rect()
        for box in boxes:
            if box.collidelist(bounds) != -1:
                area = box.clip(screen_rect)
                if area.width and area.height:
                    screen.blit(fg, area.topleft, area)
        self._draw_banner(screen, w, scale, now, "", title_surf=title)

        live = {p.id: p for p in players}
        greetings: list[tuple[int, int]] = []
        for score, ped_cx, ped_h, _col, _badge in slots:
            self._draw_slot_avatar(screen, score, ped_cx, ground_y - ped_h, now, live, scale,
                                   greetings)
        self._draw_others(screen, slots, players, w, ground_y, now, scale, greetings)


class _Bounds(list):
    """Cajas de lo estático del podio; ``texts`` son las de los textos."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: list[pygame.Rect] = []


def _opaque_under(layer: pygame.Surface, rects: list[pygame.Rect]) -> bool:
    """¿Todos los píxeles de la capa bajo cada texto son opacos?

    Un texto suavizado sobre un píxel transparente deja un píxel a medias, y al volver a
    pegarlo sobre el confeti se mezclaría dos veces. Pasa cuando el texto se sale de su tarjeta.
    """
    bounds = layer.get_rect()
    for rect in rects:
        area = rect.clip(bounds)
        if area.width and area.height:
            opaque = pygame.mask.from_surface(layer.subsurface(area), 254)
            if opaque.count() != area.width * area.height:
                return False
    return True


def _union(rects: list[pygame.Rect]) -> pygame.Rect:
    return rects[0].unionall(rects[1:]) if rects else pygame.Rect(0, 0, 0, 0)


def _scaled_font(cache: dict[int, pygame.font.Font], size: int) -> pygame.font.Font:
    size = max(10, size)
    if size not in cache:
        font = pygame.font.Font(None, int(size * 1.35))
        font.set_bold(True)
        cache[size] = font
    return cache[size]


def _wrap_lines(text: str, font: pygame.font.Font, max_width: int) -> list[str]:
    lines: list[str] = [""]
    for word in text.split():
        candidate = f"{lines[-1]} {word}".strip()
        if lines[-1] and font.size(candidate)[0] > max_width:
            lines.append(word)
        else:
            lines[-1] = candidate
    return lines


def _blit_wrapped(
    screen: pygame.Surface,
    text: str,
    font: pygame.font.Font,
    centerx: int,
    top: int,
    max_width: int,
) -> None:
    for i, line in enumerate(_wrap_lines(text, font, max_width)):
        surf = font.render(line, True, INK_DARK)
        screen.blit(surf, surf.get_rect(centerx=centerx, top=top + i * font.get_linesize()))


class GameSelectRenderer:
    def __init__(self) -> None:
        self.games: list[MinigameInfo] = []
        self.played_ids: set[str] = set()
        self.selected_index: int = 0
        self._fonts: dict[int, pygame.font.Font] = {}
        # Pantalla ya dibujada (ver render). Se puede apagar para compararla píxel a píxel
        # con el dibujado completo (tests/test_select_scene_cache.py).
        self.scene_cache_enabled: bool = True
        self._scene_cache: dict[tuple, pygame.Surface] = {}

    def set_games(self, games: list[MinigameInfo], played_ids: set[str]) -> None:
        self.games = list(games)
        self.played_ids = set(played_ids)
        self.selected_index = next(
            (i for i, g in enumerate(self.games) if g.id not in self.played_ids), 0
        )

    @property
    def selected_game(self) -> MinigameInfo | None:
        return self.games[self.selected_index] if self.games else None

    @property
    def columns(self) -> int:
        count = len(self.games)
        if count <= 6:
            return max(1, min(count, 3))
        if count <= 12:
            return 4
        return 5 if count <= 15 else 6

    def move(self, direction: str | None) -> bool:
        """Izquierda/derecha recorren la lista; arriba/abajo, la columna de la cuadrícula."""
        if direction not in ("left", "right", "up", "down") or not self.games:
            return False
        count = len(self.games)
        step = -1 if direction in ("left", "up") else 1
        if direction in ("left", "right"):
            self.selected_index = (self.selected_index + step) % count
            return True
        cols = self.columns
        row, col = divmod(self.selected_index, cols)
        rows_in_column = (count - col + cols - 1) // cols
        target = ((row + step) % rows_in_column) * cols + col
        moved = target != self.selected_index
        self.selected_index = target
        return moved

    def card_rects(self, w: int, h: int) -> list[pygame.Rect]:
        """Posición de cada juego en la cuadrícula, sin el realce del seleccionado."""
        scale = min(w / 1280.0, h / 720.0)
        cols = self.columns
        rows = max(1, (len(self.games) + cols - 1) // cols)
        gap = int(18 * scale)
        card_w = min(int(340 * scale), (w - int(80 * scale) - gap * (cols - 1)) // cols)
        area_top, area_h = int(108 * scale), int(336 * scale)
        card_h = min(int(150 * scale), (area_h - gap * (rows - 1)) // rows)
        left = (w - (card_w * cols + gap * (cols - 1))) // 2
        top = area_top + (area_h - (card_h * rows + gap * (rows - 1))) // 2
        return [
            pygame.Rect(left + (i % cols) * (card_w + gap), top + (i // cols) * (card_h + gap),
                        card_w, card_h)
            for i in range(len(self.games))
        ]

    def _render_coop_tag(self, screen: pygame.Surface, card: pygame.Rect, scale: float) -> None:
        """Pegatina «COOP» montada sobre el borde de arriba de la tarjeta."""
        tag = pygame.Rect(0, 0, int(58 * scale), int(20 * scale))
        tag.midright = (card.right - int(8 * scale), card.top)
        _draw_shadow_card(screen, tag, fill=ACCENT_CORAL, radius=tag.height // 2,
                          shadow_offset=2, border_width=max(2, int(2 * scale)))
        text = _scaled_font(self._fonts, int(12 * scale)).render("COOP", True, INK_DARK)
        screen.blit(text, text.get_rect(center=tag.center))

    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        """
        Esta pantalla no se anima: solo cambia al mover la cruceta, al entrar o salir gente
        y cuando parpadean los avatares. Dibujarla entera cuesta ~44 ms por fotograma en la
        Raspberry Pi 3B+ y copiarla ya hecha, ~7 ms, así que se guarda el resultado.
        """
        if not self.scene_cache_enabled:
            self._draw_scene(screen, players, now)
            return
        w, h = screen.get_size()
        key = (
            w, h, self.selected_index, frozenset(self.played_ids),
            tuple((g.id, g.title, g.instructions, g.cooperative) for g in self.games),
            tuple((p.name, p.color, p.shape) for p in players),
            bool(players) and (now % 3.6) > 3.45,  # los avatares parpadean
        )
        scene = self._scene_cache.get(key)
        if scene is None:
            while len(self._scene_cache) >= 4:  # 3,7 MB cada una: se descarta la más antigua
                del self._scene_cache[next(iter(self._scene_cache))]
            scene = pygame.Surface((w, h))
            if pygame.display.get_surface() is not None:
                scene = scene.convert()
            self._draw_scene(scene, players, now)
            self._scene_cache[key] = scene
        screen.blit(scene, (0, 0))

    def _draw_scene(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)
        _draw_neobrutalist_background(screen, w, h)

        title = _scaled_font(self._fonts, int(44 * scale)).render("ELIGE UN JUEGO", True, INK_DARK)
        screen.blit(title, title.get_rect(centerx=w // 2, centery=int(58 * scale)))

        rects = self.card_rects(w, h)
        # El seleccionado se dibuja el último para que su sombra quede por encima.
        for i in sorted(range(len(rects)), key=lambda n: n == self.selected_index):
            game, card = self.games[i], rects[i]
            selected = i == self.selected_index
            played = game.id in self.played_ids
            if selected:
                card = card.move(0, -int(6 * scale))
            _draw_shadow_card(
                screen, card,
                fill=ACCENT_YELLOW if selected else (DOT_CREAM if played else CARD_WHITE),
                radius=int(16 * scale), shadow_offset=int((10 if selected else 5) * scale),
                border_width=max(3, int((6 if selected else 3) * scale)),
            )
            badge_h = int(24 * scale)
            # El título se centra en el hueco que deja la marca de jugado.
            area_h = card.height - (badge_h if played else 0)
            text_w = card.width - int(20 * scale)
            # Con muchos juegos las tarjetas son estrechas: se reduce la letra.
            for size in (24, 21, 18, 16):
                font = _scaled_font(self._fonts, int(size * scale))
                lines = _wrap_lines(game.title, font, text_w)
                if (len(lines) * font.get_linesize() <= area_h - int(8 * scale)
                        and all(font.size(line)[0] <= text_w for line in lines)):
                    break
            top = card.y + max(int(6 * scale), (area_h - len(lines) * font.get_linesize()) // 2)
            _blit_wrapped(screen, game.title, font, card.centerx, top, text_w)
            if game.cooperative:
                self._render_coop_tag(screen, card, scale)
            if played:
                badge = pygame.Rect(0, 0, int(96 * scale), badge_h)
                badge.midbottom = (card.centerx, card.bottom - int(8 * scale))
                _draw_shadow_card(screen, badge, fill=ACCENT_MINT, radius=badge.height // 2,
                                  shadow_offset=2, border_width=max(2, int(2 * scale)))
                done = _scaled_font(self._fonts, int(13 * scale)).render("JUGADO", True, INK_DARK)
                screen.blit(done, done.get_rect(center=badge.center))

        game = self.selected_game
        if game is not None:
            panel = pygame.Rect(0, 0, int(1120 * scale), int(100 * scale))
            panel.midtop = (w // 2, int(462 * scale))
            _draw_shadow_card(screen, panel, fill=CARD_WHITE, radius=int(16 * scale),
                              shadow_offset=int(5 * scale), border_width=max(2, int(3 * scale)))
            _render_wrapped_text(
                screen, game.instructions, _scaled_font(self._fonts, int(20 * scale)), INK_DARK,
                panel.inflate(-int(40 * scale), -int(16 * scale)), line_spacing=int(4 * scale),
            )

        if players:
            spacing = min(int(120 * scale), (w - int(80 * scale)) // len(players))
            start_x = w // 2 - (len(players) - 1) * spacing // 2
            for i, p in enumerate(players):
                ax, ay = start_x + i * spacing, int(605 * scale)
                draw_cute_avatar(screen, (ax, ay), int(22 * scale), p.color, p.shape,
                                 is_pinging=False, t=now)
                name = _scaled_font(self._fonts, int(14 * scale)).render(p.name[:10], True, INK_DARK)
                screen.blit(name, name.get_rect(centerx=ax, centery=ay + int(38 * scale)))

        back = "" if self.played_ids else "   [B] Volver al inicio"
        hint = _scaled_font(self._fonts, int(18 * scale)).render(
            f"Capitán:  Cruceta: elegir   [A] Jugar{back}", True, INK_DARK
        )
        screen.blit(hint, hint.get_rect(centerx=w // 2, centery=int(690 * scale)))


class PauseDialogRenderer:
    RESUME = 0
    RESTART = 1
    EXIT = 2
    OPTIONS = ("REANUDAR", "REINICIAR JUEGO", "SALIR AL INICIO")

    def __init__(self) -> None:
        self.selected_option: int = self.RESUME
        self._fonts: dict[int, pygame.font.Font] = {}

    def reset(self) -> None:
        self.selected_option = self.RESUME

    def move(self, direction: str | None) -> bool:
        step = {"up": -1, "left": -1, "down": 1, "right": 1}.get(direction or "")
        if step is None:
            return False
        self.selected_option = (self.selected_option + step) % len(self.OPTIONS)
        return True

    def render(self, screen: pygame.Surface) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)
        veil = pygame.Surface((w, h), pygame.SRCALPHA)
        veil.fill((INK_DARK[0], INK_DARK[1], INK_DARK[2], 150))
        screen.blit(veil, (0, 0))

        card = pygame.Rect(0, 0, int(520 * scale), int(420 * scale))
        card.center = (w // 2, h // 2)
        _draw_shadow_card(screen, card, fill=CARD_WHITE, radius=int(24 * scale),
                          shadow_offset=int(10 * scale), border_width=max(3, int(5 * scale)))
        title = _scaled_font(self._fonts, int(40 * scale)).render("PAUSA", True, INK_DARK)
        screen.blit(title, title.get_rect(centerx=card.centerx, centery=card.y + int(58 * scale)))

        for i, label in enumerate(self.OPTIONS):
            button = pygame.Rect(0, 0, int(380 * scale), int(62 * scale))
            button.midtop = (card.centerx, card.y + int((112 + i * 82) * scale))
            selected = i == self.selected_option
            _draw_shadow_card(screen, button, fill=ACCENT_YELLOW if selected else BG_CREAM,
                              radius=int(16 * scale),
                              shadow_offset=int((7 if selected else 3) * scale),
                              border_width=max(2, int((5 if selected else 3) * scale)))
            text = _scaled_font(self._fonts, int(22 * scale)).render(label, True, INK_DARK)
            screen.blit(text, text.get_rect(center=button.center))

        hint = _scaled_font(self._fonts, int(14 * scale)).render(
            "Capitán:  Cruceta: elegir   [A] Aceptar   [B] Reanudar", True, INK_DARK
        )
        screen.blit(hint, hint.get_rect(centerx=card.centerx, centery=card.bottom - int(30 * scale)))


class NetworkRenderer:
    """Pantalla de espera mientras la consola prepara la WiFi."""

    def __init__(self) -> None:
        self._fonts: dict[int, pygame.font.Font] = {}

    def render(
        self,
        screen: pygame.Surface,
        phase: str,
        seconds_left: int,
        wifi_name: str,
        error: str | None = None,
    ) -> None:
        w, h = screen.get_size()
        scale = min(w / 1280.0, h / 720.0)
        _draw_neobrutalist_background(screen, w, h)

        card = pygame.Rect(0, 0, int(760 * scale), int(420 * scale))
        card.center = (w // 2, h // 2)
        _draw_shadow_card(screen, card, fill=CARD_WHITE, radius=int(24 * scale),
                          shadow_offset=int(10 * scale), border_width=max(3, int(5 * scale)))

        big = ""
        if error:
            title, detail = "NO SE PUDO PREPARAR LA WIFI", "Pulsa Enter para continuar"
        elif phase == "waiting":
            title, detail = "BUSCANDO UNA WIFI CONOCIDA", f"Si no aparece, se creará «{wifi_name}»"
            big = str(seconds_left)
        elif phase == "creating":
            title, detail = "CREANDO LA WIFI DEL JUEGO", f"Nombre: «{wifi_name}» (sin contraseña)"
        else:
            title, detail = "COMPROBANDO LA WIFI", "Un momento..."

        def _line(text: str, size: int, y: int) -> None:
            font = _scaled_font(self._fonts, int(size * scale))
            surf = font.render(text, True, INK_DARK)
            screen.blit(surf, surf.get_rect(centerx=card.centerx, centery=card.y + int(y * scale)))

        _line(title, 34, 80)
        if big:
            _line(big, 110, 210)
        _line(detail, 22, 340)
        if error:
            rect = pygame.Rect(card.x, card.y + int(130 * scale), card.width, int(160 * scale))
            _render_wrapped_text(screen, error[:200], _scaled_font(self._fonts, int(18 * scale)),
                                 INK_DARK, rect.inflate(-int(60 * scale), 0))
