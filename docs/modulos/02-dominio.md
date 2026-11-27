# 02 · Dominio

Los modelos de datos. No hacen llamadas ni acceden a la base.

## `app/domain/delivery_note.py`: el remito

Hay dos esquemas, porque el export trae datos sucios y no conviene rechazarlos al entrar.

| Esquema | Para qué | Qué exige |
| --- | --- | --- |
| `DeliveryNoteInput` (con `RecipientInput`) | Lo que llega del export | Solo la estructura: que existan los campos y tengan un tipo posible |
| `DeliveryNote` (con `Recipient`) | El remito limpio | Las reglas de negocio de la API de Expreso |

`DeliveryNoteInput.to_delivery_note()` pasa de uno al otro y lanza `ValidationError` si no se cumplen las reglas.

### Nombres
Los modelos usan nombres en inglés y leen las claves en español del export mediante alias.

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

### `DispatchStatus`
El estado de un remito guardado frente a Expreso: `PENDING`, `SENT` o `REJECTED`.

## `app/domain/event.py`: los eventos

`Event` es un hecho registrado: `id`, `batch_id`, `occurred_at`, `note_number` (vacío en el evento de cierre), `type` y `detail`.

| Tipo | Cuándo | Contenido de `detail` |
| --- | --- | --- |
| `IGNORED` | El remito no es de Expreso Andino | `carrier` |
| `INVALID` | Es de Andino pero rompe una regla | `errors` (campo y mensaje) y `raw` (el remito crudo) |
| `DUPLICATE` | El número ya estaba guardado | vacío |
| `STORED` | Se guardó como `PENDING` | vacío |
| `SENT` | Expreso lo creó | `tracking_id` |
| `ALREADY_EXISTED` | Expreso respondió `409` | `tracking_id` |
| `REJECTED` | Expreso respondió `422`, o no se pudo mapear la provincia | `errors` o `reason` |
| `FAILED` | Expreso siguió fallando tras los reintentos | `error` y `message` |
| `BATCH_FINISHED` | Cierra el lote | conteos del lote |

## `app/domain/results.py`: lo que devuelven los servicios
- `LoadResult`: `batch_id`, `received`, `other_carrier`, `invalid`, `duplicates`, `stored`.
- `DispatchResult`: `batch_id`, `pending`, `sent`, `already_existed`, `rejected`, `failed`. Un `already_existed` también cuenta dentro de `sent`.
- `BatchReport`: el log de un lote (`GET /batches/{batch_id}`): `finished`, `counts` y la lista de `events`.
- `ShipmentState`: el estado de un remito enviado según Expreso (`GET /delivery-notes/status`): `note_number`, `tracking_id`, `status`, `estimated_delivery` y `error`.

## `app/domain/dto.py`: respuestas de la API de Expreso
Modelan lo que devuelve Expreso, según `API.md`.

| DTO | Respuesta |
| --- | --- |
| `ShipmentCreatedResponse` | `201`: `tracking_id` y `external_ref` |
| `DuplicateShipmentResponse` | `409`: el `external_ref` ya existe; trae su `tracking_id` |
| `ValidationErrorResponse` (con `FieldError`) | `422`: lista de campos con su mensaje |
| `ErrorResponse` | Cualquier otro error: `error` y `message` |
| `ProvincesResponse` | `GET /v1/provinces` |
| `ShipmentSearchResponse`, `ShipmentStatusResponse` | Consulta por referencia y estado de un envío (todavía no se usan) |

## `app/exceptions.py`
- `ExpresoUnavailableError`: no se pudo leer algo imprescindible de Expreso.
- `BatchNotFoundError`: no hay eventos con ese `batch_id`.
- `BatchAlreadyFinishedError`: el lote ya tiene su `BATCH_FINISHED`.
