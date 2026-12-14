# TASK-024: Minijuego Rey de la Colina

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Aparece una zona en el mapa y suma puntos quien está dentro solo. La zona cambia de sitio cada pocos segundos.

## Mecánica
- Una zona circular aparece en un punto al azar y se mueve a otro cada 8 s, con aviso previo de dónde aparecerá.
- Se suman puntos por segundo solo si hay **un único** jugador dentro; con varios dentro, la zona queda disputada y nadie suma.
- Jugadores con choques y [A] empujón (1,5 s de recarga) para echar a los demás de la zona.

## Implementación
- Reutilizar movimiento, choques y empujón de Sumo/Bomb Dodge.
- Contador de tiempo dentro por jugador; la zona cambia de color al disputarse.
- Marcador en el HUD con barras de puntos.
- Móvil: vibración suave cada segundo que sumas y `bump` al empujar.

## Fin y puntuación
- 60 s o el primero que llega a 20 puntos.
- Puntos de torneo: 100, 60, 40 y 20 por el tiempo acumulado.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/king_of_the_hill.py`, con `KING_OF_THE_HILL_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_king_of_the_hill.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
