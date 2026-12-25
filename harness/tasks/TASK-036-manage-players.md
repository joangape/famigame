# TASK-036: Borrar y renombrar jugadores

- **Status**: IN_PROGRESS
- **Priority**: P2
- **Epic**: EPIC-02

## Descripción
Gestionar desde el mando los jugadores guardados en la Pi. Depende de [TASK-033](TASK-033-remember-players.md).

## Comportamiento
- Se abre tocando el propio nombre (✏️) en el mando.
- Solo en la pantalla de inicio: con el torneo empezado el servidor lo rechaza.
- Renombrar sigue las reglas de nombres de la TASK-033. Corregir una tilde o una mayúscula del propio nombre está permitido.
- El capitán solo puede borrar a quien no esté conectado. Un jugador conectado se borra desde su propio mando.
- Borrarse a uno mismo devuelve a la pantalla de entrada y el móvil olvida el nombre.
- Los borrados piden un segundo toque para confirmar.

### Protocolo
- Peticiones: `rename`, `delete_player` (capitán) y `delete_self`.
- Respuestas: `renamed`, `player_deleted`, `self_deleted`, o `manage_rejected` con un motivo legible por el cliente.
- `watch_players` y `unwatch_players` activan y paran la lista al día.

## Criterios de Aceptación
- [x] El capitán puede borrar jugadores guardados.
- [x] Cada jugador puede renombrarse, respetando que el nombre sea único.
- [x] Cada jugador puede borrarse a sí mismo.
- [x] Pruebas de permisos, persistencia y protocolo.

## Verificación
- [ ] Probado con móviles reales.
