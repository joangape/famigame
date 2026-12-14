# TASK-023: Minijuego Carrera de Memoria

- **Status**: IN_PROGRESS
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

### Detalles acordados al implementar
- La primera ronda tiene 1 elemento. Cada elemento se enseña 0,6 s, con 0,25 s de hueco, tras 1,5 s de aviso.
- Para repetir hay 3 s + 1 s por elemento. No llegar a tiempo elimina igual que fallar. Lo pulsado mientras se enseña la secuencia se ignora.
- Solo cuenta salir del centro: deslizar el dedo de una flecha a otra no es otra pulsación (las instrucciones piden levantar el dedo).
- Tras una pausa mientras se enseña o se repite, la misma secuencia se enseña otra vez y quien no la había terminado empieza de nuevo. Quien ya la completó o falló se queda así.
- La ronda sigue hasta que todos los vivos la completan, fallan o se acaba el tiempo, aunque solo quede uno: si tampoco la completa, empata con los que han fallado en ella.
- Tope de 20 rondas; los supervivientes empatan.
- Quien se desconecta queda eliminado y por detrás de quienes fallan en esa misma ronda. Jugando solo, la partida sigue hasta fallar.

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
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
