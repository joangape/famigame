# TASK-028: Rendimiento en Raspberry Pi 3B+

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-08

## Descripción
En la Raspberry Pi 3B+ (KMS/DRM, `SDL_RENDER_DRIVER=opengles2`) el juego va a pocos FPS. Se decidió (2026-12-15) dejarlo así por ahora y mirarlo más adelante.

## Mediciones (2026-12-15, lobby, 60 FPS pedidos)
| Configuración | FPS |
|---|---|
| 1280×720 | ~18 (20 con el fondo en caché) |
| 1280×720 con `pygame.SCALED` | ~17 |
| 960×540 con `pygame.SCALED` | ~23 |
| Relleno de pantalla completa a 1080p | ~20 |

Reparto por fotograma a 720p (~50 ms): `display.flip` ~13 ms, `draw.rect` ~11 ms (26 llamadas), `blit` ~10 ms, renderizado de texto ~5 ms. **No se ha medido ningún minijuego**: el sumo, que es el único que se ha jugado en la Pi, se sintió lento.

## Qué se sabe de la causa
- Casi todo el tiempo está dentro de funciones de pygame escritas en C. El código Python en sí pesa poco, así que reescribir partes en Rust o C no resolvería el problema.
- El límite parece ser cuántos píxeles toca la CPU en cada fotograma y el ancho de banda de memoria de la Pi 3, más la subida de cada fotograma a la GPU.
- Las cifras de «60 FPS estables» de `harness/adr/0002-host-screen-manager-and-transitions.md` no se cumplen con este modo de vídeo.

## Ideas (por medir antes de elegir)
- [ ] Medir los FPS en cada minijuego con jugadores reales o simulados, y perfilar el más lento.
- [ ] Guardar en caché lo estático: tarjetas, paneles y texto que no cambia (el fondo de puntos ya está en caché).
- [ ] Repintar solo las zonas que cambian (*dirty rects*) en el lobby y en los menús.
- [ ] Dibujar a una resolución interna menor (960×540) y escalar con la GPU.
- [ ] Probar superficies de 16 bits o formatos que eviten conversiones al subir a la GPU.
- [ ] Valorar un renderizador por GPU (texturas y *sprites* con `pygame._sdl2.video`) para no dibujar con la CPU.
- [ ] Solo si el perfil lo justifica: pasar a código nativo (Rust o C) la lógica pesada de algún minijuego, como autómatas o colisiones.

## Criterios de Aceptación
- [ ] Tabla de FPS por pantalla y minijuego en la Pi 3B+.
- [ ] Objetivo acordado (por ejemplo, 30 FPS estables en juego) y alcanzado.
- [ ] Documentado en `docs/deploy-rpi.md`.
