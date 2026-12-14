from __future__ import annotations

import pygame
import pytest

from src.minigames.coop import TeamResult, coop_scores, team_base_points
from src.screens import GameSelectRenderer, LeaderboardRenderer, MinigameInfo
from src.state import Player


def _player(n: int) -> Player:
    return Player(id=f"p{n}", number=n, name=f"Jugador {n}", color="#FF5964", shape="circle",
                  connected_at=float(n), last_ping_at=0.0)


def _by_id(scores) -> dict[str, int]:
    return {s.player.id: s.round_score for s in scores}


@pytest.mark.parametrize("stars,base", [(0, 50), (1, 60), (3, 80), (7, 80)])
def test_success_base_depends_on_stars(stars, base):
    assert team_base_points(TeamResult(True, stars, 1.0)) == base


@pytest.mark.parametrize("progress,base", [(0.0, 0), (0.5, 10), (0.99, 20), (1.5, 20), (-1.0, 0)])
def test_failure_base_is_proportional(progress, base):
    assert team_base_points(TeamResult(False, 0, progress)) == base


def test_extras_by_contribution():
    players = [_player(i) for i in range(1, 7)]
    contributions = {"p1": 5.0, "p2": 50.0, "p3": 40.0, "p4": 30.0, "p5": 0.0}
    scores = coop_scores(players, TeamResult(True, 2, 1.0), contributions)
    assert _by_id(scores) == {"p2": 90, "p3": 85, "p4": 80, "p1": 75, "p5": 70, "p6": 70}
    assert [s.player.id for s in scores] == ["p2", "p3", "p4", "p1", "p5", "p6"]
    assert [s.rank for s in scores] == [1, 2, 3, 4, 5, 5]
    assert all(s.total_score == s.round_score for s in scores)


def test_ties_share_the_extra():
    players = [_player(i) for i in range(1, 5)]
    contributions = {"p1": 10.0, "p2": 10.0, "p3": 5.0, "p4": 1.0}
    scores = coop_scores(players, TeamResult(True, 0, 1.0), contributions)
    assert _by_id(scores) == {"p1": 70, "p2": 70, "p3": 60, "p4": 55}
    assert [s.rank for s in scores] == [1, 1, 3, 4]


def test_disconnected_get_nothing_and_free_their_place():
    players = [_player(i) for i in range(1, 4)]
    scores = coop_scores(players, TeamResult(False, 0, 0.5), {"p1": 9.0, "p2": 3.0}, {"p1"})
    assert _by_id(scores) == {"p1": 0, "p2": 30, "p3": 10}


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
@pytest.mark.parametrize("success,final", [(True, False), (False, True)])
def test_results_banner_renders(size, success, final):
    pygame.init()
    players = [_player(i) for i in range(1, 9)]
    result = TeamResult(success, 2 if success else 0, 0.4, "¡Mudanza completada!", ["Golpes: 2"])
    renderer = LeaderboardRenderer()
    renderer.set_scores(coop_scores(players, result, {}), is_final=final, team_result=result)
    with_banner = pygame.Surface(size)
    renderer.render(with_banner, players, 0.0)
    renderer.set_scores(renderer.scores, is_final=final)
    assert renderer.team_result is None
    without = pygame.Surface(size)
    renderer.render(without, players, 0.0)
    assert pygame.image.tobytes(with_banner, "RGB") != pygame.image.tobytes(without, "RGB")


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_cooperative_card_has_a_tag(size):
    pygame.init()
    assert not MinigameInfo("a", "A", "", "", "").cooperative
    frames = []
    for cooperative in (False, True):
        renderer = GameSelectRenderer()
        renderer.set_games([MinigameInfo("a", "Juego", "", "Texto", "", cooperative=cooperative)], set())
        surface = pygame.Surface(size)
        renderer.render(surface, [], 0.0)
        frames.append(pygame.image.tobytes(surface, "RGB"))
    assert frames[0] != frames[1]
