# TASK-015: Minijuego Pelea de Tanques

- **Status**: DONE
- **Priority**: P1
- **Epic**: EPIC-05

## Descripción
Todos contra todos con tanques en un mapa con paredes generado en cada partida. Gana el último tanque en pie.

## Reglas
- **Conducción**: arriba avanza, abajo retrocede, izquierda/derecha giran sobre sí mismo. El mando envía una dirección a la vez, así que no se avanza y gira a la vez.
- **[A] disparo**: rápido, 1 de daño, 5 por segundo mientras se mantiene pulsado.
- **[B] misil**: lento, 4 de daño, uno cada 2 s (si se mantiene, dispara al recargar).
- **Vida**: 10 puntos. A 0 el tanque queda destruido.
- **Mapa**: paredes rectas del grosor de un tanque que cubren entre el 5 % y el 15 % del mapa. Paran los disparos y no se dañan. Entre paredes, y con el borde, quedan siempre dos celdas libres, así que nadie queda encerrado.
- **Salida**: los tanques empiezan lo más separados posible, mirando al centro.
- **Puntos de torneo**: por orden de eliminación, 100, 60, 40 y 20. Caer a la vez empata. Desconectarse cuenta como eliminación.

## Criterios de Aceptación
- [x] Clase `TankBattleMinigame` implementando `BaseMinigame`.
- [x] Controles de tanque y dos armas con sus cadencias.
- [x] Mapa aleatorio en cada partida con cobertura y conectividad garantizadas.
- [x] Colisiones con paredes, bordes y otros tanques; los disparos no dañan a quien los lanza.
- [x] Barra de vida sobre cada tanque y marcador con la vida de todos.
- [x] Vibración y sonido en el móvil al recibir un impacto y al ser destruido.
- [x] Pruebas en `tests/test_minigame_tank_battle.py`.

## Verificación
- Probado en móviles reales.
