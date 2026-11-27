# 04 · Persistencia

Guarda y lee en SQLite (`data/logisur.db`, excluida de git). No tiene reglas de negocio. Cada operación abre su propia conexión, la usa en una transacción y la cierra, para evitar problemas entre hilos.

**La única tabla es `events`.** No se guardan remitos: lo que se necesita saber de cada uno está en sus eventos.

## Tabla `events`
Solo se agregan filas, nunca se modifican.

| Columna | Contenido |
| --- | --- |
| `id` | Número creciente, define el orden. |
| `batch_id` | Lote al que pertenece el evento. |
| `occurred_at` | Fecha y hora en UTC, formato ISO 8601. |
| `type` | Tipo de evento (ver [02-dominio.md](02-dominio.md)). |
| `note_number` | Remito afectado; vacío en `BATCH_FINISHED`. |
| `tracking_id` | El de Expreso, cuando el evento es sobre un envío que Expreso conoce. |
| `shipment_status` | `CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`; solo en `STATUS_CHECKED`. |
| `detail` | JSON con la información del evento; su formato depende del tipo. |

Tiene índices por `batch_id`, `note_number` y `tracking_id`. La base usa el modo `WAL` de SQLite, para que una lectura no bloquee a una escritura.

## `EventRepository`
Archivo: `app/repositories/event_repository.py`.

| Método | Qué hace |
| --- | --- |
| `add_many(batch_id, events)` | Registra una lista de `NewEvent` en **una sola transacción**: entran todos o ninguno. Todos comparten la misma hora. |
| `list_by_batch(batch_id)` | Los `Event` del lote, en orden, con todas sus columnas. |
| `counts(batch_id)` | Cantidad de eventos por tipo, sin contar `BATCH_FINISHED`. Se calcula siempre, nunca se guarda. |
| `exists(batch_id)` | Si el lote tiene algún evento. |
| `is_finished(batch_id)` | Si el lote ya tiene su `BATCH_FINISHED`. |

La hora la toma de un reloj que se puede inyectar (`clock`), para poder probarla.

## Limitaciones conocidas
- No hay migraciones. Si la tabla `events` tiene la estructura anterior (sin `tracking_id` ni `shipment_status`), el repositorio no arranca y avisa que hay que borrar el archivo de la base (`data/logisur.db`).
- SQLite admite una sola escritura a la vez. Para varios procesos escribiendo habría que pasar a otra base.
- La API de prueba de Expreso guarda sus datos en memoria y los pierde al reiniciarse, y esta base no. Los `tracking_id` de eventos viejos pueden apuntar a envíos que esa instancia ya no conoce. Para una demostración limpia, borrar la base (`scripts/run_all.py --fresh`).
