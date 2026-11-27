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
| `FAILED` | Error de servidor o sin conexión tras los reintentos |
| `STATUS_CHECKED` | La consulta de estado respondió `200` |
| `STATUS_CHECK_FAILED` | La consulta de estado falló (`404`, error de servidor o sin conexión) |
| `BATCH_FINISHED` | Cierra una operación |
| `STORED` | Obsoleto: se eliminará junto con los remitos guardados |

### Formato de `detail`
| Modelo | Usado por | Campos |
| --- | --- | --- |
| `IgnoredDetail` | `IGNORED` | `carrier`: el transportista tal como vino en el export |
| `InvalidDetail` | `INVALID` | `errors` (lista de `FieldError`: campo y mensaje) y `raw` (el remito crudo) |
| `DuplicateDetail` | `DUPLICATE` | `first_position`: posición, desde 0, de la primera aparición |
| `ApiCallDetail` | `SENT`, `ALREADY_EXISTED`, `REJECTED`, `FAILED`, `STATUS_CHECKED`, `STATUS_CHECK_FAILED` | `http_status` (vacío si no hubo respuesta), `attempts` (0 si no se llamó), `request` (lo que enviamos), `response` (lo que respondió Expreso, tal cual) y `error` (nuestra lectura de lo que falló) |
| `BatchFinishedDetail` | `BATCH_FINISHED` | `operation` (`submit` o `refresh`) y `counts` |

`ApiCallDetail` es el mismo para los seis eventos que implican una llamada a Expreso, así que la respuesta se guarda siempre con el mismo formato.

### Estado actual de la migración
El modelo nuevo está disponible, pero los servicios de carga y envío actuales todavía registran sus eventos con el método anterior (`EventRepository.add`, con `detail` como diccionario libre) y no usan `NewEvent` ni `ApiCallDetail`. Los tipos `STATUS_CHECKED` y `STATUS_CHECK_FAILED` aún no los emite nadie. Esto cambia cuando los remitos se envíen directo a Expreso.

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
