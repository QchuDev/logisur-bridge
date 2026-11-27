# 04 · Persistencia

Guarda y lee en SQLite (`data/logisur.db`, excluida de git). No tiene reglas de negocio. Cada operación abre y cierra su propia conexión, para evitar problemas entre hilos.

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
| `occurred_at` | Fecha y hora. |
| `note_number` | Remito afectado; vacío en `BATCH_FINISHED`. |
| `type` | Tipo de evento (ver [02-dominio.md](02-dominio.md)). |
| `detail` | JSON con la información del evento. |

Tiene índices por `batch_id` y por `note_number`.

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
| `add(batch_id, type, note_number, detail)` | Agrega un evento. |
| `list_by_batch(batch_id)` | Los eventos del lote, en orden. |
| `counts(batch_id)` | Cantidad de eventos por tipo, sin contar `BATCH_FINISHED`. Se calcula siempre, nunca se guarda. |
| `exists(batch_id)` | Si el lote tiene algún evento. |
| `is_finished(batch_id)` | Si el lote ya tiene su `BATCH_FINISHED`. |

## Limitaciones conocidas
- Actualizar `delivery_notes` y agregar el evento son dos operaciones separadas, no una transacción. Si el proceso se corta entre las dos, pueden quedar desalineadas.
- `attempts` y `last_error` se podrían calcular a partir de los eventos. Hoy conviven.
- Si cambia la estructura de una tabla, hay que borrar la base: no hay migraciones.
