# TASK-025: Minijuego Pesca

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Cada jugador lanza el anzuelo y lo recoge en el momento justo para pescar. Los peces grandes dan más puntos.

## Mecánica
- Un muelle por jugador sobre un estanque con peces que nadan a distintas profundidades y velocidades.
- Izquierda/derecha mueven la caña; [A] mantenido carga el lanzamiento (más carga, más profundidad).
- Cuando un pez muerde, aparece una señal: hay que pulsar [A] en menos de 0,5 s para clavar el anzuelo.
- Recoger: pulsar [A] a ritmo mientras una barra de tensión no debe llegar al máximo; [B] suelta sedal para bajar la tensión.
- Peces: pequeño (1), mediano (3), grande (6) y una bota (0).

## Implementación
- Estado por jugador con fases `AIMING`, `CHARGING`, `WAITING`, `BITE`, `REELING`, `CAUGHT`.
- Peces con trayectorias simples (seno en vertical) y probabilidad de morder según la cercanía al anzuelo.
- La ventana de 0,5 s es corta para el Wi-Fi: compensar la latencia como en Reflejos o ampliarla a 0,7 s tras probar.
- Móvil: vibración cuando un pez muerde (la señal principal del juego) y patrón distinto al pescarlo.

## Fin y puntuación
- 90 s. Clasificación por puntos de pesca.
- Puntos de torneo: 100, 60, 40 y 20.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/fishing.py`, con `FISHING_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_fishing.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
