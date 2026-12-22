# EPIC-07: Minijuegos Cooperativos

- **Status**: IN_PROGRESS
- **Priority**: P2

## Descripción
Juegos en los que todos los jugadores forman un solo equipo contra el juego. Ganan o pierden juntos, y tienen que hablar y coordinarse para conseguirlo.

## Puntuación cooperativa (común a todas las tareas)
El torneo es individual, así que un juego cooperativo reparte los puntos así:
- **Base de equipo**, igual para todos: 50 si se cumple el objetivo, más 10 por estrella (de 0 a 3, según lo bien que se haya hecho). Si no se cumple, 20 × la fracción del objetivo conseguida (entre 0 y 20).
- **Extra individual** según lo que haya aportado cada uno (lo define cada juego): 20, 15 y 10 a los tres primeros y 5 al resto. Quien no ha aportado nada recibe 0 de extra.
- Quien se desconecta recibe 0.
- El `rank` de `PlayerScore` sale del total de la ronda, como en los demás juegos.

## Infraestructura común
La primera tarea que se haga la crea y las demás la reutilizan:
- `src/minigames/coop.py` con:
  - `TeamResult` (dataclass): `success: bool`, `stars: int` (0-3), `progress: float` (0-1), `headline: str` (por ejemplo «¡Mudanza completada!») y `details: list[str]` (líneas cortas como «Golpes: 2»).
  - `coop_scores(players, result, contributions, disconnected)` → `list[PlayerScore]`, que aplica las reglas de arriba.
- `BaseMinigame.get_team_result() -> TeamResult | None` (devuelve `None` por defecto). El `ResultsRenderer` pinta, si existe, un cartel encima de la clasificación con el titular, las estrellas y los detalles.
- `MinigameInfo` puede marcar `cooperative=True`. La selección de juego muestra una etiqueta «COOP» en la tarjeta.
- Pruebas en `tests/test_coop.py`.

## Tareas del Epic

- [ ] **[TASK-026: La Mudanza](../tasks/TASK-026-minigame-moving-day.md)** (IN_PROGRESS): Entre todos hay que llevar un sofá por pasillos estrechos hasta el camión. Solo avanza si empujáis hacia el mismo lado.
- [ ] **[TASK-027: Bomberos](../tasks/TASK-027-minigame-firefighters.md)** (IN_PROGRESS): El fuego se extiende por una casa. Hay que apagarlo con una cadena de cubos y sacar a las mascotas atrapadas.
- [ ] **[TASK-035: Minijuego cooperativo Construir la casa](../tasks/TASK-035-minigame-build-house.md)** (TODO): Minijuego cooperativo Construir la casa.
