from __future__ import annotations

from src.audio import SoundEngine, get_sound_engine
from src.minigames.base import BaseMinigame
from src.screens import MinigameInfo, PlayerScore
from src.state import Player


class MinigameManager:
    """
    Registro, rotación y tabla de clasificación acumulativa para los minijuegos.
    Administra la lista de clases registradas, el orden de rotación circular,
    la instanciación de partidas activas y la persistencia de puntuaciones de torneo.
    """

    def __init__(self, sound_engine: SoundEngine | None = None) -> None:
        self.sound_engine: SoundEngine = (
            sound_engine if sound_engine is not None else get_sound_engine()
        )
        self._registry: dict[str, tuple[type[BaseMinigame], MinigameInfo]] = {}
        self._rotation: list[str] = []
        self._rotation_index: int = 0
        self._cumulative_scores: dict[str, int] = {}

    def register(self, game_cls: type[BaseMinigame], info: MinigameInfo) -> None:
        """
        Registra una clase de minijuego con su información descriptiva.
        Si ya existía una clase con el mismo info.id, actualiza el registro sin duplicar rotación.
        """
        if not isinstance(game_cls, type) or not issubclass(game_cls, BaseMinigame):
            raise TypeError(
                f"game_cls debe ser una subclase de BaseMinigame, recibido: {game_cls!r}"
            )
        if not isinstance(info, MinigameInfo):
            raise TypeError(
                f"info debe ser una instancia de MinigameInfo, recibido: {info!r}"
            )

        if info.id not in self._rotation:
            self._rotation.append(info.id)
        self._registry[info.id] = (game_cls, info)

    def get_registered(self) -> list[MinigameInfo]:
        """Devuelve la lista de MinigameInfo de todos los minijuegos registrados en orden."""
        return [self._registry[mid][1] for mid in self._rotation if mid in self._registry]

    def get_info(self, minigame_id: str) -> MinigameInfo | None:
        """Devuelve el MinigameInfo correspondiente al ID o None si no está registrado."""
        entry = self._registry.get(minigame_id)
        return entry[1] if entry is not None else None

    def get_next_minigame(self) -> MinigameInfo | None:
        """
        Devuelve el MinigameInfo del minijuego actual en la rotación sin avanzar el índice.
        Retorna None si no hay minijuegos registrados.
        """
        if not self._rotation:
            return None
        idx = self._rotation_index % len(self._rotation)
        minigame_id = self._rotation[idx]
        return self.get_info(minigame_id)

    def advance_rotation(self) -> MinigameInfo | None:
        """
        Avanza el índice de rotación circularmente y devuelve el siguiente MinigameInfo.
        Retorna None si no hay minijuegos registrados.
        """
        if not self._rotation:
            return None
        self._rotation_index = (self._rotation_index + 1) % len(self._rotation)
        return self.get_next_minigame()

    def set_rotation(self, minigame_ids: list[str]) -> None:
        """Configura un orden personalizado de IDs para la rotación."""
        for mid in minigame_ids:
            if mid not in self._registry:
                raise KeyError(f"El minijuego '{mid}' no está registrado.")
        self._rotation = list(minigame_ids)
        self._rotation_index = 0

    def reset_rotation(self) -> None:
        """Reinicia el índice de rotación al inicio."""
        self._rotation_index = 0

    def create_game(
        self,
        minigame_id: str,
        players: list[Player],
        screen_size: tuple[int, int] = (1280, 720),
        sound_engine: SoundEngine | None = None,
    ) -> BaseMinigame:
        """
        Instancia el minijuego solicitado con los jugadores, resolución y motor de sonido indicados.
        Lanza KeyError si el minigame_id no está registrado.
        """
        if minigame_id not in self._registry:
            raise KeyError(f"El minijuego '{minigame_id}' no está registrado.")

        game_cls, info = self._registry[minigame_id]
        engine = sound_engine if sound_engine is not None else self.sound_engine
        return game_cls(
            info=info,
            players=players,
            screen_size=screen_size,
            sound_engine=engine,
        )

    def record_round_scores(
        self, round_scores: list[PlayerScore]
    ) -> list[PlayerScore]:
        """
        Acumula las puntuaciones de la ronda a los totales de cada jugador,
        recalcula las posiciones (rank 1, 2, ... con soporte para empates),
        y devuelve la lista ordenada de mayor a menor total_score.
        """
        for score in round_scores:
            pid = score.player.id
            self._cumulative_scores[pid] = (
                self._cumulative_scores.get(pid, 0) + score.round_score
            )
            score.total_score = self._cumulative_scores[pid]

        sorted_scores = sorted(
            round_scores,
            key=lambda s: (-s.total_score, s.player.number if s.player else 0),
        )

        current_rank = 1
        for i, score in enumerate(sorted_scores):
            if i > 0 and score.total_score < sorted_scores[i - 1].total_score:
                current_rank = i + 1
            score.rank = current_rank

        return sorted_scores

    def get_cumulative_standings(self, players: list[Player]) -> list[PlayerScore]:
        """
        Devuelve la tabla de posiciones acumulada para la lista de jugadores activos,
        ordenada descendentemente por total_score y con los ranks asignados.
        Maneja con elegancia jugadores que abandonaron (omitiéndolos de la lista activa)
        o nuevos jugadores (iniciando con puntuación 0).
        """
        standings: list[PlayerScore] = []
        for p in players:
            total = self._cumulative_scores.get(p.id, 0)
            standings.append(
                PlayerScore(player=p, round_score=0, total_score=total, rank=1)
            )

        sorted_standings = sorted(
            standings,
            key=lambda s: (-s.total_score, s.player.number if s.player else 0),
        )

        current_rank = 1
        for i, score in enumerate(sorted_standings):
            if i > 0 and score.total_score < sorted_standings[i - 1].total_score:
                current_rank = i + 1
            score.rank = current_rank

        return sorted_standings

    def reset_scores(self) -> None:
        """Reinicia las puntuaciones acumuladas de todos los jugadores."""
        self._cumulative_scores.clear()

    def get_player_score(self, player_id: str) -> int:
        """Devuelve la puntuación acumulada de un jugador específico."""
        return self._cumulative_scores.get(player_id, 0)
