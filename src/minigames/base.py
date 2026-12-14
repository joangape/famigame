from __future__ import annotations

import abc
import pygame

import src.host_ui  # Resolves circular dependency between host_ui and screens
from src.audio import SoundEngine, get_sound_engine
from src.minigames.coop import TeamResult
from src.screens import MinigameInfo, PlayerScore
from src.state import Player


class BaseMinigame(abc.ABC):
    """
    Contrato base abstracto para todos los minijuegos de Famigame.
    Define el ciclo de vida estándar: inicialización, manejo de entradas,
    actualización de física/lógica, renderizado y cálculo de puntuaciones.
    """

    def __init__(
        self,
        info: MinigameInfo,
        players: list[Player],
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> None:
        self.info: MinigameInfo = info
        self.players: list[Player] = list(players)
        self.screen_size: tuple[int, int] = screen_size
        self.sound_engine: SoundEngine = (
            sound_engine if sound_engine is not None else get_sound_engine()
        )
        self.init(self.players, self.screen_size)

    @abc.abstractmethod
    def init(self, players: list[Player], screen_size: tuple[int, int]) -> None:
        """Inicializa o reinicia el estado del minijuego, entidades y arena."""
        pass

    @abc.abstractmethod
    def handle_input(
        self,
        player: Player,
        action: str,
        direction: str | None = None,
        button: str | None = None,
    ) -> bool:
        """
        Procesa un evento de entrada para un jugador específico.
        action: "direction", "button_down" o "button_up".
        Retorna True si el evento fue procesado con éxito.
        """
        pass

    def on_pause(self) -> None:
        """El juego entra en pausa. Las entradas pueden seguir llegando."""

    def on_resume(self) -> None:
        """El juego sale de la pausa."""

    def drain_haptics(self) -> list[tuple[str, list[int]]]:
        """
        Entrega y vacía las vibraciones pendientes como pares (player_id, patrón en ms).
        Los minijuegos sin vibración propia no necesitan sobrescribirlo.
        """
        return []

    def drain_sounds(self) -> list[tuple[str, str]]:
        """
        Entrega y vacía los sonidos de mando pendientes como pares (player_id, nombre).
        Los minijuegos sin sonidos en el móvil no necesitan sobrescribirlo.
        """
        return []

    def get_team_result(self) -> TeamResult | None:
        """
        Resultado de equipo de un minijuego cooperativo, para el cartel de la
        pantalla de resultados. Los juegos competitivos devuelven None.
        """
        return None

    @abc.abstractmethod
    def update(self, dt: float) -> None:
        """
        Avanza la simulación física, cronómetros y lógica de colisión por un paso dt.
        """
        pass

    @abc.abstractmethod
    def render(self, screen: pygame.Surface, players: list[Player], now: float) -> None:
        """
        Dibuja los elementos del minijuego, arena, entidades y HUD en la superficie dada.
        """
        pass

    @abc.abstractmethod
    def is_finished(self) -> bool:
        """
        Determina si la partida ha concluido (por tiempo límite o condición de victoria/eliminación).
        """
        pass

    @abc.abstractmethod
    def get_scores(self) -> list[PlayerScore]:
        """
        Calcula y devuelve las puntuaciones y puestos clasificados de la ronda para todos los jugadores.
        """
        pass
