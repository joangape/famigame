# TASK-022: Minijuego Recolector

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-06

## Descripción
Caen frutas y bombas del cielo y cada jugador las recoge con su cesta en su carril.

## Mecánica
- La pantalla se divide en carriles verticales, uno por jugador, con la misma lluvia de objetos en todos para que sea justo.
- La cesta se mueve en horizontal con izquierda/derecha.
- Frutas: +1. Fruta dorada (poco frecuente): +3. Bomba: −2 y la cesta queda aturdida 1 s.
- La lluvia acelera con el tiempo.

## Implementación
- Generar una única secuencia de objetos (tiempo, posición relativa en el carril, tipo) con semilla y repetirla en cada carril.
- Física sencilla: caída con aceleración y comprobación cesta-objeto con rectángulos.
- Con muchos jugadores los carriles son estrechos: con más de 6, usar dos filas o limitar el ancho de la cesta según el carril.
- Móvil: vibración corta al recoger una fruta dorada y `hit` al recoger una bomba.

## Fin y puntuación
- 45 s. Clasificación por puntos recogidos.
- Puntos de torneo: 100, 60, 40 y 20.

## Convenciones comunes
- Subclase de `BaseMinigame` en `src/minigames/catcher.py`, con `CATCHER_INFO` registrado en `HostScreenManager` y exportado en `src/minigames/__init__.py`.
- Unidades lógicas de 1280x720 escaladas al dibujar, `dt` acotado a 0,05 s y subpasos si hay objetos rápidos.
- `threading.RLock` en el estado: las entradas llegan desde el hilo del servidor.
- `disconnect_player`, `drain_haptics` y `drain_sounds` (efectos del móvil: `hit`, `bump`).
- Pruebas en `tests/test_minigame_catcher.py` y render a 720p y 1080p con 8 jugadores.
- Ajustar `tests/test_game_flow.py`, que recorre todos los juegos registrados hasta el podio.

## Criterios de Aceptación
- [ ] Mecánica y fin de partida descritos arriba.
- [ ] Desconexiones a mitad de partida sin errores.
- [ ] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
