# 02 · Dominio

Los modelos de datos. No hacen llamadas ni acceden a la base.

## `app/domain/delivery_note.py`: el remito

Un solo esquema, `DeliveryNote` (con `Recipient`): el remito con las reglas de negocio de la API de Expreso. Se valida remito por remito, sobre el JSON tal como llegó, y recién después de saber que es de Expreso Andino. Si no cumple las reglas lanza `ValidationError`, y `field_path` pasa la ubicación de cada error a su ruta en inglés (`('destinatario', 'codigo_postal')` → `recipient.zip_code`).

Antes había un segundo esquema (`DeliveryNoteInput`) que solo comprobaba la estructura. Se eliminó: obligaba a que un remito sin un campo hiciera fallar todo el lote con un `422`.

### Nombres
Los modelos usan nombres en inglés y leen las claves en español del export mediante alias. Aceptan las dos formas.

| Export | Modelo |
| --- | --- |
| `nro_remito` | `note_number` |
| `fecha_remito` | `note_date` |
| `cliente` | `customer` |
| `destinatario` | `recipient` |
| `razon_social`, `direccion`, `localidad`, `provincia`, `codigo_postal`, `telefono` | `name`, `street`, `city`, `province`, `zip_code`, `phone` |
| `bultos` | `packages` |
| `peso_kg`, `volumen_m3`, `valor_declarado` | `weight_kg`, `volume_m3`, `declared_value` |
| `transportista` | `carrier` |
| `servicio` | `service` |
| `observaciones` | `notes` |

### Reglas de `DeliveryNote`
- `note_number`: formato `R-` más 8 dígitos.
- `note_date`: fecha válida.
- `packages`: entero mayor o igual a 1.
- `weight_kg`: mayor a 0. Acepta `145.1`, `"145.1"` y `"145,1"`.
- `volume_m3` y `declared_value`: mayores o iguales a 0.
- `customer`, `carrier` y los campos del destinatario salvo `phone`: no vacíos (se ignoran los espacios).
- `service`: `DeliveryService.NORMAL` (`"NORMAL"`) o `DeliveryService.URGENT` (`"URGENTE"`).
- `phone`: opcional.

Los importes son `Decimal`.

## `app/domain/event.py`: los eventos

Un evento es un hecho registrado. Solo se agregan, nunca se modifican. Las columnas por las que se consulta son campos del evento, y el resto va en `detail`, cuyo formato depende del tipo.

`Event` (lo que se lee): `id`, `batch_id`, `occurred_at` (fecha y hora en UTC), `type`, `note_number`, `tracking_id`, `shipment_status` y `detail`.

`NewEvent` (lo que se registra): `type`, `detail`, `note_number`, `tracking_id` y `shipment_status`. Al crearlo comprueba que tenga la forma que exige su tipo:
- El `detail` debe ser del modelo que corresponde al tipo.
- `SENT`, `ALREADY_EXISTED`, `STATUS_CHECKED` y `STATUS_CHECK_FAILED` exigen `tracking_id`.
- `STATUS_CHECKED` exige además `shipment_status` (`CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`), y es el único que puede llevarlo.
- `BATCH_FINISHED` no pertenece a ningún remito ni envío: no admite `note_number` ni `tracking_id`.

### Tipos de evento
| Tipo | Cuándo |
| --- | --- |
| `IGNORED` | El remito no es de Expreso Andino |
| `INVALID` | Es de Andino pero rompe una regla |
| `DUPLICATE` | Repetido dentro del mismo envío |
| `SENT` | Expreso respondió `201` |
| `ALREADY_EXISTED` | Expreso respondió `409` |
| `REJECTED` | Expreso respondió `422`, o no se pudo mapear la provincia |
| `FAILED` | Error de servidor o sin conexión tras los reintentos, o no se pudieron leer las provincias |
| `STATUS_CHECKED` | La consulta de estado respondió `200` |
| `STATUS_CHECK_FAILED` | La consulta de estado falló (`404`, error de servidor o sin conexión) |
| `BATCH_FINISHED` | Cierra una operación |

### Formato de `detail`
| Modelo | Usado por | Campos |
| --- | --- | --- |
| `IgnoredDetail` | `IGNORED` | `carrier`: el transportista tal como vino en el export |
| `InvalidDetail` | `INVALID` | `errors` (lista de `FieldError`: campo, código y mensaje) y `raw` (el remito crudo, tal como llegó) |
| `DuplicateDetail` | `DUPLICATE` | `first_position`: posición, desde 0, de la primera aparición |
| `ApiCallDetail` | `SENT`, `ALREADY_EXISTED`, `REJECTED`, `FAILED`, `STATUS_CHECKED`, `STATUS_CHECK_FAILED` | `http_status` (vacío si no hubo respuesta), `attempts` (0 si no se llamó), `request` (lo que enviamos), `response` (lo que respondió Expreso, tal cual) y `error` (nuestra lectura de lo que falló) |
| `BatchFinishedDetail` | `BATCH_FINISHED` | `operation` (`submit` o `refresh`) y `counts` |

`ApiCallDetail` es el mismo para los seis eventos que implican una llamada a Expreso, así que la respuesta se guarda siempre con el mismo formato. `refresh` está previsto para una operación que todavía no existe: hoy solo se registra `submit`.

## `app/services/results.py` y `app/api/schemas.py`: lo que devuelve la API
- `SubmitResult` (`app/services/results.py`): `batch_id`, `received`, `ignored`, `invalid`, `duplicates`, `sent`, `already_existed`, `rejected`, `failed`. Se calcula a partir de los eventos del lote. `sent` cuenta los envíos que Expreso creó (`201`) y `already_existed` los que ya tenía (`409`).
- `BatchReport` (`app/api/schemas.py`): el log de un lote (`GET /batches/{batch_id}`): `finished`, `counts` y la lista de `events`.

## `app/domain/shipment_status.py`: los estados de un envío
`ExpresoShipmentStatus` tiene los cuatro estados que informa Expreso: `CREATED`, `IN_TRANSIT`, `DELIVERED` y `EXCEPTION`.

Ya no hay un modelo por cada respuesta de Expreso: el cliente devuelve un solo `CallResult` con el JSON tal como llegó (ver [05-cliente-expreso.md](05-cliente-expreso.md)), y `FieldError` (campo, código y mensaje) quedó en `app/domain/event.py`, junto a `InvalidDetail`.
