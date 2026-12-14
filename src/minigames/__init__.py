from __future__ import annotations

from src.minigames.base import BaseMinigame
from src.minigames.bomb_dodge import BOMB_DODGE_INFO, BombDodgeMinigame
from src.minigames.catcher import CATCHER_INFO, CatcherMinigame
from src.minigames.coop import TeamResult, coop_scores
from src.minigames.disk_shooter import DISK_SHOOTER_INFO, DiskShooterMinigame
from src.minigames.firefighters import FIREFIGHTERS_INFO, FirefightersMinigame
from src.minigames.fishing import FISHING_INFO, FishingMinigame
from src.minigames.football import FOOTBALL_INFO, FootballMinigame
from src.minigames.hot_potato import HOT_POTATO_INFO, HotPotatoMinigame
from src.minigames.king_of_the_hill import KING_OF_THE_HILL_INFO, KingOfTheHillMinigame
from src.minigames.manager import MinigameManager
from src.minigames.memory_race import MEMORY_RACE_INFO, MemoryRaceMinigame
from src.minigames.moving_day import MOVING_DAY_INFO, MovingDayMinigame
from src.minigames.paint_floor import PAINT_FLOOR_INFO, PaintFloorMinigame
from src.minigames.reflexes import REFLEXES_INFO, ReflexesMinigame
from src.minigames.sinking_floor import SINKING_FLOOR_INFO, SinkingFloorMinigame
from src.minigames.snakes import SNAKES_INFO, SnakesMinigame
from src.minigames.sumo import SUMO_INFO, SumoMinigame
from src.minigames.tank_battle import TANK_BATTLE_INFO, TankBattleMinigame
from src.minigames.treadmill_dash import TREADMILL_DASH_INFO, TreadmillDashMinigame

__all__ = [
    "BaseMinigame",
    "MinigameManager",
    "BombDodgeMinigame",
    "BOMB_DODGE_INFO",
    "DiskShooterMinigame",
    "DISK_SHOOTER_INFO",
    "TreadmillDashMinigame",
    "TREADMILL_DASH_INFO",
    "FootballMinigame",
    "FOOTBALL_INFO",
    "TankBattleMinigame",
    "TANK_BATTLE_INFO",
    "SinkingFloorMinigame",
    "SINKING_FLOOR_INFO",
    "PaintFloorMinigame",
    "PAINT_FLOOR_INFO",
    "HotPotatoMinigame",
    "HOT_POTATO_INFO",
    "SumoMinigame",
    "SUMO_INFO",
    "ReflexesMinigame",
    "REFLEXES_INFO",
    "SnakesMinigame",
    "SNAKES_INFO",
    "CatcherMinigame",
    "CATCHER_INFO",
    "MemoryRaceMinigame",
    "MEMORY_RACE_INFO",
    "KingOfTheHillMinigame",
    "KING_OF_THE_HILL_INFO",
    "FishingMinigame",
    "FISHING_INFO",
    "TeamResult",
    "coop_scores",
    "MovingDayMinigame",
    "MOVING_DAY_INFO",
    "FirefightersMinigame",
    "FIREFIGHTERS_INFO",
]


