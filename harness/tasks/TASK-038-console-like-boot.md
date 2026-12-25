# TASK-038: Arranque como una consola

- **Status**: DONE
- **Priority**: P2
- **Epic**: EPIC-08

## Descripción
Al encender la Pi no se ven los mensajes de Linux: la pantalla queda en negro hasta una animación con el logo y sonido, que da paso al lobby.

## Criterios de Aceptación
- [x] `deploy/rpi/quiet-boot.sh` oculta los mensajes, el logo y el cursor; se puede repetir y deshacer (`--undo`).
- [x] La instalación de una tarjeta nueva lo aplica al terminar, para que los avisos de la instalación se sigan viendo.
- [x] Animación de arranque en `src/boot_intro.py`, por defecto solo en pantalla completa; se salta con cualquier botón o tecla.
- [x] El juego arranca solo al encender (ya lo hacía `famigame.service`).

## Verificación
- [x] Pruebas automáticas (`tests/test_boot_intro.py`, `tests/test_quiet_boot.py`).
- [x] Probado en la Pi: se ve bien en la TV (2026-12-25).
- [x] El sonido de la animación se oye bien en el ordenador (2026-12-25); en la TV no se ha comprobado.

## Fuera de alcance
- Acortar la espera en negro (la animación empieza algo más de 60 s después de encender; unos 22 s son de NetworkManager) o mostrar un logo durante ella con Plymouth.
