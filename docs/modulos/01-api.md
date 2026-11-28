# 01 · API

Recibe las peticiones HTTP, las pasa al servicio y arma las dependencias. No tiene lógica de negocio.

## Archivos
- `app/main.py`: crea la aplicación FastAPI (`create_app`), el cliente de Expreso en el `lifespan`, CORS y los routers.
- `app/api/shipments.py`: los endpoints de envíos (crear, listar, resumir y refrescar).
- `app/api/log.py`: los endpoints del log, las operaciones y los remitos sin enviar.
- `app/api/schemas.py`: los cuerpos que devuelven los endpoints de lectura.
- `app/dependencies.py`: arma el almacén y el servicio que usan los endpoints.
- `app/config/settings.py`: la configuración que cambia con el despliegue (variables de entorno).
- `app/config/rules.py`: datos fijos del negocio (transportista, alias de provincias, servicios, qué es atrasado, zona horaria, límites).

## Endpoints

### `POST /shipments`
Crea en Expreso Andino los envíos de una lista de remitos.
- **Body:** lista de remitos. Acepta el export tal como sale de LogiSur (claves en español) y también los nombres en inglés del modelo (`note_number`, `packages`…). Solo se comprueba que sea una lista: cada remito se valida por separado, así que uno roto (le falta un campo, tiene un tipo imposible, o ni siquiera es un objeto) queda como `invalid` con sus errores y no frena a los demás.
- **Respuesta `200`:** un `SubmitResult` con el `batch_id`, los conteos (`received`, `ignored`, `invalid`, `duplicates`, `sent`, `already_existed`, `rejected` y `failed`) y `results`: un `NoteResult` por remito, en orden.
  - `position` (en la lista enviada, desde 0), `note_number` (vacío si el remito no lo trae), `outcome` (`ignored`, `invalid`, `duplicate`, `sent`, `already_existed`, `rejected` o `failed`), `tracking_id` y `http_status` (de la llamada a Expreso, si la hubo).
  - `errors`: lo que hay que corregir en el remito, cada uno con `field` (en inglés, por ejemplo `recipient.zip_code`), `code` y `message`. El `code` es lo que debe leer un programa: para las reglas del remito es el tipo de error de validación (`missing`, `greater_than_equal`, `string_too_short`…), y además existen `unknown_province`, `not_an_object` y `rejected_by_expreso` (un campo que Expreso rechazó con un `422`).
  - `reason`: por qué falló la llamada a Expreso (`connection_error`, `service_unavailable`, `provinces_unavailable: …`), cuando el remito quedó `failed`.
- **Respuesta `422`:** el body no es una lista.

La petición es síncrona: responde cuando todos los remitos se procesaron. Un fallo de Expreso no la hace fallar: el remito queda `failed` y la llamada, en el log.

### `GET /shipments`
Los envíos que Expreso conoce, con los datos que enviamos y su último estado. Devuelve una página: `{items, total}`, donde `total` es cuántos hay con esos filtros, no cuántos hay en la página.
- **Filtros** (todos opcionales; los distintos deben cumplirse a la vez):
  - `status`, `province` y `service` (`standard` o `express`) se pueden repetir: vale cualquiera de los dados.
  - `q`: busca el texto, sin distinguir mayúsculas ni acentos, en el remito, el `tracking_id`, el destinatario, la ciudad y el código postal. Es un texto literal, sin comodines.
  - `late`: `true` solo los atrasados, `false` los demás. Un envío está atrasado si sigue en `CREATED` o `IN_TRANSIT` y su fecha estimada ya pasó (el día de la fecha no cuenta). "Hoy" es el día en Argentina, no el del servidor.
  - `attention`: `true` los que están en `EXCEPTION` o atrasados.
- **Orden:** `sort`, con `-` adelante para descendente. Uno de `created` (por defecto `-created`, el más nuevo primero), `note_number`, `recipient`, `city`, `province`, `status` o `estimated_delivery`. Otro valor es un `422`.
- **Paginación:** `limit` (1 a 200, por defecto 50) y `offset`.
- **Cada envío:** `note_number`, `tracking_id`, `recipient_name`, `city`, `province`, `zip_code`, `service`, `packages`, `weight_kg`, `declared_value`, `status`, `estimated_delivery`, `checked_at`, `created_at` y `late`. Un envío cuyo estado nunca se pudo leer tiene `status`, `estimated_delivery` y `checked_at` vacíos.

### `GET /shipments/summary`
Los números del tablero: `total`, `by_status` (los cuatro estados, y `unchecked` para los que nunca se leyeron), `late`, `attention` y los valores que pueden tomar los filtros `provinces` y `services`.

### `POST /shipments/refresh`
Vuelve a consultar a Expreso el estado de todos los envíos guardados y lo actualiza. Cada consulta queda en el log: el estado anterior sigue ahí.
- **Respuesta `200`:** `batch_id`, `checked` y `failed`.

### `GET /unsent`
Los remitos que no llegaron a ser un envío: el último intento de crear cada uno falló (Expreso lo rechazó o no respondió) y no tiene envío. Uno que se creó después ya no aparece. Del más nuevo al más viejo, paginado como los envíos (`limit` y `offset`).
- **Cada uno:** `note_number`, `recipient_name`, `batch_id`, `last_attempt_at`, `http_status` (vacío si no hubo respuesta), `attempts`, `reason` (lo que dijo Expreso, o por qué no se lo pudo alcanzar) y `errors` (los campos que Expreso rechazó con un `422`).
- Los remitos que nunca llegaron a Expreso (inválidos, de otro transportista, sin provincias) no están: solo salen en la respuesta de `POST /shipments`.

### `GET /log`
Cada llamada a Expreso, con lo que se envió (`request`) y lo que respondió (`response`), tal cual. Del más nuevo al más viejo (`order=asc` para el orden en que ocurrieron).
- **Filtros opcionales:** `note_number`, `tracking_id`, `batch_id`, `http_status` y `action` (`provinces`, `create` o `status`). Si se dan varios, deben cumplirse todos.
- **Paginación:** `limit` (1 a 500, por defecto 100) y `offset`. Devuelve `{items, total}`.
- **Cada llamada:** `id`, `batch_id`, `operation` (`submit` o `refresh`), `created_at`, `note_number`, `action`, `http_status`, `attempts`, `tracking_id`, `request`, `response` y `error`.

### `GET /operations`
Los envíos de remitos y las actualizaciones de estados, del más nuevo al más viejo. Una operación son las llamadas que comparten un `batch_id`; las llamadas de una están en `GET /log?batch_id=...`.
- **Paginación:** `limit` (1 a 200, por defecto 50) y `offset`. Devuelve `{items, total}`.
- **Cada operación:** `batch_id`, `operation`, `started_at`, `ended_at`, `calls`, `notes` (remitos distintos) y `by_http_status` (las llamadas contadas por código HTTP, y `no_response` si no hubo respuesta).

## Dependencias
FastAPI las arma con `Depends` en cada petición. Están en `app/dependencies.py`:

```
get_store ──► get_shipment_service ──► ShipmentService (+ el ExpresoClient de app.state)
```

- `get_store` usa `lru_cache`: se crea una sola vez y apunta a `DB_PATH` (por defecto `data/logisur.db`).
- `get_today` da el día de hoy en Argentina (`business_today`), para decir qué envíos están atrasados. Las pruebas lo reemplazan para fijar la fecha.
- El cliente de Expreso no se crea acá: lo crea `create_app` al arrancar, lo guarda en `app.state` y lo cierra al apagar. `get_shipment_service` lo toma de ahí.
- Las pruebas reemplazan estas funciones con `app.dependency_overrides` para usar una base temporal y un gateway falso.

## Configuración
Hay dos lugares, según lo que cambie:
- `app/config/settings.py` lee variables de entorno o el archivo `.env` (que no se commitea; el modelo es `.env.example`). Cambia con el despliegue.
- `app/config/rules.py` tiene datos fijos del negocio: nombre del transportista, alias de provincias, mapeo de servicios, códigos HTTP reintentables, estados que pueden atrasarse, zona horaria del negocio y límites de paginación. Los módulos con lógica los importan y no repiten literales.

| Variable | Obligatoria | Por defecto |
| --- | --- | --- |
| `EXPRESO_API_KEY` | sí | ninguno: nunca queda en el código |
| `EXPRESO_BASE_URL` | no | `http://localhost:9000` |
| `EXPRESO_TIMEOUT_SECONDS` | no | `10` |
| `EXPRESO_MAX_ATTEMPTS` | no | `3` (intentos por llamada, reintentos incluidos) |
| `EXPRESO_BACKOFF_SECONDS` | no | `0.5` (espera antes del primer reintento; se duplica) |
| `DB_PATH` | no | `data/logisur.db` |
| `CORS_ORIGINS` | no | `http://localhost:5173` (varios, separados por coma) |

Si falta `EXPRESO_API_KEY`, la app no arranca y lo dice al importarse. El puerto 9000 evita chocar con el 8000, que usa este backend: `python3 expreso_api.py 9000`.

## Cómo correrlo
Desde la raíz del repo:

```
uv run uvicorn app.main:app --reload
```

La documentación interactiva queda en `http://localhost:8000/docs`. Para correr todo junto, ver `scripts/run_all.py` en el [README de módulos](README.md).
