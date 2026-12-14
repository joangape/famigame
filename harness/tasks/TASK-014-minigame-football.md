# TASK-014: Minijuego Partido de Fútbol

- **Status**: DONE
- **Priority**: P1
- **Epic**: EPIC-05

## Descripción
Partido por equipos con una pelota y dos porterías. Los jugadores se mueven con la cruceta, empujan la pelota al chocar con ella y la chutan con [A]. Gana el primer equipo que marque 3 goles.

## Reglas
- **Equipos**: se sortean al azar en cada partida. Con un número impar, un equipo tiene un jugador más (también al azar).
- **Zona de impacto**: un círculo igual para todos alrededor del jugador. [A] chuta con la misma fuerza en dirección jugador → pelota, si la pelota está dentro de la zona.
- **Choques**: los jugadores no se solapan; se empujan con física de masas iguales.
- **Pelota**: rebota en las bandas y en los postes (sin fuera de banda), rueda con rozamiento y se frena sola.
- **Gol**: cuando la pelota cruza entera la línea dentro de la portería. Tras 2 s de celebración se saca desde el centro.
- **Fin**: el primer equipo con 3 goles. Si un equipo se queda sin jugadores conectados, gana el otro.
- **Puntos de torneo**: ganadores 100, perdedores 40; en empate 60. Quien se desconecta, 0.

## Criterios de Aceptación
- [x] Clase `FootballMinigame` implementando `BaseMinigame`.
- [x] Reparto aleatorio de equipos con diferencia máxima de un jugador.
- [x] Física de jugadores (aceleración, velocidad máxima, frenado) y de la pelota (rozamiento, rebotes, subpasos sin atravesar paredes).
- [x] Choques entre jugadores sin solapamiento.
- [x] Zona de impacto circular igual para todos y chut con [A].
- [x] Goles, saque desde el centro y victoria al llegar a 3.
- [x] Vibración en el móvil al chutar y al marcar.
- [x] Pruebas en `tests/test_minigame_football.py`.

## Verificación
- Probado en móviles reales.
