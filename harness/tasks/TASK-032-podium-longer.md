# TASK-032: Mostrar el podio por más tiempo

- **Status**: TODO
- **Priority**: P2
- **Epic**: EPIC-03

## Descripción
El podio se cierra en cuanto el capitán pulsa [A] (`PodiumRenderer.handle_input` en `src/screens.py`), así que puede desaparecer enseguida. Posible solución: ignorar [A] durante unos segundos.

## Criterios de Aceptación
- [ ] El podio se ve como mínimo un tiempo fijo (duración por decidir).
- [ ] Después, el capitán puede volver al lobby con [A].
- [ ] Pruebas del tiempo mínimo.
