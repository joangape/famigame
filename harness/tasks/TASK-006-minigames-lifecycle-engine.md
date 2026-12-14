# TASK-006: Motor y Ciclo de Vida de Minijuegos

- **Status**: DONE
- **Priority**: P1
- **Epic**: EPIC-05

## Descripción
Definir la arquitectura de plugins/módulos para minijuegos y crear el primer minijuego funcional de prueba ("Bomb Dodge") integrado con `HostScreenManager` y el sistema de mandos móviles.

## Requisitos y Criterios de Aceptación
1. **Contrato de Ciclo de Vida (`BaseMinigame` en `src/minigames/base.py`)**:
   - [x] Clase base abstracta con métodos estandarizados: `init`, `handle_input`, `update`, `render`, `is_finished` y `get_scores`.
   - [x] Tipado estricto con `MinigameInfo`, `Player` y `PlayerScore`.

2. **Gestor de Minijuegos y Torneos (`MinigameManager` en `src/minigames/manager.py`)**:
   - [x] Registro desacoplado de minijuegos y metadatos (`register`, `get_registered`, `get_info`).
   - [x] Sistema de rotación secuencial circular (`get_next_minigame`, `advance_rotation`).
   - [x] Factoría de instancias de juego (`create_game`).
   - [x] Acumulador persistente de puntuaciones a través de múltiples rondas (`record_round_scores`, `get_cumulative_standings`, `reset_scores`).

3. **Integración con HostScreenManager (`src/screen_manager.py`)**:
   - [x] Inicialización del minijuego activo al finalizar la cuenta atrás (`COUNTDOWN`).
   - [x] Bucle de actualización en `ScreenState.GAME` con paso temporal protegido (`dt = min(now - last, 0.05)`).
   - [x] Delegación de entrada de mandos (`handle_input`) y renderizado a la superficie destino.
   - [x] Detección automática de fin de partida (`is_finished()`), registro de puntuaciones y transición automática a `RESULTS`.
   - [x] Avance al siguiente minijuego o a la pantalla de podio final (`PODIUM`).

4. **Minijuego "Bomb Dodge" (Esquiva la Bomba) (`src/minigames/bomb_dodge.py`)**:
   - [x] Arena neobrutalista delimitada y responsive adaptada con `get_scale_factor` (720p y 1080p).
   - [x] Control continuo de movimiento con D-pad y mecánica de impulso (*dash*) con botón [A] (cooldown de 1.5s y medidor visual en HUD).
   - [x] Vibración y sonido en el móvil del jugador que pierde una vida.
   - [x] Colisión entre jugadores vivos: no se superponen ni se empujan; suena un aviso en los dos móviles.
   - [x] 3 vidas/corazones por jugador con tiempo de ronda de 45 segundos y frecuencia creciente de bombas.
   - [x] Sistema de advertencia (*telegraphing*) con sombras circulares crecientes en el suelo antes del impacto.
   - [x] Detonaciones con área de daño, ventana de invulnerabilidad de 1.5s con parpadeo del avatar, sacudida de pantalla (*screen shake*) y efectos sonoros (`hit`, `explosion`, `jump`) vía `SoundEngine`.
   - [x] Puntuación escalonada según supervivencia y corazones restantes (100, 60, 40, 20 pts + bonus por vida).
   - [x] Tolerancia a desconexiones de jugadores a mitad de partida y resolución limpia de eliminaciones simultáneas (empate).

5. **Pruebas y Verificación**:
   - [x] Suite de pruebas exhaustiva en `tests/test_minigames.py` (37 tests unitarios y de integración).
   - [x] 110 tests pasando en la suite completa del proyecto sin regresiones.
