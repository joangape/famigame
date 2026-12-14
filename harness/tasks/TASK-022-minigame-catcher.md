# TASK-022: Minijuego Recolector

- **Status**: IN_PROGRESS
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

### Detalles acordados al implementar
- Una sola fila de carriles para cualquier número de jugadores (máximo 300 unidades de ancho cada uno). Posiciones, ancho de cesta (38 %) y velocidad (0,9 carriles/s) son relativos al carril, así la dificultad no cambia con el número de jugadores.
- La cesta solo se mueve mientras se mantiene izquierda o derecha.
- Aturdida, la cesta no se mueve ni recoge nada (ni fruta ni otra bomba).
- La puntuación puede quedar en negativo.
- Reparto aproximado: 68 % fruta, 8 % dorada y 24 % bomba. La separación entre objetos baja de 0,9 s a 0,42 s y la velocidad de salida se duplica. El último objeto llega al suelo antes de los 45 s.
- Quien se desconecta queda el último y sin puntos, salvo que vuelva antes del final. Si solo queda un jugador conectado, la partida termina.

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
- [x] Mecánica y fin de partida descritos arriba.
- [x] Desconexiones a mitad de partida sin errores.
- [x] Pruebas unitarias y render a 720p y 1080p.
- [ ] Probado con móviles reales.
