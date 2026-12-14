# TASK-017: Minijuego Pintar el Suelo

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Cada jugador pinta las celdas que pisa con su color. Gana quien tiene más superficie pintada al acabar el tiempo.

## Mecánica
- Rejilla fina (p. ej. 32x18 celdas). La celda bajo el jugador pasa a su color, aunque fuera de otro.
- [A] **bomba de pintura** (6 s de recarga): pinta un radio de 3 celdas al instante.
- [B] **sprint** (1,5 s al doble de velocidad, 5 s de recarga) para robar zonas lejanas.
- Contador de porcentaje de cada jugador en el HUD en tiempo real.

## Implementación
- Estado: `owner: list[list[str | None]]` y un contador por jugador que se actualiza al cambiar de dueño una celda (sin recorrer la rejilla cada fotograma).
- Pintar todas las celdas que toca el círculo del jugador, no solo la del centro.
- Dibujo: superficie en caché con el suelo pintado y solo redibujar las celdas cambiadas, para ir fluido en la Raspberry Pi 3.
- Jugadores sin colisión entre ellos (es una carrera de áreas) o con colisión suave, a decidir al probar.
  - Implementado sin colisión; una celda pisada por varios a la vez es del más cercano a su centro.
- Móvil: vibración corta al lanzar la bomba de pintura.

## Fin y puntuación
- 60 s. Clasificación por número de celdas; empate si coinciden.
- Puntos: 100, 60, 40 y 20.
- Quien se desconecta conserva su pintura pero queda último sin puntos.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/paint_floor.py`, con `PAINT_FLOOR_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_paint_floor.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
