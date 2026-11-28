# 06 · Reglas de negocio

Funciones puras, sin acceso a base ni red. Resuelven dos problemas de los datos del export.

## `app/domain/carrier.py`: reconocer a Expreso Andino

El campo `transportista` llega con variantes: `EXPRESO ANDINO`, `Expreso Andino`, `EXPRESO ANDINO ` (con espacio final), `expreso andino` y `Exp. Andino`.

`is_same_carrier(raw, canonical="expreso andino")` compara por palabras:

1. Pasa a minúsculas, quita tildes y espacios sobrantes, y separa después de cada `.`.
2. Ambos nombres deben tener la misma cantidad de palabras.
3. Cada palabra coincide si es igual, o si la del export termina en `.` y es prefijo de la completa (`exp.` con `expreso`).

| Valor | Resultado |
| --- | --- |
| `Expreso Andino`, `EXPRESO ANDINO `, `Exp. Andino`, `Exp.Andino`, `Exp. And.` | Es Andino |
| `Cruz del Norte`, `RETIRA CLIENTE`, `Expreso`, `Exp. Andina`, `Expreso Andino SA`, `Exp Andino` | No es Andino |

No usa librerías de similitud difusa, porque el umbral sería arbitrario. Está documentado en el [ADR-001](../adr/ADR-001-comparacion-transportista.md).

## `app/adapters/expreso/mapper.py`: pasar al formato de la API

### `normalize_province(raw, provinces)`
Devuelve el nombre exacto de la lista de provincias que dio Expreso. Compara sin tildes, sin mayúsculas y con espacios normalizados. Además resuelve estos alias:

| En el export | Provincia de la API |
| --- | --- |
| `CABA`, `Capital Federal` | Ciudad Autónoma de Buenos Aires |
| `BA`, `Bs. As.`, `Bs As` | Buenos Aires |
| `Cba` | Córdoba |

El destino de cada alias también se busca en la lista de la API. Si no se reconoce la provincia, lanza `ValueError`.

La lista de provincias **no se duplica en el código**: `ShipmentService` la lee de `GET /v1/provinces` una vez por envío.

### `to_shipment_payload(note, provinces)`
Convierte un `DeliveryNote` en el cuerpo de `POST /v1/shipments`:

| Remito | API de Expreso |
| --- | --- |
| `note_number` | `external_ref` |
| `recipient.name`, `street`, `city`, `zip_code`, `phone` | `recipient.name`, `street`, `city`, `zip_code`, `phone` |
| `recipient.province` | `recipient.province`, normalizada |
| `packages` | `packages` |
| `weight_kg`, `declared_value` | `weight_kg`, `declared_value`, como número |
| `service`: `NORMAL` / `URGENTE` | `service`: `standard` / `express` |

`volume_m3` no se envía, porque la API de Expreso no lo usa.

## Supuestos
- `BA` se interpreta como la provincia de Buenos Aires. Está registrado en [03 · Provincias del export](../supuestos/03-provincias-del-export.md).
