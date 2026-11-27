# 04 · Persistencia

Guarda y lee en SQLite (`data/logisur.db`, excluida de git). No tiene reglas de negocio. Cada operación abre su propia conexión y la cierra al terminar, para evitar problemas entre hilos.

## Tablas

### `delivery_notes`: el estado actual de cada remito válido
| Columna | Contenido |
| --- | --- |
| `note_number` | Clave primaria. Garantiza que no se duplique. |
| `payload` | El remito validado, en JSON. |
| `status` | `PENDING` (por defecto), `SENT` o `REJECTED`. |
| `tracking_id` | El que devolvió Expreso. |
| `attempts` | Cuántas veces se intentó enviar. |
| `last_error` | Último motivo de fallo o rechazo. |
| `created_at`, `updated_at` | Fechas. |

### `events`: el registro de lo que pasó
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

## `DeliveryNoteRepository`
Archivo: `app/repositories/delivery_note_repository.py`.

| Método | Qué hace |
| --- | --- |
| `add(note)` | Guarda el remito como `PENDING`. Devuelve `False` si el número ya existía y no lo modifica. |
| `count()` | Cantidad de remitos guardados. |
| `get_pending()` | Remitos `PENDING`, en orden de carga. |
| `get_sent()` | `(note_number, tracking_id)` de los remitos `SENT`, en orden de carga. |
| `mark_sent(number, tracking_id)` | Pasa a `SENT` y guarda el `tracking_id`. |
| `mark_rejected(number, error)` | Pasa a `REJECTED` con el motivo. |
| `mark_failed(number, error)` | Sigue `PENDING`; guarda el motivo. |

Cada `mark_*` suma 1 a `attempts` y actualiza `updated_at`.

## `EventRepository`
Archivo: `app/repositories/event_repository.py`.

| Método | Qué hace |
| --- | --- |
| `add_many(batch_id, events)` | Registra una lista de `NewEvent` en **una sola transacción**: entran todos o ninguno. Todos comparten la misma hora. |
| `add(batch_id, type, note_number, detail, tracking_id, shipment_status)` | Registra un evento sin comprobar su forma. Es el método anterior, que usan los servicios actuales; se elimina cuando los remitos se envíen directo. |
| `list_by_batch(batch_id)` | Los `Event` del lote, en orden, con todas sus columnas. |
| `counts(batch_id)` | Cantidad de eventos por tipo, sin contar `BATCH_FINISHED`. Se calcula siempre, nunca se guarda. |
| `exists(batch_id)` | Si el lote tiene algún evento. |
| `is_finished(batch_id)` | Si el lote ya tiene su `BATCH_FINISHED`. |

La hora la toma de un reloj que se puede inyectar (`clock`), para poder probarla. Cada operación abre una conexión, la usa en una transacción y la cierra: si el bloque falla, se revierte.

## Limitaciones conocidas
- Mientras exista `delivery_notes`, actualizar el remito y agregar el evento son dos operaciones separadas, no una transacción. Si el proceso se corta entre las dos, pueden quedar desalineadas.
- `attempts` y `last_error` se podrían calcular a partir de los eventos. Hoy conviven.
- No hay migraciones. Si la tabla `events` tiene la estructura anterior (sin `tracking_id` ni `shipment_status`), el repositorio no arranca y avisa que hay que borrar el archivo de la base (`data/logisur.db`).
