# TASK-019: Minijuego Sumo en la Plataforma

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Los jugadores se empujan dentro de un ring circular. Quien sale del ring queda eliminado.

## Mecánica
- Ring circular en el centro de la pantalla. Movimiento con inercia (aceleración y frenado, como en el fútbol).
- Choques con masa y rebote: quien va más rápido empuja más.
- [A] **embestida**: impulso fuerte hacia la última dirección, 1,5 s de recarga.
- [B] **plantarse**: durante 0,8 s la masa se triplica y no se puede mover (2,5 s de recarga), para aguantar una embestida.
- A partir de los 30 s el ring encoge poco a poco.

## Implementación
- Reutilizar el modelo de física del fútbol (`PLAYER_ACCEL`, frenado exponencial, impulso con restitución) con masa variable por jugador.
- Eliminación cuando el centro del jugador sale del radio actual del ring; animación de caída hacia fuera.
- Subpasos de 1/240 s para que las embestidas no atraviesen a otro jugador.
- Dibujo: ring con borde de advertencia que parpadea al encoger y estela en la embestida.
- Móvil: `bump` en cada choque (con la misma limitación de frecuencia que Bomb Dodge) y vibración larga al caer.

## Fin y puntuación
- Último dentro del ring.
- Puntos por orden de eliminación: 100, 60, 40 y 20.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/sumo.py`, con `SUMO_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_sumo.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
