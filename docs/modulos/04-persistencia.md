# 04 · Persistencia

Guarda y lee en SQLite (`data/logisur.db`, excluida de git; la ruta es `DB_PATH`). No tiene reglas de negocio, salvo la de qué llamada cambia qué envío. Cada operación abre su propia conexión, la usa en una transacción y la cierra, para evitar problemas entre hilos.

Solo se guarda lo que pasa con **Expreso**. Los remitos que nunca llegan a Expreso (de otro transportista, inválidos, repetidos) no se guardan: se informan en la respuesta de `POST /shipments`.

Hay dos tablas, y siempre se escriben juntas, en la misma transacción.

## Tabla `api_log`
Una fila por llamada a Expreso. Solo se agregan filas, nunca se modifican.

| Columna | Contenido |
| --- | --- |
| `id` | Número creciente, define el orden. |
| `batch_id` | Operación (envío o actualización de estados) que hizo la llamada. |
| `operation` | `submit` o `refresh`. |
| `created_at` | Fecha y hora en UTC, formato ISO 8601. |
| `note_number` | Remito de la llamada; vacío en la de provincias. |
| `action` | `provinces`, `create` (crear el envío) o `status` (consultar su estado). |
| `http_status` | Código HTTP de la última respuesta; vacío si no hubo respuesta. |
| `attempts` | Peticiones que se hicieron, reintentos incluidos. |
| `tracking_id` | El de Expreso, cuando la llamada es sobre un envío que Expreso conoce. |
| `request` | JSON que enviamos (el cuerpo de un `create`). |
| `response` | JSON que respondió Expreso, tal cual. |
| `error` | Nuestra lectura de lo que falló, si falló (ver `CallResult` en [05-cliente-expreso.md](05-cliente-expreso.md)). |

Un lote no tiene fila propia: es el conjunto de filas con el mismo `batch_id`. Un lote cortado por una caída no se distingue de uno completo, y un lote sin llamadas a Expreso no deja nada.

## Tabla `shipments`
Una fila por envío que Expreso conoce, con los datos que enviamos y su último estado. El estado lo informa Expreso, así que la tabla se puede reconstruir desde el log.

| Columna | Contenido |
| --- | --- |
| `note_number` | Clave primaria: el `external_ref`. |
| `tracking_id` | El de Expreso (único). |
| `recipient_name`, `city`, `province`, `zip_code` | Del destinatario enviado. |
| `service`, `packages`, `weight_kg`, `declared_value` | De lo enviado; el servicio como lo llama Expreso (`standard` o `express`). |
| `status`, `estimated_delivery`, `checked_at` | Del último estado consultado; vacíos hasta que Expreso responde uno. |
| `created_at`, `updated_at` | UTC. |

## `Store`
Archivo: `app/adapters/sqlite_store.py`. No tiene interfaz propia: los tests usan un SQLite temporal.

| Método | Qué hace |
| --- | --- |
| `record(batch_id, operation, calls)` | Escribe el log de una lista de `Call` y lo que dicen de los envíos, en **una sola transacción**: entran todos o ninguno. Todos comparten la misma hora. |
| `list_shipments(...)` y `count_shipments(...)` | Los envíos que cumplen los filtros (`statuses`, `provinces`, `services`, `q`, `late`, `attention`, `today`), en el orden de `sort` y paginados; y cuántos son en total. Cada fila trae `late`. La búsqueda `q` ignora mayúsculas y acentos con una función SQL (`fold`). |
| `shipment_summary(today)` | Cuántos envíos hay por estado, cuántos atrasados o con atención, y las provincias y servicios que existen. |
| `shipments_to_refresh()` | `(tracking_id, note_number)` de cada envío, del más viejo al más nuevo. |
| `log(...)` y `count_log(...)` | Las llamadas que cumplen los filtros (`batch_id`, `note_number`, `tracking_id`, `http_status`, `action`), paginadas, con `request` y `response` ya decodificados; y cuántas son. |
| `list_operations(limit, offset)` y `count_operations()` | Los lotes del log, del más nuevo al más viejo, con sus llamadas contadas por código HTTP. |
| `list_unsent(limit, offset)` y `count_unsent()` | El último `create` de cada remito que no tiene envío. |

Los nombres de columna de los filtros y del orden están escritos en el SQL (el orden sale de una lista fija, `SHIPMENT_SORT`); lo que llega de afuera siempre va como parámetro.

Un `Call` es una llamada a registrar: su `action`, el `CallResult`, y el `note_number`, el `tracking_id` y el `request` que correspondan.

### Qué hace cada llamada con `shipments`
| Llamada | Efecto |
| --- | --- |
| `create` con `201` | Inserta el envío. Si el remito ya estaba, lo reemplaza y olvida su estado (es otro envío). |
| `create` con `409` | Lo inserta si no estaba. Si estaba, conserva sus datos (Expreso no compara los datos que enviamos), pero si el `tracking_id` es otro toma el de Expreso y olvida el estado, que era del anterior. |
| `status` con `200` | Actualiza `status`, `estimated_delivery` y `checked_at` del envío con ese `tracking_id`. |
| cualquier otra | Solo va al log (`422`, errores de servidor, sin conexión, consulta de estado fallida). |

La hora la toma de un reloj que se puede inyectar (`clock`), para poder probarla. La base usa el modo `WAL` de SQLite, para que una lectura no bloquee a una escritura.

## Limitaciones conocidas
- No hay migraciones. La estructura se identifica con `PRAGMA user_version` (hoy `1`). Si la base tiene otra (por ejemplo, la de los eventos anteriores, con una tabla `events`), el almacén no arranca y avisa que hay que borrar el archivo (`data/logisur.db`).
- SQLite admite una sola escritura a la vez. Para varios procesos escribiendo habría que pasar a otra base.
- La API de prueba de Expreso guarda sus datos en memoria y los pierde al reiniciarse, y esta base no. Un `tracking_id` guardado puede apuntar a un envío que esa instancia ya no conoce: al reenviar el export, el `201` lo reemplaza. Para una demostración limpia, borrar la base (`scripts/run_all.py --fresh`).
