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

## `app/domain/outcomes.py`: qué le pasa a un remito

`NoteOutcome` es el resultado de un remito en un envío:

| Valor | Cuándo |
| --- | --- |
| `ignored` | El remito no es de Expreso Andino |
| `invalid` | Es de Andino pero rompe una regla (o no es un objeto, o no trae transportista) |
| `duplicate` | Repetido dentro del mismo envío |
| `sent` | Expreso respondió `201` |
| `already_existed` | Expreso respondió `409` |
| `rejected` | Expreso respondió `422`, o no se pudo mapear la provincia |
| `failed` | Error de servidor o sin conexión tras los reintentos, o no se pudieron leer las provincias |

`FieldError` (campo, código y mensaje) describe un problema de un remito. Ver [01-api.md](01-api.md) para los códigos.

## `app/services/results.py`: lo que devuelve el servicio
- `NoteResult`: qué pasó con un remito (`position`, `note_number`, `outcome`, `tracking_id`, `http_status`, `errors` y `reason`).
- `SubmitResult`: `batch_id`, los conteos (`received`, `ignored`, `invalid`, `duplicates`, `sent`, `already_existed`, `rejected`, `failed`) y `results`, un `NoteResult` por remito. Los conteos se calculan a partir de `results`. `sent` cuenta los envíos que Expreso creó (`201`) y `already_existed` los que ya tenía (`409`).
- `RefreshResult`: `batch_id`, `checked` y `failed`.

## `app/api/schemas.py`: lo que devuelven los endpoints de lectura
- `Page[T]`: una página de una lista, `items` y `total`.
- `ShipmentOut`: un envío con los datos enviados, su último estado y `late`.
- `ShipmentSummary`: los números del tablero y los valores de los filtros.
- `UnsentNote`: un remito que no llegó a ser un envío, con el motivo.
- `LogEntryOut`: una llamada a Expreso.
- `OperationOut`: un envío de remitos o una actualización de estados, con sus llamadas contadas por código HTTP.

## `app/domain/shipment_status.py`: los estados de un envío
`ExpresoShipmentStatus` tiene los cuatro estados que informa Expreso: `CREATED`, `IN_TRANSIT`, `DELIVERED` y `EXCEPTION`.

No hay un modelo por cada respuesta de Expreso: el cliente devuelve un solo `CallResult` con el JSON tal como llegó (ver [05-cliente-expreso.md](05-cliente-expreso.md)).
