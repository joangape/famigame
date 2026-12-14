from __future__ import annotations

from src.minigames.base import BaseMinigame
from src.minigames.bomb_dodge import BOMB_DODGE_INFO, BombDodgeMinigame
from src.minigames.disk_shooter import DISK_SHOOTER_INFO, DiskShooterMinigame
from src.minigames.manager import MinigameManager

__all__ = [
    "BaseMinigame",
    "MinigameManager",
    "BombDodgeMinigame",
    "BOMB_DODGE_INFO",
    "DiskShooterMinigame",
    "DISK_SHOOTER_INFO",
]


