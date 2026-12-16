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

## Procedimiento y herramientas
- Skill para agentes: [.agents/skills/fps-optimization/SKILL.md](../../.agents/skills/fps-optimization/SKILL.md). Un objetivo por vez: una pantalla genérica o un minijuego.
- Banco de pruebas: `tools/perf/bench.py` (mide update, render y flip con jugadores simulados, perfila y compara capturas al píxel) y `tools/perf/run_on_pi.sh` (lo mismo en la Pi).
- Coste medido de cada operación de pygame en la Pi: [references/hotspots.md](../../.agents/skills/fps-optimization/references/hotspots.md).

## Resultados por objetivo (Pi 3B+, 1280×720, 4 jugadores, `bench.py` por defecto)
| Objetivo | Fecha | FPS antes → después | total p95 ms antes → después | Cambios | Pendiente de decidir |
|---|---|---|---|---|---|
| lobby | 2026-12-16 | 22,6 → 47,0 (4 jugadores); 26,0 → 46,3 (0), 19,9 → 44,9 (8), 17,9 → 46,7 (12) | 46,2 → 22,4 | Escena estática en caché (fondo, paneles, tarjetas, botón no seleccionado); solo se redibuja el botón que late. Imagen idéntica al píxel (36 pruebas de equivalencia) | Pantalla persistente sin copia completa (→ 60 FPS, toca `screen_manager.py`); resolución interna menor |
| select | 2026-12-17 | 17,5 → 49,1 (4 jugadores); 17,9 → 47,5 (0), 16,7 → 47,5 (8) | 61,1 → 21,3 | Pantalla entera en caché (clave: tamaño, juegos, jugados, cursor, jugadores, parpadeo); imagen idéntica al píxel (34 pruebas de equivalencia) | Pantalla persistente sin copia completa (→ 60 FPS); resolución interna menor |
| game:sumo | 2026-12-17 | 21,5 → 37,2 (4 jugadores, 300 fotogramas); 23,4 → 39,5 (2), 17,9 → 30,1 (8); partida larga (1500 fotogramas) 21,4 → 37,0; ring encogiendo (jugadores quietos, 3300 fotogramas) 21,5 → 38,2 | 49,7 → 28,8 (larga: 50,0 → 29,4; ring encogiendo: 48,0 → 28,6; 8 jugadores: 63,6 → 39,1) | Fondo de puntos y ring en una capa (se rehace solo al cambiar el tamaño, el radio o el parpadeo del borde; el parpadeo repinta solo las franjas y al encoger se restaura solo la caja del ring viejo); luchadores (con su base si están plantados y la placa del nombre), tarjetas del marcador (medidores en recarga dibujados a mano encima) y carteles laterales como sprites por estado, que se dibujan a mano si asoman de la pantalla (pygame recorta distinto las primitivas). Imagen idéntica al píxel (32 pruebas de equivalencia, claves probadas por mutación; los supervivientes son equivalentes). Primer fotograma ~130-150 ms (antes ~107) | Con 8 jugadores el `update` (5,5 ms, p95 11 ms: colisiones por pares con tres pasadas) es el mayor coste controlable; pantalla persistente sin copia completa (la copia de la capa cuesta ~7 ms); resolución interna menor |
| game:sinking_floor | 2026-12-17 | 14,1 → 34,4 (4 jugadores, 300 fotogramas); 13,8 → 38,2 (2), 12,6 → 30,9 (8) | 78,4 → 32,2 | Fondo y marco en caché; suelo con las 144 baldosas intactas en una capa (se recortan las caídas y solo se redibujan las que se agrietan o caen); tarjetas del HUD y avisos como sprites. Imagen idéntica al píxel (26 pruebas de equivalencia, claves probadas por mutación). Sprite por jugador probado y descartado (más lento) | Pantalla persistente sin copia completa (la copia del suelo cuesta ~7 ms); resolución interna menor |
| game:firefighters | 2026-12-17 | 16,6 → 32,0 (4 jugadores, 300 fotogramas); 17,7 → 35,3 (2), 15,0 → 27,1 (8) | 63,2 → 33,1 | Humo en una capa pequeña por grupo de partículas que se tocan (antes una capa de pantalla completa con alfa por fotograma: -19 ms); celdas quemadas, ardiendo o mojadas en una copia persistente de la casa que solo repinta las celdas que cambian; tarjetas del marcador y mascotas en espera como sprites y textos en caché. Imagen idéntica al píxel (53 pruebas de equivalencia, claves probadas por mutación). Partida completa (8000 fotogramas, 1 reinicio): 13,0 → 21,6 FPS, el fotograma de reinicio cuesta ~175-210 ms (antes ~215) | Con mucho fuego el dibujo crece ~0,7 ms por celda ardiendo (llamas con 9 polígonos por celda; con 55 celdas, render ~50 ms) y no tiene caché exacta posible (parpadeo continuo); pantalla persistente sin copia completa (la copia de la casa cuesta ~7 ms); resolución interna menor |
| game:tank_battle | 2026-12-17 | 20,1 → 38,5 (4 jugadores, 300 fotogramas); 41,7 (2), 31,0 (8); partida larga (1500 fotogramas) 19,8 → 38,4 | 51,9 → 26,8 | Fondo de puntos, arena y paredes en una capa que solo se rehace si cambian el tamaño o el mapa; tarjetas del marcador (marco, avatar, nombre y vida) y avatares de los tanques como sprites por estado. Imagen idéntica al píxel (24 pruebas de equivalencia, claves probadas por mutación). Primer fotograma ~120 ms (construir la capa y las fuentes). Probada y descartada una optimización de las colisiones en `update` (-0,3 ms con 4 jugadores, -0,7 con 8: por debajo del umbral) | Con 8 jugadores el `update` (~7,4 ms) pasa a ser el mayor coste controlable; pantalla persistente sin copia completa (la copia de la capa cuesta ~7 ms); resolución interna menor |
| game:bomb_dodge | 2026-12-17 | 20,4 → 39,0 (4 jugadores, 300 fotogramas); 22,7 → 41,4 (2), 16,2 → 34,8 (8); partida larga (1500 fotogramas) 20,1 → 38,0 | 51,1 → 27,4 (larga: 51,9 → 28,5) | Fondo de puntos y arena (con su cuadrícula) en una capa; con screen shake se copian solo el fondo que la arena no tapa, la arena opaca por trozos y las cuatro esquinas con color transparente (con shake antes costaba +7 ms: p95 de la partida larga 33,1 → 28,5); temporizador, tarjetas del marcador (el medidor de dash en recarga se dibuja a mano encima), avatares, placas de nombre, jugador eliminado y silueta de invulnerabilidad como sprites por estado. Imagen idéntica al píxel (29 pruebas de equivalencia, claves probadas por mutación; por debajo de escala 0,5 se dibuja todo a mano). Fotograma máx 35 ms (antes 60), sin saltos de construcción apreciables. Sombras y ondas de bomba (superficie con alfa por fotograma) no se tocan: <1 ms | Pantalla persistente sin copia completa (la copia de la capa cuesta ~7 ms); resolución interna menor |
| game:treadmill_dash | 2026-12-17 | 20,9 → 39,0 (4 jugadores, 300 fotogramas); 25,8 → 41,7 (2), 18,6 → 36,6 (8); partida larga (1500 fotogramas) 20,5 → 37,5 | 49,5 → 27,3 (larga: 51,3 → 28,6; 2 jugadores: 40,3 → 25,3; 8 jugadores: 58,6 → 31,0) | Fondo de puntos, tarjetas de los carriles y meta ajedrezada en una capa (se rehace solo al cambiar el tamaño o quién sigue conectado); la cinta como tira (relleno, franjas y borde) con una copia por posición de las franjas (~60 a 1280 de ancho, compartidas por los carriles); avatares recortados a mano (sin `get_bounding_rect`) como sprites por color, forma, tamaño, parpadeo y agachado; placa del porcentaje (la última por jugador) y temporizador como sprites. Imagen idéntica al píxel (59 pruebas de equivalencia, claves probadas por mutación; los supervivientes son equivalentes). Por debajo de escala 0,25 se dibuja todo a mano (el orden de dibujo entre carriles importa). Fotograma de reinicio ~100 ms (igual que antes). Probados y descartados por poco ahorro (<1 ms): vigas y cajas como sprites, calcular las franjas una vez por fotograma | Pantalla persistente sin copia completa (la copia de la capa cuesta ~7 ms, más de la mitad del render restante); resolución interna menor |
| game:king_of_the_hill | 2026-12-17 | 21,1 → 37,1 (4 jugadores, 300 fotogramas); 23,2 → 39,7 (2), 16,7 → 29,4 (8); partida larga (1500 fotogramas) 21,0 → 36,9 | 49,4 → 28,1 (larga: 49,4 → 28,1; 2 jugadores: 44,6 → 26,0; 8 jugadores: 63,0 → 35,8) | Fondo de puntos y arena (lo primero que se dibuja) en una sola capa que se rehace solo al cambiar el tamaño; tarjetas del marcador (sin la barra) como sprite por jugador (cambia con los puntos, el parpadeo y la conexión); carteles (cronómetro, meta, botón, zona) como sprites por texto; avatar con su círculo blanco y placa del nombre como sprites. Imagen idéntica al píxel (73 pruebas de equivalencia: partidas enteras, tamaños, 1 a 8 jugadores; claves probadas por mutación, los supervivientes son equivalentes o comprobaciones defensivas). La estrella y la gota calculan vértices decimales que pygame trunca según la posición cuando el radio es múltiplo de 25: esos tamaños se dibujan a mano. Fotograma de la primera vez ~170 ms. Probados y descartados: disco y aros de la zona como un solo sprite (-0,5 ms), saltarse en las colisiones los pares lejanos (la actualización baja 1 ms pero el total no cambia con 4 jugadores y empeora el p95 con 8) | Pantalla persistente sin copia completa (la copia de la capa cuesta ~7 ms, dos tercios del render restante); con 8 jugadores la actualización (9 ms: colisiones O(n²) en 4 subpasos de 1/240 s) deja el p95 en 35,8 ms; resolución interna menor |

## Qué se sabe de la causa
- Casi todo el tiempo está dentro de funciones de pygame escritas en C. El código Python en sí pesa poco, así que reescribir partes en Rust o C no resolvería el problema.
- El límite parece ser cuántos píxeles toca la CPU en cada fotograma y el ancho de banda de memoria de la Pi 3, más la subida de cada fotograma a la GPU.
- Medido con `bench.py` (2026-12-16): en cada fotograma el lobby gasta ~32 ms en dibujar y ~12,4 ms en `flip`, que es fijo. Una pasada opaca a pantalla completa cuesta ~4 ms y una con transparencia 16-26 ms.
- Las cifras de «60 FPS estables» de `harness/adr/0002-host-screen-manager-and-transitions.md` no se cumplen con este modo de vídeo.

## Ideas (por medir antes de elegir)
- [x] Herramienta para medir cada pantalla y minijuego con jugadores simulados (`tools/perf/bench.py`).
- [ ] Medir todos los objetivos en la Pi (`run_on_pi.sh <host> run all --fullscreen`) y perfilar el más lento.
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
