# TASK-023: Minijuego Carrera de Memoria

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
La tele muestra una secuencia de flechas y botones que crece en cada ronda. Hay que repetirla sin fallar.

## Mecánica
- Cada ronda la secuencia crece en un elemento (flechas, A y B). Se muestra en la tele elemento a elemento, con sonido.
- Todos la repiten a la vez desde su móvil. Al fallar un elemento, el jugador queda eliminado.
- Tiempo límite por ronda proporcional a la longitud de la secuencia.

## Implementación
- Estado: secuencia, fase (`SHOWING`, `INPUT`, `RESULT`) y progreso de cada jugador en la ronda actual.
- Las entradas de dirección del mando llegan como cambios de dirección: contar como pulsación cada paso de `none` a una dirección, e ignorar `none`.
- Mostrar el progreso de cada jugador con casillas que se van llenando, sin revelar qué pulsa cada uno.
- Sonido distinto por símbolo al enseñar la secuencia (sintetizado en `src/audio.py`).
- Móvil: vibración al completar la ronda y `hit` al fallar.

## Fin y puntuación
- Cuando queda un jugador o fallan todos en la misma ronda (empate entre ellos).
- Puntos por la ronda alcanzada: 100, 60, 40 y 20.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/memory_race.py`, con `MEMORY_RACE_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_memory_race.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [ ] Mecánica y fin de partida descritos arriba.
- [ ] Desconexiones a mitad de partida sin errores.
- [ ] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
