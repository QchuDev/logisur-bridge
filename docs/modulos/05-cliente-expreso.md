# 05 · Cliente de Expreso

Habla con la API de Expreso Andino. Se encarga de la autenticación, los reintentos y de convertir las respuestas HTTP en DTOs. No decide qué hacer con cada resultado: eso lo hace el servicio de envío.

Archivo: `app/clients/expreso_client.py`. La documentación de la API de Expreso está en `docs/consigna/caso-expreso-kit/API.md`.

## Configuración
Toma la URL base y la API key de `app/config.py`. La key se envía en el header `X-Api-Key` de cada llamada.

## Métodos

### `get_provinces()`
`GET /v1/provinces`. Devuelve la lista de provincias válidas. Si no se puede leer, lanza `ExpresoUnavailableError`.

### `get_shipment_status(tracking_id)`
`GET /v1/shipments/{tracking_id}`. Devuelve un `ShipmentStatusResponse` (`status` y `estimated_delivery`) o un `ErrorResponse` (por ejemplo `not_found`). Tampoco lanza excepciones por errores HTTP, y reintenta `500` y `503` igual que el resto.

### `create_shipment(payload)`
`POST /v1/shipments`. **Nunca lanza excepciones por errores HTTP**: siempre devuelve un DTO.

| Respuesta de Expreso | Qué devuelve |
| --- | --- |
| `201` | `ShipmentCreatedResponse` |
| `409` | `DuplicateShipmentResponse`, con el `tracking_id` existente |
| `422` | `ValidationErrorResponse`, con los campos y mensajes |
| Cualquier otro código | `ErrorResponse` |
| Respuesta que no es JSON | `ErrorResponse` con `error="http_<código>"` |
| Sin conexión | `ErrorResponse` con `error="connection_error"` |

## Reintentos
Un método interno, `_send`, reintenta ante `500`, `503` y errores de conexión:

- Hasta **3 intentos** en total.
- Espera creciente entre intentos: 0,5 s y 1 s.
- Si se agotan, devuelve la última respuesta o error.
- Los demás códigos (`201`, `409`, `422`, `401`…) no se reintentan.

El cliente reintenta sin importar si la operación es segura. Eso es correcto aquí porque `external_ref` es único: reintentar un `POST` que ya había creado el envío solo produce un `409`.

## Pruebas
`ExpresoClient` acepta un parámetro `transport`, para inyectar un transporte falso de `httpx` y probarlo sin red.

## Decisión sobre los reintentos
La lógica está escrita a mano, sobre `httpx`, que solo reintenta errores de conexión y no códigos de estado. Una alternativa es la librería `tenacity`. Se decidió dejarlo así para no sumar una dependencia, y es candidato a cambiar en producción.
