# ADR 0004: Arquitectura de Plugins y Ciclo de Vida de Minijuegos

- **Fecha**: 2026-11-02
- **Estado**: ACEPTADO
- **Decisores**: Usuario y Asistente
- **Hardware Objetivo**: Raspberry Pi 3 / 3B / 3B+ (1GB RAM, Broadcom VideoCore IV) y entornos de desarrollo

## Contexto y Problemática

Famigame está concebido como una plataforma de fiesta multijugador local (estilo *Mario Party* / *WarioWare*) en la que múltiples participantes compiten en rondas sucesivas de diversos minijuegos 2D rápidos e independientes. Tras establecer el lobby HDMI (EPIC-03) y el motor de sonido (EPIC-04), se requería diseñar e integrar el núcleo de ejecución de minijuegos (EPIC-05, TASK-006).

### Desafíos Arquitectónicos y Restricciones Técnicas

1. **Desacoplamiento y Extensibilidad**:
   - El sistema de pantallas (`HostScreenManager`) y la gestión de red de jugadores (`LobbyState`) no deben conocer la lógica interna ni los estados específicos de cada minijuego.
   - Añadir nuevos minijuegos (ej. *Disk Shooter*, *Treadmill Dash*) debe ser un proceso no invasivo: crear una nueva clase y registrarla en el gestor, sin modificar la máquina de estados principal.
2. **Física Determinista y Prevención de Tunneling en Raspberry Pi 3**:
   - En hardware de recursos ajustados como la RPi 3, interrupciones del sistema operativo, recolección de basura o retardos momentáneos pueden producir saltos de tiempo considerables entre fotogramas (`dt` > 0.1s - 0.5s).
   - Un `dt` sin acotar aplicado a la integración de velocidad provocaría *tunneling*, donde jugadores o bombas atraviesan colisiones o paredes de la arena instantáneamente.
3. **Tolerancia a Fallos y Partidas Reales**:
   - Durante una partida en vivo, los jugadores pueden sufrir desconexiones repentinas de WebSocket (pérdida de Wi-Fi, cierre del navegador móvil). El juego debe manejar ausencias sin colapsar el ciclo de actualización (`update`) ni el renderizado (`render`).
   - Escenarios de empate o eliminación simultánea en el mismo fotograma (ej. una bomba detona y alcanza a los dos últimos supervivientes a la vez) deben resolverse ordenadamente sin divisiones por cero ni errores de clasificación.
4. **Escalado Vectorial Nítido (720p y 1080p)**:
   - Siguiendo lo definido en el ADR 0002, toda la geometría de la arena, los avatares, las bombas y los indicadores visuales deben renderizarse limpiamente a 1280x720 y 1920x1080 escalando mediante `get_scale_factor(w, h)`.

---

## Opciones Evaluadas

### Opción 1: Lógica Monolítica en `HostScreenManager` y Estado en `LobbyState`

- **Enfoque**: Implementar variables de juego (bombas, vidas, colisiones) directamente en el estado global o dentro de `HostScreenManager.update()`.
- **Desventajas**:
  - Viola el principio de responsabilidad única (*Single Responsibility Principle*).
  - Mezcla el hilo de red asíncrono (`aiohttp`) con la simulación física a 60 FPS.
  - Imposibilita la rotación limpia entre distintos juegos y dificulta enormemente las pruebas unitarias automatizadas.

---

### Opción 2: Arquitectura Modular de Plugins (`BaseMinigame`), Gestor Centralizado (`MinigameManager`) y Paso Temporal Acotado (`dt <= 0.05s`) *(Elegida)*

- **Enfoque**:
  - **Contrato de Ciclo de Vida (`BaseMinigame`)**: Clase abstracta base (`abc.ABC`) que estandariza los métodos:
    - `init(players, screen_size)`: Inicialización de estados de juego por jugador y límites de arena.
    - `handle_input(player, action, direction, button)`: Enrutamiento de eventos D-pad y botones desde mandos móviles.
    - `update(dt)`: Simulación física, temporizadores, generación de peligros y detección de colisiones.
    - `render(screen, players, now)`: Dibujo desacoplado en la superficie de destino.
    - `is_finished() -> bool`: Comprobación de condiciones de fin de partida (supervivencia o tiempo agotado).
    - `get_scores() -> list[PlayerScore]`: Cálculo y ordenación de puntuaciones de la ronda.
  - **Registro y Torneos (`MinigameManager`)**:
    - Catálogo de registro de clases de minijuegos con sus metadatos (`MinigameInfo`).
    - Soporte de rotación ordenada o aleatoria de minijuegos.
    - Acumulador de puntuaciones persistente a lo largo de múltiples rondas para generar marcadores acumulados y podio final.
  - **Paso Temporal Limitado (*Delta Clamping*)**:
    - `HostScreenManager` calcula `dt = min(now - last_update, 0.05)` (50 ms máximo por paso físico), garantizando que ningún pico de latencia del sistema cause saltos espaciales incontrolados.
  - **Primer Minijuego: Bomb Dodge (`BombDodgeMinigame`)**:
    - Arena acotada responsive con neobrutalismo visual.
    - 3 vidas por jugador, tiempo de ronda de 45 segundos con aceleración progresiva de caída de bombas (de 1.6s a 0.4s).
    - Sombras de advertencia (*telegraphing*) que crecen en el suelo antes del impacto de cada bomba.
    - Mecánica de impulso (*dash*) en la dirección actual pulsando el botón [A], con tiempo de recarga (*cooldown*) de 1.5s visible en el HUD.
    - Ondas expansivas, sacudida de pantalla (*screen shake*), marcos de invulnerabilidad parpadeantes (1.5s tras daño) e integración completa de audio (`hit`, `explosion`, `jump`) mediante `SoundEngine`.

---

## Decisión

Se adopta la **Opción 2**:
1. Crear el paquete `src/minigames/` compuesto por:
   - `src/minigames/base.py`: Clase abstracta `BaseMinigame`.
   - `src/minigames/manager.py`: Clase `MinigameManager` para registro, rotación y tabla acumulada.
   - `src/minigames/bomb_dodge.py`: Implementación completa de `BombDodgeMinigame`.
2. Integrar `MinigameManager` en `HostScreenManager`:
   - En `ScreenState.GAME`, invocar `active_game.update(clamped_dt)` y `active_game.render(screen, players, now)`.
   - Al cumplirse `active_game.is_finished()`, registrar automáticamente las puntuaciones en el gestor y transicionar a `ScreenState.RESULTS`.
   - En `ScreenState.RESULTS`, permitir avanzar al siguiente minijuego registrado o al `ScreenState.PODIUM` tras completar la rotación.
3. Establecer el paso temporal máximo `dt = min(dt, 0.05)` en la simulación para proteger la estabilidad física en la Raspberry Pi 3.

---

## Consecuencias

### Positivas

- **Extensibilidad Inmediata**: La adición de futuros minijuegos (ej. *Disk Shooter* TASK-009 y *Treadmill Dash* TASK-010) requiere únicamente implementar la subclase de `BaseMinigame` y registrarla mediante `minigame_manager.register()`.
- **Aislamiento Total**: Errores o anomalías dentro de un minijuego no corrompen el estado del servidor ni de la máquina de pantallas.
- **Robustez en Ejecución Real**:
  - Las desconexiones de jugadores a mitad de partida se tratan automáticamente como eliminación/baja sin generar excepciones en tiempo de ejecución.
  - Los empates simultáneos se gestionan asignando rangos equivalentes y puntuaciones balanceadas.
  - La limitación de `dt` a 50 ms previene cualquier salto cuántico o escape de la arena ante caídas de fotogramas.
- **Testabilidad Exhaustiva**: Pruebas unitarias directas y deterministas de la física, reglas de victoria y cálculo de puntuaciones sin necesidad de levantar servicios de red ni ventanas gráficas reales.

### Trade-offs y Mitigaciones

- **Duplicación Potencial de Lógica de Arena**: Cada minijuego 2D puede necesitar delimitar zonas jugables. Esto se mitiga reutilizando funciones helper centralizadas (`get_scale_factor`, `_draw_shadow_card`, `draw_cute_avatar`) de `src/host_ui.py`.
- **Gestión de Memoria en Efectos Visuales**: Partículas y sacudidas de pantalla deben limpiarse al finalizar el efecto para no degradar el rendimiento a 60 FPS en la Raspberry Pi 3.
