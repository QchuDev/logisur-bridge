# 05 · Cliente de Expreso

Habla con la API de Expreso Andino. Se encarga de la autenticación, los reintentos y de convertir las respuestas HTTP en DTOs. No decide qué hacer con cada resultado: eso lo hace el servicio.

Archivos:
- `app/adapters/expreso/client.py`: el cliente HTTP.
- `app/services/ports.py`: la interfaz `ShipmentGateway`, de la que dependen los servicios.

La documentación de la API de Expreso está en `docs/consigna/caso-expreso-kit/API.md`.

## La interfaz `ShipmentGateway`
Los servicios dependen de esta interfaz (un `Protocol`) y no del cliente HTTP. Así se prueban con un falso y se podría cambiar de transportista.

| Método | Llamada | Respuestas que espera (`error` vacío) |
| --- | --- | --- |
| `get_provinces()` | `GET /v1/provinces` | `200` con `provinces` |
| `create_shipment(payload)` | `POST /v1/shipments` | `201` o `409`, con `tracking_id`; `422`, con `error` |
| `get_shipment_status(tracking_id)` | `GET /v1/shipments/{tracking_id}` | `200` con un `status` válido |

**Ningún método lanza excepciones por errores HTTP:** el resultado siempre trae lo que pasó. El servicio decide por el código HTTP, sin modelos por cada respuesta.

## `CallResult`: lo que devuelve cada llamada
Está en `app/services/ports.py`, junto a la interfaz. Guarda cómo fue la llamada, que es lo que después se registra en el log (`api_log`).

| Campo | Contenido |
| --- | --- |
| `http_status` | El código HTTP de la última respuesta. Vacío si no hubo respuesta (por ejemplo, sin conexión). |
| `attempts` | Cuántas peticiones se hicieron, reintentos incluidos. |
| `body` | El JSON tal como lo envió Expreso. Vacío si no hubo respuesta o no era un JSON objeto. |
| `error` | Vacío si Expreso respondió lo que la llamada espera, con lo que necesita. Si no, nuestra lectura de qué falló (ver abajo). |

Valores de `error`:
- El `error` del cuerpo de Expreso, para los códigos que la llamada no espera (por ejemplo `unauthorized`, `not_found`, `service_unavailable`).
- `connection_error`: no hubo respuesta en ningún intento.
- `http_<código>`: la respuesta no era JSON.
- `unexpected_response`: era JSON pero no tiene lo que la llamada necesita (por ejemplo, un `201` sin `tracking_id`, o un `status` que no conocemos). `http_status` y `body` conservan lo recibido.

## Configuración
Recibe la URL base, la API key, el timeout, los intentos y la espera por constructor. Los valores salen de `app/config/settings.py` y los arma `create_app` en `app/main.py`; el cliente no lee la configuración. La key se envía en el header `X-Api-Key` de cada llamada. Quien crea el cliente lo cierra con `close()`.

## Reintentos
Un método interno, `_send`, reintenta ante `500`, `503` y errores de conexión:

- Hasta **`EXPRESO_MAX_ATTEMPTS`** intentos en total (3 por defecto).
- Espera creciente entre intentos: `EXPRESO_BACKOFF_SECONDS` y el doble (0,5 s y 1 s por defecto).
- Si se agotan, queda como resultado el último: la última respuesta, o `connection_error` si el último intento no tuvo respuesta.
- Los demás códigos (`201`, `409`, `422`, `401`, `404`…) no se reintentan.

El cliente reintenta sin importar si la operación es segura. Eso es correcto aquí porque `external_ref` es único: reintentar un `POST` que ya había creado el envío solo produce un `409`. Es el caso de `R-10000612`: Expreso crea el envío pero responde `500`, el reintento recibe un `409` con el `tracking_id`, y el resultado queda con `attempts=2` y `http_status=409`.

## Pruebas
`ExpresoClient` acepta un parámetro `transport`, para inyectar un transporte falso de `httpx` y probarlo sin red. Los tests de los servicios usan un gateway falso que devuelve `CallResult`.

## Decisión sobre los reintentos
La lógica está escrita a mano, sobre `httpx`, que solo reintenta errores de conexión y no códigos de estado. Una alternativa es la librería `tenacity`. Se decidió dejarlo así para no sumar una dependencia, y es candidato a cambiar en producción.
