from __future__ import annotations

import os
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pytest
import pygame

from src.audio import SoundEngine
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore
from src.state import Player


def _create_test_player(player_id: str = "p1", number: int = 1) -> Player:
    return Player(
        id=player_id,
        number=number,
        name=f"Player {number}",
        color="#FF5A5F",
        shape="circle",
        connected_at=100.0,
        last_ping_at=100.0,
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



