"""
Infraestructura común de los minijuegos cooperativos (EPIC-07): resultado de
equipo y reparto de puntos de torneo. No depende de ningún juego concreto.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

import src.host_ui  # noqa: F401  Resuelve la dependencia circular entre host_ui y screens
from src.screens import PlayerScore
from src.state import Player

SUCCESS_POINTS: int = 50
STAR_POINTS: int = 10
MAX_STARS: int = 3
FAILURE_POINTS: int = 20  # como mucho, proporcional a lo conseguido
TOP_EXTRAS: tuple[int, ...] = (20, 15, 10)
OTHER_EXTRA: int = 5
# Por debajo de esto no se considera que se haya aportado nada.
MIN_CONTRIBUTION: float = 1e-6


@dataclass
class TeamResult:
    """Cómo le ha ido al equipo. Lo pinta el cartel de la pantalla de resultados."""

    success: bool
    stars: int = 0  # 0-3
    progress: float = 0.0  # 0-1
    headline: str = ""
    details: list[str] = field(default_factory=list)


def team_base_points(result: TeamResult) -> int:
    """Puntos iguales para todo el equipo."""
    if result.success:
        return SUCCESS_POINTS + STAR_POINTS * max(0, min(MAX_STARS, result.stars))
    return round(FAILURE_POINTS * max(0.0, min(1.0, result.progress)))


def coop_scores(
    players: Sequence[Player],
    result: TeamResult,
    contributions: Mapping[str, float],
    disconnected: Collection[str] = (),
) -> list[PlayerScore]:
    """
    Base de equipo más un extra según la aportación de cada uno (20, 15 y 10 a
    los tres primeros y 5 al resto; 0 a quien no ha aportado). Los empatados
    reciben el mismo extra. Quien se ha desconectado se queda con 0.
    """
    base = team_base_points(result)
    useful = {
        p.id: contributions.get(p.id, 0.0)
        for p in players
        if p.id not in disconnected and contributions.get(p.id, 0.0) > MIN_CONTRIBUTION
    }
    points: dict[str, int] = {}
    for p in players:
        if p.id in disconnected:
            points[p.id] = 0
            continue
        extra = 0
        if p.id in useful:
            better = sum(value > useful[p.id] for value in useful.values())
            extra = TOP_EXTRAS[better] if better < len(TOP_EXTRAS) else OTHER_EXTRA
        points[p.id] = base + extra

    ordered = sorted(players, key=lambda p: (-points[p.id], p.number))
    scores: list[PlayerScore] = []
    rank = 1
    for i, player in enumerate(ordered):
        if i > 0 and points[player.id] < points[ordered[i - 1].id]:
            rank = i + 1
        scores.append(
            PlayerScore(player=player, round_score=points[player.id],
                        total_score=points[player.id], rank=rank)
        )
    return scores
