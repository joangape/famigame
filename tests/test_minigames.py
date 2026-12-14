from __future__ import annotations

import os
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import math
import pytest
import pygame

from src.audio import SoundEngine
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore
from src.state import Player


def _create_test_player(
    player_id: str = "p1", number: int = 1, is_capitan: bool = False
) -> Player:
    return Player(
        id=player_id,
        number=number,
        name=f"Player {number}",
        color="#FF5A5F",
        shape="circle",
        connected_at=100.0,
        last_ping_at=100.0,
        is_capitan=is_capitan,
    )


def _create_test_info() -> MinigameInfo:
    return MinigameInfo(
        id="test_minigame",
        title="Test Minigame",
        subtitle="Subtitle",
        instructions="Instructions",
        controls_hint="Controls",
        duration=3.0,
    )


def test_base_minigame_package_export():
    import src.minigames
    from src.minigames import BaseMinigame as ExportedBaseMinigame

    assert ExportedBaseMinigame is BaseMinigame
    assert "BaseMinigame" in src.minigames.__all__


def test_base_minigame_is_abstract_and_cannot_be_instantiated():
    info = _create_test_info()
    players = [_create_test_player()]
    with pytest.raises(TypeError) as excinfo:
        BaseMinigame(info, players)  # type: ignore[abstract]
    assert "Can't instantiate abstract class BaseMinigame" in str(excinfo.value)


@pytest.mark.parametrize(
    "missing_method",
    ["init", "handle_input", "update", "render", "is_finished", "get_scores"],
)
def test_subclass_missing_lifecycle_method_cannot_be_instantiated(missing_method: str):
    info = _create_test_info()
    players = [_create_test_player()]

    methods = {
        "init": lambda self, players, screen_size: None,
        "handle_input": lambda self, player, action, direction=None, button=None: True,
        "update": lambda self, dt: None,
        "render": lambda self, screen, players, now: None,
        "is_finished": lambda self: False,
        "get_scores": lambda self: [],
    }
    del methods[missing_method]

    IncompleteClass = type("IncompleteMinigame", (BaseMinigame,), methods)

    with pytest.raises(TypeError) as excinfo:
        IncompleteClass(info, players)
    assert missing_method in str(excinfo.value)


def test_concrete_minigame_lifecycle_methods_invocation():
    class DummyMinigame(BaseMinigame):
        def __init__(
            self,
            info: MinigameInfo,
            players: list[Player],
            screen_size: tuple[int, int] = (1280, 720),
            sound_engine: SoundEngine | None = None,
        ) -> None:
            self.init_calls: list[tuple[list[Player], tuple[int, int]]] = []
            self.input_calls: list[tuple[Player, str, str | None, str | None]] = []
            self.updates: list[float] = []
            self.renders: list[float] = []
            self.finished: bool = False
            super().__init__(info, players, screen_size, sound_engine)

        def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
            self.init_calls.append((players, screen_size))

        def handle_input(
            self,
            player: Player,
            action: str,
            direction: str | None = None,
            button: str | None = None,
        ) -> bool:
            self.input_calls.append((player, action, direction, button))
            return True

        def update(self, dt: float) -> None:
            self.updates.append(dt)

        def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
            self.renders.append(now)

        def is_finished(self) -> bool:
            return self.finished

        def get_scores(self) -> list[PlayerScore]:
            return [
                PlayerScore(player=p, round_score=100, total_score=100, rank=1)
                for p in self.players
            ]

    info = _create_test_info()
    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    players = [p1, p2]

    # Test default instantiation
    game = DummyMinigame(info, players)
    assert game.info == info
    assert game.players == players
    assert game.screen_size == (1280, 720)
    assert isinstance(game.sound_engine, SoundEngine)
    assert len(game.init_calls) == 1
    assert game.init_calls[0] == (players, (1280, 720))

    # Test custom screen size and sound engine
    custom_engine = SoundEngine(auto_init=False)
    custom_game = DummyMinigame(
        info, players, screen_size=(1920, 1080), sound_engine=custom_engine
    )
    assert custom_game.screen_size == (1920, 1080)
    assert custom_game.sound_engine is custom_engine
    assert custom_game.init_calls[0] == (players, (1920, 1080))

    # Test lifecycle method calls
    # 1. init can be called manually
    game.init([p1], (800, 600))
    assert len(game.init_calls) == 2
    assert game.init_calls[1] == ([p1], (800, 600))

    # 2. handle_input
    handled = game.handle_input(p1, "direction", direction="up")
    assert handled is True
    assert game.input_calls[-1] == (p1, "direction", "up", None)

    handled_btn = game.handle_input(p2, "button_down", button="a")
    assert handled_btn is True
    assert game.input_calls[-1] == (p2, "button_down", None, "a")

    # 3. update
    game.update(0.016)
    assert game.updates == [0.016]

    # 4. render
    surface = pygame.Surface((1280, 720))
    game.render(surface, players, 12.5)
    assert game.renders == [12.5]

    # 5. is_finished
    assert game.is_finished() is False
    game.finished = True
    assert game.is_finished() is True

    # 6. get_scores
    scores = game.get_scores()
    assert len(scores) == 2
    assert scores[0].player == p1
    assert scores[0].round_score == 100
    assert scores[1].player == p2


class _ConcreteTestMinigame(BaseMinigame):
    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        pass

    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        return True

    def update(self, dt: float) -> None:
        pass

    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        pass

    def is_finished(self) -> bool:
        return False

    def get_scores(self) -> list[PlayerScore]:
        return []


def test_minigame_manager_package_export():
    import src.minigames
    from src.minigames.manager import MinigameManager
    from src.minigames import MinigameManager as ExportedMinigameManager

    assert ExportedMinigameManager is MinigameManager
    assert "MinigameManager" in src.minigames.__all__


def test_minigame_manager_empty_state():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    assert manager.get_registered() == []
    assert manager.get_info("nonexistent") is None
    assert manager.get_next_minigame() is None
    assert manager.advance_rotation() is None
    assert manager.get_cumulative_standings([]) == []

    with pytest.raises(KeyError):
        manager.create_game("nonexistent", [])


def test_minigame_manager_registration_and_lookup():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    info1 = MinigameInfo(
        id="game1",
        title="Game 1",
        subtitle="Sub 1",
        instructions="Inst 1",
        controls_hint="Ctrl 1",
    )
    manager.register(_ConcreteTestMinigame, info1)

    assert manager.get_registered() == [info1]
    assert manager.get_info("game1") == info1
    assert manager.get_info("unknown") is None

    # Invalid class registration raises TypeError
    class NotAMinigame:
        pass

    with pytest.raises(TypeError):
        manager.register(NotAMinigame, info1)  # type: ignore[arg-type]

    # Re-registering updates without duplicating in rotation
    info1_updated = MinigameInfo(
        id="game1",
        title="Game 1 Updated",
        subtitle="Sub 1",
        instructions="Inst 1",
        controls_hint="Ctrl 1",
    )
    manager.register(_ConcreteTestMinigame, info1_updated)
    assert manager.get_registered() == [info1_updated]
    assert len(manager.get_registered()) == 1


def test_minigame_manager_rotation_circular_wrap():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    info_a = MinigameInfo(id="game_a", title="A", subtitle="", instructions="", controls_hint="")
    info_b = MinigameInfo(id="game_b", title="B", subtitle="", instructions="", controls_hint="")
    info_c = MinigameInfo(id="game_c", title="C", subtitle="", instructions="", controls_hint="")

    manager.register(_ConcreteTestMinigame, info_a)
    manager.register(_ConcreteTestMinigame, info_b)
    manager.register(_ConcreteTestMinigame, info_c)

    # get_next_minigame inspects the next/current game without advancing
    assert manager.get_next_minigame() == info_a
    assert manager.get_next_minigame() == info_a

    # advance_rotation moves to the next game and returns it
    next_game = manager.advance_rotation()
    assert next_game == info_b
    assert manager.get_next_minigame() == info_b

    next_game = manager.advance_rotation()
    assert next_game == info_c
    assert manager.get_next_minigame() == info_c

    # Circular wrap-around back to game_a
    next_game = manager.advance_rotation()
    assert next_game == info_a
    assert manager.get_next_minigame() == info_a

    # Custom rotation order support
    manager.set_rotation(["game_c", "game_b"])
    assert manager.get_next_minigame() == info_c
    assert manager.advance_rotation() == info_b
    assert manager.advance_rotation() == info_c

    # set_rotation with unregistered game raises KeyError
    with pytest.raises(KeyError):
        manager.set_rotation(["game_a", "game_unregistered"])


def test_minigame_manager_create_game_instantiation():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    info = MinigameInfo(id="mock_game", title="Mock", subtitle="", instructions="", controls_hint="")
    manager.register(_ConcreteTestMinigame, info)

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    custom_engine = SoundEngine(auto_init=False)

    game_inst = manager.create_game(
        "mock_game",
        players=[p1, p2],
        screen_size=(1920, 1080),
        sound_engine=custom_engine,
    )
    assert isinstance(game_inst, _ConcreteTestMinigame)
    assert game_inst.info == info
    assert game_inst.players == [p1, p2]
    assert game_inst.screen_size == (1920, 1080)
    assert game_inst.sound_engine is custom_engine

    # Creating unregistered game raises KeyError
    with pytest.raises(KeyError) as excinfo:
        manager.create_game("invalid_game", [p1])
    assert "invalid_game" in str(excinfo.value)


def test_minigame_manager_scoring_accumulation_and_ranking():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p3 = _create_test_player("p3", 3)

    # Round 1: p1=100, p2=60, p3=40
    round1 = [
        PlayerScore(player=p1, round_score=100, total_score=0),
        PlayerScore(player=p2, round_score=60, total_score=0),
        PlayerScore(player=p3, round_score=40, total_score=0),
    ]
    res1 = manager.record_round_scores(round1)

    assert len(res1) == 3
    assert res1[0].player == p1
    assert res1[0].total_score == 100
    assert res1[0].rank == 1

    assert res1[1].player == p2
    assert res1[1].total_score == 60
    assert res1[1].rank == 2

    assert res1[2].player == p3
    assert res1[2].total_score == 40
    assert res1[2].rank == 3

    # Round 2: p2 scores 80 (total 140), p1 scores 20 (total 120), p3 scores 40 (total 80)
    round2 = [
        PlayerScore(player=p1, round_score=20, total_score=0),
        PlayerScore(player=p2, round_score=80, total_score=0),
        PlayerScore(player=p3, round_score=40, total_score=0),
    ]
    res2 = manager.record_round_scores(round2)

    # P2 now has highest total (140) -> rank 1
    assert res2[0].player == p2
    assert res2[0].total_score == 140
    assert res2[0].rank == 1

    # P1 has 120 -> rank 2
    assert res2[1].player == p1
    assert res2[1].total_score == 120
    assert res2[1].rank == 2

    # P3 has 80 -> rank 3
    assert res2[2].player == p3
    assert res2[2].total_score == 80
    assert res2[2].rank == 3

    # Tie handling: p1 scores 20 (total 140) tying with p2 (total 140), p3 scores 0 (total 80)
    round3 = [
        PlayerScore(player=p1, round_score=20, total_score=0),
        PlayerScore(player=p2, round_score=0, total_score=0),
        PlayerScore(player=p3, round_score=0, total_score=0),
    ]
    res3 = manager.record_round_scores(round3)
    # Both tied at 140 -> rank 1
    top_two = [res3[0], res3[1]]
    top_ids = {s.player.id for s in top_two}
    assert top_ids == {"p1", "p2"}
    assert res3[0].rank == 1
    assert res3[1].rank == 1
    assert res3[0].total_score == 140
    assert res3[1].total_score == 140
    # Next rank is 3
    assert res3[2].player == p3
    assert res3[2].total_score == 80
    assert res3[2].rank == 3


def test_minigame_manager_cumulative_standings_and_player_lifecycle():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p3 = _create_test_player("p3", 3)
    p4 = _create_test_player("p4", 4)

    manager.record_round_scores([
        PlayerScore(player=p1, round_score=100, total_score=0),
        PlayerScore(player=p2, round_score=50, total_score=0),
        PlayerScore(player=p3, round_score=20, total_score=0),
    ])

    # Player 2 disconnects -> standings for active players [p1, p3] only
    active_standings = manager.get_cumulative_standings([p1, p3])
    assert len(active_standings) == 2
    assert active_standings[0].player == p1
    assert active_standings[0].total_score == 100
    assert active_standings[0].rank == 1

    assert active_standings[1].player == p3
    assert active_standings[1].total_score == 20
    assert active_standings[1].rank == 2

    # New player joins: p4
    with_new_player = manager.get_cumulative_standings([p1, p3, p4])
    assert len(with_new_player) == 3
    assert with_new_player[2].player == p4
    assert with_new_player[2].total_score == 0
    assert with_new_player[2].rank == 3

    # Disconnected player 2 reconnects -> their score 50 is retained
    with_reconnected = manager.get_cumulative_standings([p1, p2, p3])
    assert len(with_reconnected) == 3
    assert with_reconnected[1].player == p2
    assert with_reconnected[1].total_score == 50
    assert with_reconnected[1].rank == 2


def test_minigame_manager_reset_scores():
    from src.minigames.manager import MinigameManager

    manager = MinigameManager()
    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)

    manager.record_round_scores([
        PlayerScore(player=p1, round_score=100, total_score=0),
        PlayerScore(player=p2, round_score=60, total_score=0),
    ])

    standings = manager.get_cumulative_standings([p1, p2])
    assert standings[0].total_score == 100

    manager.reset_scores()

    standings_reset = manager.get_cumulative_standings([p1, p2])
    assert len(standings_reset) == 2
    assert standings_reset[0].total_score == 0
    assert standings_reset[1].total_score == 0


# ==============================================================================
# Task 3: Bomb Dodge Minigame Mechanics & Arena Physics Tests
# ==============================================================================


def test_bomb_dodge_package_export():
    import src.minigames
    from src.minigames import BombDodgeMinigame, BOMB_DODGE_INFO

    assert issubclass(BombDodgeMinigame, BaseMinigame)
    assert isinstance(BOMB_DODGE_INFO, MinigameInfo)
    assert BOMB_DODGE_INFO.id == "bomb_dodge"
    assert "BombDodgeMinigame" in src.minigames.__all__
    assert "BOMB_DODGE_INFO" in src.minigames.__all__


def test_bomb_dodge_arena_bounds_and_player_positioning():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p3 = _create_test_player("p3", 3)
    p4 = _create_test_player("p4", 4)
    players = [p1, p2, p3, p4]

    game_720 = BombDodgeMinigame(BOMB_DODGE_INFO, players, screen_size=(1280, 720))
    arena_720 = game_720.arena_rect

    assert arena_720.width > 0 and arena_720.height > 0
    # All players positioned inside arena boundaries
    for p in players:
        st = game_720.players_state[p.id]
        assert arena_720.left <= st.x <= arena_720.right
        assert arena_720.top <= st.y <= arena_720.bottom
        assert st.lives == 3
        assert st.eliminated_at is None
        assert st.dash_cooldown_remaining == 0.0

    # 1080p resolution scaling check
    game_1080 = BombDodgeMinigame(BOMB_DODGE_INFO, players, screen_size=(1920, 1080))
    arena_1080 = game_1080.arena_rect
    assert arena_1080.width == pytest.approx(arena_720.width * 1.5, rel=1e-2)
    assert arena_1080.height == pytest.approx(arena_720.height * 1.5, rel=1e-2)
    for p in players:
        st = game_1080.players_state[p.id]
        assert arena_1080.left <= st.x <= arena_1080.right
        assert arena_1080.top <= st.y <= arena_1080.bottom


def test_bomb_dodge_continuous_movement_and_arena_clamping():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2], screen_size=(1280, 720))
    st1 = game.players_state["p1"]
    initial_x = st1.x
    initial_y = st1.y

    # Move right
    handled = game.handle_input(p1, "direction", direction="right")
    assert handled is True
    game.update(0.1)
    assert st1.x > initial_x
    assert st1.y == pytest.approx(initial_y)

    # Stop movement
    game.handle_input(p1, "direction", direction="none")
    stopped_x = st1.x
    game.update(0.1)
    assert st1.x == pytest.approx(stopped_x)

    # Move right continuously until hitting wall - must be clamped at wall
    game.players_state["p2"].y = game.arena_rect.top  # Fuera del camino
    game.handle_input(p1, "direction", direction="right")
    for _ in range(50):
        game.update(0.1)
    max_x = game.arena_rect.right - st1.radius
    assert st1.x == pytest.approx(max_x, abs=1.0)

    # Move up continuously until hitting top wall
    game.handle_input(p1, "direction", direction="up")
    for _ in range(50):
        game.update(0.1)
    min_y = game.arena_rect.top + st1.radius
    assert st1.y == pytest.approx(min_y, abs=1.0)


def test_bomb_dodge_diagonal_movement():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1], screen_size=(1280, 720))
    st = game.players_state["p1"]
    start_x, start_y = st.x, st.y

    game.handle_input(p1, "direction_change", direction="down_left")
    game.update(0.1)
    assert st.x < start_x
    assert st.y > start_y
    # Diagonal components should have moved roughly equal distances
    assert pytest.approx(start_x - st.x, rel=1e-2) == (st.y - start_y)


def test_bomb_dodge_dash_impulse_and_cooldown_spam_prevention():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    custom_engine = SoundEngine(auto_init=False)
    sound_calls = []
    custom_engine.play = lambda name: sound_calls.append(name)

    game = BombDodgeMinigame(
        BOMB_DODGE_INFO, [p1], screen_size=(1280, 720), sound_engine=custom_engine
    )
    st = game.players_state["p1"]
    # Move towards center to ensure room to dash
    st.x = game.arena_rect.centerx - 100
    st.y = game.arena_rect.centery

    game.handle_input(p1, "direction", direction="right")
    x_before_dash = st.x
    assert st.dash_cooldown_remaining == 0.0

    # Trigger dash with button [A]
    handled = game.handle_input(p1, "press", button="a")
    assert handled is True
    assert "jump" in sound_calls
    assert st.dash_cooldown_remaining == pytest.approx(1.5)
    assert st.x > x_before_dash
    dash_x = st.x

    # Spam button [A] immediately: cooldown should prevent another dash
    sound_calls.clear()
    game.handle_input(p1, "press", button="a")
    assert len(sound_calls) == 0
    assert st.x == pytest.approx(dash_x)
    assert st.dash_cooldown_remaining > 1.4

    # Advance time by 1.0s: cooldown remaining ~ 0.5s
    for _ in range(20):
        game.update(0.05)
    assert 0.4 < st.dash_cooldown_remaining < 0.6
    game.handle_input(p1, "press", button="a")
    assert len(sound_calls) == 0  # Still in cooldown

    # Advance another 0.6s to clear cooldown
    for _ in range(12):
        game.update(0.05)
    assert st.dash_cooldown_remaining == 0.0

    # Now dash can be triggered again
    game.handle_input(p1, "press", button="a")
    assert "jump" in sound_calls
    assert st.dash_cooldown_remaining == pytest.approx(1.5)


def test_bomb_dodge_dynamic_bomb_spawning_acceleration():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1], screen_size=(1280, 720))

    # At start (elapsed = 0), spawn interval is 1.6s
    assert len(game.bombs) == 0
    # Step forward 1.5s -> no bomb yet
    for _ in range(30):
        game.update(0.05)
    assert len(game.bombs) == 0

    # Step another 0.2s (total 1.7s) -> 1 bomb spawned
    for _ in range(4):
        game.update(0.05)
    assert len(game.bombs) == 1
    bomb = game.bombs[0]
    assert game.arena_rect.left <= bomb.target_x <= game.arena_rect.right
    assert game.arena_rect.top <= bomb.target_y <= game.arena_rect.bottom
    assert not bomb.detonated

    # At late match time (elapsed ~ 40s), spawn interval is much shorter (~0.5s)
    game.elapsed = 40.0
    game.bomb_spawn_timer = 0.0
    game.bombs.clear()
    for _ in range(12):  # 0.6s
        game.update(0.05)
    # Should have spawned at least 1 bomb within 0.6s
    assert len(game.bombs) >= 1


def test_bomb_dodge_damage_detonation_and_invulnerability():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    custom_engine = SoundEngine(auto_init=False)
    sound_calls = []
    custom_engine.play = lambda name: sound_calls.append(name)

    game = BombDodgeMinigame(
        BOMB_DODGE_INFO, [p1], screen_size=(1280, 720), sound_engine=custom_engine
    )
    st = game.players_state["p1"]
    assert st.lives == 3

    # Spawn a bomb directly at player position with fall_duration = 0.2s
    bomb1 = game.spawn_bomb(x=st.x, y=st.y, fall_duration=0.2, blast_radius=90.0)

    # Advance time before detonation
    game.update(0.05)
    assert not bomb1.detonated
    assert st.lives == 3

    # Advance until bomb detonates
    for _ in range(3):
        game.update(0.05)

    assert bomb1.detonated is True
    assert "explosion" in sound_calls
    assert "hit" in sound_calls
    assert st.lives == 2
    assert st.invulnerable_until == pytest.approx(game.elapsed + 1.5)

    # Spawn second bomb detonating immediately while player is invulnerable
    sound_calls.clear()
    bomb2 = game.spawn_bomb(x=st.x, y=st.y, fall_duration=0.05, blast_radius=90.0)
    game.update(0.05)
    assert bomb2.detonated is True
    assert "explosion" in sound_calls
    assert "hit" not in sound_calls  # No damage due to invulnerability
    assert st.lives == 2  # Lives preserved!

    # Advance past invulnerability duration (1.5s)
    for _ in range(32):  # 1.6s
        game.update(0.05)
    assert game.elapsed >= st.invulnerable_until

    # Next bomb should hit and reduce lives to 1
    sound_calls.clear()
    bomb3 = game.spawn_bomb(x=st.x, y=st.y, fall_duration=0.05, blast_radius=90.0)
    game.update(0.05)
    assert "hit" in sound_calls
    assert st.lives == 1


def test_bomb_dodge_elimination_recording():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1], screen_size=(1280, 720))
    st = game.players_state["p1"]
    st.lives = 1
    st.invulnerable_until = 0.0

    # Bomb deals fatal damage
    game.spawn_bomb(x=st.x, y=st.y, fall_duration=0.05, blast_radius=90.0)
    game.update(0.05)

    assert st.lives == 0
    assert st.eliminated_at == pytest.approx(game.elapsed)

    # Eliminated player cannot move or dash
    st_x_dead = st.x
    handled_dir = game.handle_input(p1, "direction", direction="right")
    assert handled_dir is False
    game.update(0.05)
    assert st.x == pytest.approx(st_x_dead)

    handled_dash = game.handle_input(p1, "press", button="a")
    assert handled_dash is False


def test_bomb_dodge_is_finished_conditions():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p3 = _create_test_player("p3", 3)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2, p3], screen_size=(1280, 720))

    assert game.is_finished() is False

    # Player 3 eliminated -> 2 survivors left
    game.players_state["p3"].lives = 0
    assert game.is_finished() is False

    # Player 2 eliminated -> 1 survivor left (<= 1 survivor)
    game.players_state["p2"].lives = 0
    assert game.is_finished() is True

    # Reset with 2 survivors at elapsed = 45.0s (match timeout)
    game.players_state["p2"].lives = 2
    assert game.is_finished() is False
    game.elapsed = 45.0
    assert game.is_finished() is True


def test_bomb_dodge_scoring_and_ranking():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p3 = _create_test_player("p3", 3)
    p4 = _create_test_player("p4", 4)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2, p3, p4], screen_size=(1280, 720))

    # P1: Survivor with 3 lives -> 1st place: 100 base + 30 heart bonus = 130
    game.players_state["p1"].lives = 3

    # P2: Survivor with 1 life -> 2nd place: 60 base + 10 heart bonus = 70
    game.players_state["p2"].lives = 1

    # P3: Eliminated at t = 30.0s -> 3rd place: 40 base + 0 = 40
    game.players_state["p3"].lives = 0
    game.players_state["p3"].eliminated_at = 30.0

    # P4: Eliminated at t = 10.0s -> 4th place: 20 base + 0 = 20
    game.players_state["p4"].lives = 0
    game.players_state["p4"].eliminated_at = 10.0

    scores = game.get_scores()
    assert len(scores) == 4

    assert scores[0].player == p1
    assert scores[0].rank == 1
    assert scores[0].round_score == 130

    assert scores[1].player == p2
    assert scores[1].rank == 2
    assert scores[1].round_score == 70

    assert scores[2].player == p3
    assert scores[2].rank == 3
    assert scores[2].round_score == 40

    assert scores[3].player == p4
    assert scores[3].rank == 4
    assert scores[3].round_score == 20


def test_bomb_dodge_simultaneous_wipeout_draw():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2], screen_size=(1280, 720))

    # Both players wiped out in the same frame at t = 20.0s
    game.players_state["p1"].lives = 0
    game.players_state["p1"].eliminated_at = 20.0
    game.players_state["p2"].lives = 0
    game.players_state["p2"].eliminated_at = 20.0

    assert game.is_finished() is True
    scores = game.get_scores()
    assert len(scores) == 2
    # Tied for 1st place with identical points
    assert scores[0].rank == 1
    assert scores[1].rank == 1
    assert scores[0].round_score == scores[1].round_score


def test_bomb_dodge_player_disconnect_handling():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p_unknown = _create_test_player("p_ghost", 99)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2], screen_size=(1280, 720))

    # Input from unknown player does not crash and returns False
    assert game.handle_input(p_unknown, "direction", direction="up") is False
    assert game.handle_input(p_unknown, "press", button="a") is False

    # Disconnect p2 mid-match
    game.disconnect_player("p2")
    assert game.players_state["p2"].lives == 0
    assert game.players_state["p2"].eliminated_at is not None

    # Render with only remaining players does not raise KeyError
    surface = pygame.Surface((1280, 720))
    game.render(surface, [p1], now=10.0)

    # get_scores does not crash
    scores = game.get_scores()
    assert len(scores) == 2


def test_bomb_dodge_render_720p_and_1080p():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO
    from src.host_ui import BG_CREAM, INK_DARK

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    players = [p1, p2]

    # Test 720p
    game_720 = BombDodgeMinigame(BOMB_DODGE_INFO, players, screen_size=(1280, 720))
    surf_720 = pygame.Surface((1280, 720))
    game_720.render(surf_720, players, now=1.0)

    # Check non-empty rendering and presence of theme colors
    colors_720 = {
        surf_720.get_at((x, y))[:3]
        for x in range(0, 1280, 50)
        for y in range(0, 720, 50)
    }
    assert len(colors_720) > 3
    assert BG_CREAM in colors_720 or INK_DARK in colors_720

    # Test 1080p
    game_1080 = BombDodgeMinigame(BOMB_DODGE_INFO, players, screen_size=(1920, 1080))
    surf_1080 = pygame.Surface((1920, 1080))
    game_1080.render(surf_1080, players, now=1.0)

    colors_1080 = {
        surf_1080.get_at((x, y))[:3]
        for x in range(0, 1920, 80)
        for y in range(0, 1080, 80)
    }
    assert len(colors_1080) > 3
    assert BG_CREAM in colors_1080 or INK_DARK in colors_1080


def test_bomb_dodge_render_components():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    players = [p1, p2]

    game = BombDodgeMinigame(BOMB_DODGE_INFO, players, screen_size=(1280, 720))
    st1 = game.players_state["p1"]
    st2 = game.players_state["p2"]

    # 1. Falling bomb with telegraphing shadow
    bomb_falling = game.spawn_bomb(
        x=game.arena_rect.centerx, y=game.arena_rect.centery, fall_duration=1.4
    )
    bomb_falling.elapsed = 0.7  # 50% fall progress

    # 2. Detonating bomb with shockwave
    bomb_detonated = game.spawn_bomb(
        x=game.arena_rect.centerx + 100, y=game.arena_rect.centery, fall_duration=1.0
    )
    bomb_detonated.detonated = True
    bomb_detonated.detonation_elapsed = 0.15

    # 3. Player 1 active with dash ready, Player 2 in dash cooldown and 1 life
    st1.lives = 3
    st1.dash_cooldown_remaining = 0.0
    st2.lives = 1
    st2.dash_cooldown_remaining = 0.8

    surf = pygame.Surface((1280, 720))
    game.render(surf, players, now=2.0)
    assert surf.get_at((game.arena_rect.centerx, game.arena_rect.centery)) is not None

    # 4. Invulnerability blinking alternates render states
    st1.invulnerable_until = 5.0
    surf_blink1 = pygame.Surface((1280, 720))
    surf_blink2 = pygame.Surface((1280, 720))
    game.render(surf_blink1, players, now=2.0)
    game.render(surf_blink2, players, now=2.1)
    p1_center = (int(st1.x), int(st1.y))
    diff_pixels = 0
    for dx in range(-int(st1.radius), int(st1.radius), 4):
        for dy in range(-int(st1.radius), int(st1.radius), 4):
            pt = (p1_center[0] + dx, p1_center[1] + dy)
            if surf_blink1.get_at(pt) != surf_blink2.get_at(pt):
                diff_pixels += 1
    assert diff_pixels > 0, "Blinking should alter rendering between 0.1s phases"

    # 5. Eliminated player
    st2.lives = 0
    st2.eliminated_at = 2.0
    surf_elim = pygame.Surface((1280, 720))
    game.render(surf_elim, players, now=2.5)
    assert surf_elim.get_at((int(st2.x), int(st2.y))) is not None


def test_host_screen_manager_bomb_dodge_full_lifecycle():
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO
    from src.screen_manager import HostScreenManager, ScreenState

    p1 = _create_test_player("p1", 1, is_capitan=True)
    p2 = _create_test_player("p2", 2, is_capitan=False)
    players = [p1, p2]

    manager = HostScreenManager("http://127.0.0.1:8080")
    # Verify default next_minigame is BOMB_DODGE_INFO
    assert manager.next_minigame == BOMB_DODGE_INFO
    assert manager.state == ScreenState.LOBBY

    screen = pygame.Surface((1280, 720))
    manager.render(screen, players, now=10.0)

    # Captain presses A in LOBBY to launch game
    launched = manager.handle_input(p1, "press", button="a")
    assert launched is True
    assert manager.lobby_renderer.is_launching is True
    manager.lobby_renderer.launch_started_at = 10.0

    # Advance past 0.5s lobby launch delay -> transitions to INTRO
    manager.update(now=10.6)
    assert manager.state == ScreenState.INTRO
    assert manager.current_minigame == BOMB_DODGE_INFO

    # Captain presses A to skip INTRO -> transitions to COUNTDOWN
    skipped = manager.handle_input(p1, "press", button="a")
    assert skipped is True
    assert manager.state == ScreenState.COUNTDOWN

    # Advance past countdown duration (3.0s + 0.5s "¡YA!") -> transitions to GAME
    manager.update(now=10.6 + 3.6)
    assert manager.state == ScreenState.GAME

    # In GAME state, verify active_game is instantiated as BombDodgeMinigame
    assert manager.active_game is not None
    assert isinstance(manager.active_game, BombDodgeMinigame)
    active_game = manager.active_game

    st1 = active_game.players_state["p1"]
    init_x, init_y = st1.x, st1.y

    # Inputs routed to active_game: direction_change and button a
    dir_handled = manager.handle_input(p1, "direction_change", direction="right")
    assert dir_handled is True
    assert st1.input_direction == "right"

    # update(now) advances active_game with clamped dt
    manager.update(now=14.3)
    assert st1.x > init_x

    dash_handled = manager.handle_input(p1, "press", button="a")
    assert dash_handled is True
    assert st1.dash_cooldown_remaining > 0.0

    # Render delegates to active_game without error
    manager.render(screen, players, now=14.4)

    # When active_game is finished, update(now) records scores and transitions to RESULTS
    active_game.players_state["p2"].lives = 0
    active_game.players_state["p2"].eliminated_at = 14.4
    assert active_game.is_finished() is True

    manager.update(now=14.5)
    assert manager.state == ScreenState.RESULTS
    assert len(manager.scores) == 2
    assert manager.scores[0].player.id == "p1"
    assert manager.scores[0].total_score > 0

    # In RESULTS: captain pressing [A] advances to next game or PODIUM if final
    next_info = MinigameInfo("test_g2", "Game 2", "Sub", "Inst", "Ctrl")
    manager.next_minigame = next_info
    next_handled = manager.handle_input(p1, "press", button="a")
    assert next_handled is True
    assert manager.state == ScreenState.INTRO
    assert manager.current_minigame == next_info

    # Test final round advancement to PODIUM
    manager.finish_minigame(manager.scores, is_final=True)
    assert manager.state == ScreenState.RESULTS
    assert manager.is_final_round is True
    podium_handled = manager.handle_input(p1, "press", button="a")
    assert podium_handled is True
    assert manager.state == ScreenState.PODIUM


# ==============================================================================
# Task 6: Review Focus Edge Cases & End-to-End Test Suite
# ==============================================================================


def test_player_disconnect_during_minigame():
    """
    Review Focus Edge Case 1: Player disconnects mid-match.
    Verifies that player disconnection or leave events during an active match:
    1. Do not raise KeyError in minigame, screen manager or renderer.
    2. Correctly updates player status (lives=0, marked eliminated).
    3. Prevents inputs from the disconnected player.
    4. Automatically ends the match when <= 1 survivor remains.
    5. Cleanly transitions HostScreenManager to RESULTS state with valid rankings.
    """
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO
    from src.screen_manager import HostScreenManager, ScreenState

    p1 = _create_test_player("p1", 1, is_capitan=True)
    p2 = _create_test_player("p2", 2, is_capitan=False)
    p3 = _create_test_player("p3", 3, is_capitan=False)
    players = [p1, p2, p3]

    manager = HostScreenManager("http://127.0.0.1:8080")
    screen = pygame.Surface((1280, 720))

    # Fast forward into GAME state
    manager.start_minigame(BOMB_DODGE_INFO, now=10.0)
    manager.start_countdown(now=10.0)
    manager.start_game(now=14.0)
    manager.render(screen, players, now=14.0)

    assert manager.state == ScreenState.GAME
    assert isinstance(manager.active_game, BombDodgeMinigame)
    active_game = manager.active_game

    # Verify all 3 players active
    assert len(active_game.players_state) == 3
    for p in players:
        assert active_game.players_state[p.id].lives == 3
    assert active_game.is_finished() is False

    # 1. Player 3 disconnects mid-game (event_type="leave")
    manager.handle_player_event("leave", p3)

    # State checks for p3
    st3 = active_game.players_state["p3"]
    assert st3.lives == 0
    assert st3.eliminated_at is not None
    assert st3.input_direction == "none"

    # Input from disconnected p3 is rejected
    assert active_game.handle_input(p3, "direction", direction="right") is False
    assert active_game.handle_input(p3, "press", button="a") is False
    assert manager.handle_input(p3, "press", button="a") is False

    # 2 survivors left (p1, p2): game should still be active
    assert active_game.is_finished() is False
    assert manager.state == ScreenState.GAME

    # Render with remaining connected players [p1, p2] - no KeyError
    manager.render(screen, [p1, p2], now=14.5)
    manager.update(now=14.6)
    assert manager.state == ScreenState.GAME

    # 2. Player 2 disconnects - now only 1 survivor remains (p1)
    manager.handle_player_event("leave", p2)

    # Game should automatically finish because <= 1 survivor remains
    assert active_game.is_finished() is True
    manager.update(now=14.7)
    assert manager.state == ScreenState.RESULTS

    # Standings verification: p1 is 1st place, p2 is 2nd, p3 is 3rd
    assert len(manager.scores) == 3
    assert manager.scores[0].player == p1
    assert manager.scores[0].rank == 1
    assert manager.scores[0].total_score > manager.scores[1].total_score

    assert manager.scores[1].player == p2
    assert manager.scores[1].rank == 2

    assert manager.scores[2].player == p3
    assert manager.scores[2].rank == 3

    # Disconnecting an unknown or already disconnected player is a safe no-op
    p_ghost = _create_test_player("p_ghost", 99)
    manager.handle_player_event("leave", p_ghost)
    manager.disconnect_player("p_ghost")
    manager.disconnect_player("p3")


def test_simultaneous_wipeout_draw_handling():
    """
    Review Focus Edge Case 2: Simultaneous wipeout / draw.
    Verifies that if multiple players are eliminated in the exact same frame:
    1. Rankings do not crash or raise division by zero.
    2. Players eliminated simultaneously receive equal (tied) ranks and identical points.
    3. Cumulative score calculation and Olympic ranking (e.g. 1, 1, 3, 4) operate correctly.
    4. Handles 2-player, 3-player, and full 4-player simultaneous wipeouts cleanly.
    """
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO
    from src.minigames.manager import MinigameManager

    # Scenario A: 2-player match simultaneous wipeout by single explosion
    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    game2 = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2], screen_size=(1280, 720))

    # Both players at 1 life, placed at same coordinate
    game2.players_state["p1"].lives = 1
    game2.players_state["p2"].lives = 1
    game2.players_state["p1"].x = 640.0
    game2.players_state["p1"].y = 400.0
    game2.players_state["p2"].x = 640.0
    game2.players_state["p2"].y = 400.0

    # Spawn bomb directly on top of both players
    bomb = game2.spawn_bomb(x=640.0, y=400.0, fall_duration=0.05, blast_radius=100.0)
    game2.update(0.05)

    assert bomb.detonated is True
    assert game2.players_state["p1"].lives == 0
    assert game2.players_state["p2"].lives == 0
    assert game2.players_state["p1"].eliminated_at == game2.players_state["p2"].eliminated_at
    assert game2.is_finished() is True

    scores2 = game2.get_scores()
    assert len(scores2) == 2
    assert scores2[0].rank == 1
    assert scores2[1].rank == 1
    assert scores2[0].round_score == scores2[1].round_score
    assert scores2[0].round_score == 100  # Base 100 for 1st place

    # Verify cumulative standings with ties
    mgr = MinigameManager()
    standings2 = mgr.record_round_scores(scores2)
    assert standings2[0].rank == 1
    assert standings2[1].rank == 1
    assert standings2[0].total_score == 100
    assert standings2[1].total_score == 100

    # Scenario B: 4-player match with a 2-way tie for 1st place
    p3 = _create_test_player("p3", 3)
    p4 = _create_test_player("p4", 4)
    game4 = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2, p3, p4], screen_size=(1280, 720))

    # P4 eliminated at t=5.0s, P3 eliminated at t=10.0s
    game4.players_state["p4"].lives = 0
    game4.players_state["p4"].eliminated_at = 5.0
    game4.players_state["p3"].lives = 0
    game4.players_state["p3"].eliminated_at = 10.0

    # P1 and P2 eliminated simultaneously at t=25.0s
    game4.players_state["p1"].lives = 0
    game4.players_state["p1"].eliminated_at = 25.0
    game4.players_state["p2"].lives = 0
    game4.players_state["p2"].eliminated_at = 25.0

    assert game4.is_finished() is True
    scores4 = game4.get_scores()
    assert len(scores4) == 4

    # P1 & P2 tied for 1st (rank 1, 100 pts)
    top_two = [scores4[0], scores4[1]]
    assert {s.player.id for s in top_two} == {"p1", "p2"}
    assert top_two[0].rank == 1
    assert top_two[1].rank == 1
    assert top_two[0].round_score == 100
    assert top_two[1].round_score == 100

    # P3 is 3rd place (rank 3, 40 pts)
    assert scores4[2].player == p3
    assert scores4[2].rank == 3
    assert scores4[2].round_score == 40

    # P4 is 4th place (rank 4, 20 pts)
    assert scores4[3].player == p4
    assert scores4[3].rank == 4
    assert scores4[3].round_score == 20

    # Scenario C: 4-way simultaneous wipeout (all players wiped out in frame 1)
    game_all = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2, p3, p4], screen_size=(1280, 720))
    for p in [p1, p2, p3, p4]:
        game_all.players_state[p.id].lives = 0
        game_all.players_state[p.id].eliminated_at = 0.05

    assert game_all.is_finished() is True
    scores_all = game_all.get_scores()
    assert len(scores_all) == 4
    for s in scores_all:
        assert s.rank == 1
        assert s.round_score == 100


def test_rapid_input_and_dash_spamming():
    """
    Review Focus Edge Case 3: Controller D-pad & Dash spamming.
    Verifies:
    1. Rapid alternating D-pad switches (100+ inputs/s) do not crash or tunnel player.
    2. Repeated button [A] mash during 1.5s dash cooldown does not bypass cooldown,
       does not re-trigger sound or velocity impulse, and cooldown ticks down smoothly.
    3. Dashing directly into arena perimeter clamps player position cleanly at wall
       and never tunnels outside arena rectangle boundaries.
    """
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    p1 = _create_test_player("p1", 1)
    sound_calls = []
    engine = SoundEngine(auto_init=False)
    engine.play = lambda name: sound_calls.append(name)

    game = BombDodgeMinigame(
        BOMB_DODGE_INFO, [p1], screen_size=(1280, 720), sound_engine=engine
    )
    st = game.players_state["p1"]
    arena = game.arena_rect

    # 1. Rapid D-pad directional spamming
    directions = ["up", "down", "left", "right", "up_left", "down_right", "up_right", "down_left", "none"]
    for i in range(120):
        d = directions[i % len(directions)]
        game.handle_input(p1, "direction_change", direction=d)
        game.update(0.01)
        # Verify clamped strictly inside arena
        assert arena.left + st.radius <= st.x <= arena.right - st.radius
        assert arena.top + st.radius <= st.y <= arena.bottom - st.radius

    # 2. Dash cooldown spamming
    st.x = float(arena.centerx)
    st.y = float(arena.centery)
    st.dash_cooldown_remaining = 0.0
    sound_calls.clear()

    # First dash succeeds
    dash_ok = game.handle_input(p1, "press", button="a")
    assert dash_ok is True
    assert "jump" in sound_calls
    assert st.dash_cooldown_remaining == pytest.approx(1.5)

    # Spam button [A] 50 times over the next 1.0s (within 1.5s cooldown)
    sound_calls.clear()
    for _ in range(50):
        res = game.handle_input(p1, "press", button="a")
        assert res is False
        game.update(0.02)

    # No additional jump sounds were triggered during cooldown
    assert "jump" not in sound_calls
    # Cooldown decremented by 50 * 0.02 = 1.0s -> remaining ~ 0.5s
    assert 0.45 <= st.dash_cooldown_remaining <= 0.55

    # Advance remaining 0.55s
    for _ in range(11):
        game.update(0.05)
    assert st.dash_cooldown_remaining == 0.0

    # Dash can now trigger successfully again
    assert game.handle_input(p1, "press", button="a") is True
    assert "jump" in sound_calls
    assert st.dash_cooldown_remaining == pytest.approx(1.5)

    # 3. Dash collision with perimeter walls (tunneling prevention)
    st.dash_cooldown_remaining = 0.0
    # Place right next to right wall (5px gap)
    st.x = arena.right - st.radius - 5.0
    st.y = float(arena.centery)
    game.handle_input(p1, "direction_change", direction="right")

    # Dash towards the wall (impulse is 110px, exceeds 5px gap)
    game.handle_input(p1, "press", button="a")
    # Must be clamped right at the inner edge, not tunneled through
    assert st.x == pytest.approx(arena.right - st.radius, abs=1e-3)
    assert st.x < arena.right

    # Dash into top-right corner
    st.dash_cooldown_remaining = 0.0
    st.y = arena.top + st.radius + 5.0
    game.handle_input(p1, "direction_change", direction="up_right")
    game.handle_input(p1, "press", button="a")
    assert st.x == pytest.approx(arena.right - st.radius, abs=1e-3)
    assert st.y == pytest.approx(arena.top + st.radius, abs=1e-3)


def test_resolution_scaling_extremes():
    """
    Review Focus Edge Case 4: Resolution resilience & extreme aspect ratios.
    Verifies rendering and positioning across:
    - 960x540 (minimum supported resolution)
    - 1280x720 (720p base resolution)
    - 1920x1080 (1080p FHD resolution)
    - 3840x2160 (4K UHD resolution)
    - 2560x1080 (21:9 ultrawide)
    - 1024x768 (4:3 aspect ratio)
    Ensures:
    1. Arena bounds and player coordinates remain positive and inside screen.
    2. HUD components and player status cards fit without crashing.
    3. Render pass executes without exceptions and draws visible pixels.
    """
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    resolutions = [
        (960, 540),
        (1280, 720),
        (1920, 1080),
        (3840, 2160),
        (2560, 1080),
        (1024, 768),
    ]

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    p3 = _create_test_player("p3", 3)
    p4 = _create_test_player("p4", 4)
    players = [p1, p2, p3, p4]

    for w, h in resolutions:
        game = BombDodgeMinigame(BOMB_DODGE_INFO, players, screen_size=(w, h))
        arena = game.arena_rect

        # 1. Bounds check
        assert arena.left > 0, f"Arena left {arena.left} <= 0 at {w}x{h}"
        assert arena.top > 0, f"Arena top {arena.top} <= 0 at {w}x{h}"
        assert arena.right < w, f"Arena right {arena.right} >= {w} at {w}x{h}"
        assert arena.bottom < h, f"Arena bottom {arena.bottom} >= {h} at {w}x{h}"
        assert arena.width > 200
        assert arena.height > 150

        # 2. Player positions inside arena
        for p in players:
            st = game.players_state[p.id]
            assert arena.left + st.radius <= st.x <= arena.right - st.radius
            assert arena.top + st.radius <= st.y <= arena.bottom - st.radius

        # 3. Surface rendering
        surface = pygame.Surface((w, h))
        game.render(surface, players, now=1.0)

        # 4. Active bomb rendering at boundary and center
        b_center = game.spawn_bomb(x=arena.centerx, y=arena.centery, fall_duration=1.0)
        b_center.elapsed = 0.5
        b_detonated = game.spawn_bomb(x=arena.left + 50, y=arena.top + 50, fall_duration=0.5)
        b_detonated.detonated = True
        b_detonated.detonation_elapsed = 0.1

        game.render(surface, players, now=1.5)

        # Check sample pixels to confirm non-empty render
        sample_colors = {
            surface.get_at((int(w * 0.1), int(h * 0.1)))[:3],
            surface.get_at((int(w * 0.5), int(h * 0.5)))[:3],
            surface.get_at((int(w * 0.9), int(h * 0.9)))[:3],
        }
        assert len(sample_colors) >= 2


def test_lag_spike_dt_clamping():
    """
    Review Focus Edge Case 5: Frame rate delta spikes / lag spike.
    Verifies:
    1. A sudden lag spike (dt=1.0s or dt=5.0s, e.g. OS sleep, window freeze)
       is clamped to maximum 0.05s per step in both BombDodgeMinigame and HostScreenManager.
    2. Players do not teleport through walls or cross the screen in one frame.
    3. Bombs do not instantly detonate or skip their telegraphing phase.
    4. Negative or zero dt values are handled safely without physics regression.
    """
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO, BASE_MOVE_SPEED
    from src.screen_manager import HostScreenManager

    p1 = _create_test_player("p1", 1)
    p2 = _create_test_player("p2", 2)
    game = BombDodgeMinigame(BOMB_DODGE_INFO, [p1, p2], screen_size=(1280, 720))
    st1 = game.players_state["p1"]
    initial_x = st1.x
    initial_y = st1.y

    # Move right
    game.handle_input(p1, "direction_change", direction="right")

    # Simulate sudden 5-second OS sleep / lag spike: update(5.0)
    game.update(5.0)

    # dt should have been clamped to 0.05s
    # Max displacement: BASE_MOVE_SPEED (260) * 0.05s = 13.0 pixels
    dx = st1.x - initial_x
    assert dx == pytest.approx(BASE_MOVE_SPEED * 0.05, abs=0.5)
    assert dx < 20.0, f"Player jumped {dx}px in a single frame during lag spike!"
    assert st1.y == pytest.approx(initial_y)

    # game.elapsed should have advanced by only 0.05s, not 5.0s
    assert game.elapsed == pytest.approx(0.05)

    # Bomb telegraphing integrity under lag spike
    bomb = game.spawn_bomb(x=st1.x, y=st1.y, fall_duration=1.4)
    # Simulate another 10.0s freeze
    game.update(10.0)
    # Bomb elapsed should be 0.05s, NOT detonated prematurely!
    assert bomb.elapsed == pytest.approx(0.05)
    assert not bomb.detonated
    assert st1.lives == 3

    # Negative and zero dt safety
    prev_elapsed = game.elapsed
    prev_x = st1.x
    game.update(-3.0)
    assert game.elapsed == pytest.approx(prev_elapsed)
    assert st1.x == pytest.approx(prev_x)

    game.update(0.0)
    assert game.elapsed == pytest.approx(prev_elapsed)

    # Test HostScreenManager dt clamping during lag spike
    manager = HostScreenManager("http://127.0.0.1:8080")
    manager.start_minigame(BOMB_DODGE_INFO, now=10.0)
    manager.start_countdown(now=10.0)
    manager.start_game(now=14.0)

    active_game = manager.active_game
    assert active_game is not None
    # Simulate 2.0s frame jump in HostScreenManager
    manager.update(now=16.0)
    # HostScreenManager clamped dt to 0.05s
    assert active_game.elapsed == pytest.approx(0.05)







def _collision_game(n: int = 2):
    from src.minigames.bomb_dodge import BombDodgeMinigame, BOMB_DODGE_INFO

    engine = SoundEngine(auto_init=False)
    engine.play = lambda name: None
    players = [_create_test_player(f"p{i}", i) for i in range(1, n + 1)]
    game = BombDodgeMinigame(
        BOMB_DODGE_INFO, players, screen_size=(1280, 720), sound_engine=engine
    )
    game.spawn_bomb = lambda *args, **kwargs: None  # Sin bombas aleatorias
    return game, players


def _place(game, player_id: str, x: float, y: float):
    st = game.players_state[player_id]
    st.x, st.y = float(x), float(y)
    return st


def _gap(a, b) -> float:
    return math.hypot(a.x - b.x, a.y - b.y) - a.radius - b.radius


def test_bomb_dodge_life_lost_sends_haptic_and_sound_to_that_player_only():
    game, _ = _collision_game()
    st = game.players_state["p1"]
    type(game).spawn_bomb(game, x=st.x, y=st.y, fall_duration=0.05, blast_radius=50.0)
    game.update(0.05)

    assert st.lives == 2
    assert [player_id for player_id, _ in game.drain_haptics()] == ["p1"]
    assert game.drain_sounds() == [("p1", "hit")]
    assert game.drain_haptics() == []


def test_bomb_dodge_player_cannot_push_another_and_bump_sounds_once():
    game, players = _collision_game()
    cx, cy = game.arena_rect.center
    a = _place(game, "p1", cx - 100, cy)
    b = _place(game, "p2", cx, cy)
    game.handle_input(players[0], "direction_change", direction="right")

    for _ in range(40):
        game.update(0.05)

    assert (b.x, b.y) == (float(cx), float(cy))
    assert _gap(a, b) == pytest.approx(0.0, abs=1e-6)
    assert sorted(game.drain_sounds()) == [("p1", "bump"), ("p2", "bump")]

    # Separarse y volver a chocar suena de nuevo
    game.handle_input(players[0], "direction_change", direction="left")
    for _ in range(8):
        game.update(0.05)
    game.handle_input(players[0], "direction_change", direction="right")
    for _ in range(10):
        game.update(0.05)
    assert len(game.drain_sounds()) == 2


def test_bomb_dodge_dash_stops_at_other_player():
    game, players = _collision_game()
    cx, cy = game.arena_rect.center
    a = _place(game, "p1", cx - 70, cy)
    b = _place(game, "p2", cx, cy)
    a.last_facing_direction = "right"

    assert game.handle_input(players[0], "press", button="a")

    assert a.x < b.x
    assert _gap(a, b) == pytest.approx(0.0, abs=1e-6)
    assert b.x == float(cx)


def test_bomb_dodge_off_center_collision_slides_around():
    game, players = _collision_game()
    cx, cy = game.arena_rect.center
    a = _place(game, "p1", cx - 100, cy - 20)
    b = _place(game, "p2", cx, cy)
    game.handle_input(players[0], "direction_change", direction="right")

    for _ in range(40):
        game.update(0.05)
        assert _gap(a, b) >= -1e-6

    assert a.x > b.x
    assert (b.x, b.y) == (float(cx), float(cy))


def test_bomb_dodge_eliminated_player_does_not_block():
    game, players = _collision_game(3)
    cx, cy = game.arena_rect.center
    a = _place(game, "p1", cx - 100, cy)
    b = _place(game, "p2", cx, cy)
    b.lives = 0
    game.handle_input(players[0], "direction_change", direction="right")

    for _ in range(20):
        game.update(0.05)

    assert a.x > b.x
    assert game.drain_sounds() == []


def test_bomb_dodge_crowd_never_overlaps():
    import random

    game, players = _collision_game(8)
    rng = random.Random(7)
    directions = ["up", "down", "left", "right", "none"]
    states = list(game.players_state.values())

    for frame in range(600):
        if frame % 10 == 0:
            for player in players:
                game.handle_input(player, "direction_change", direction=rng.choice(directions))
                if rng.random() < 0.2:
                    game.handle_input(player, "press", button="a")
        game.update(1 / 60)
        for i, a in enumerate(states):
            for b in states[i + 1 :]:
                assert _gap(a, b) >= -1e-4
