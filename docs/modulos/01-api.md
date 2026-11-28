# 01 · API

Recibe las peticiones HTTP, las pasa al servicio y arma las dependencias. No tiene lógica de negocio.

## Archivos
- `app/main.py`: crea la aplicación FastAPI (`create_app`), el cliente de Expreso en el `lifespan`, CORS y los routers.
- `app/api/shipments.py`: los endpoints de envíos (crear, listar y refrescar).
- `app/api/batches.py` y `app/api/events.py`: los endpoints de lectura de lotes y eventos.
- `app/api/schemas.py`: los cuerpos que devuelven los endpoints de lectura.
- `app/dependencies.py`: arma el repositorio y el servicio que usan los controllers.
- `app/config/settings.py`: la configuración que cambia con el despliegue (variables de entorno).
- `app/config/rules.py`: datos fijos del negocio (transportista, alias de provincias, servicios, límites).

## Endpoints

### `POST /shipments`
Crea en Expreso Andino los envíos de una lista de remitos.
- **Body:** lista de remitos. Acepta el export tal como sale de LogiSur (claves en español) y también los nombres en inglés del modelo (`note_number`, `packages`…). Solo se comprueba que sea una lista: cada remito se valida por separado, así que uno roto (le falta un campo, tiene un tipo imposible, o ni siquiera es un objeto) queda como `invalid` con sus errores y no frena a los demás.
- **Respuesta `200`:** un `SubmitResult` con el `batch_id`, los conteos (`received`, `ignored`, `invalid`, `duplicates`, `sent`, `already_existed`, `rejected` y `failed`) y `results`: un `NoteResult` por remito, en orden.
  - `position` (en la lista enviada, desde 0), `note_number` (vacío si el remito no lo trae), `outcome` (`ignored`, `invalid`, `duplicate`, `sent`, `already_existed`, `rejected` o `failed`), `tracking_id` y `http_status` (de la llamada a Expreso, si la hubo).
  - `errors`: lo que hay que corregir en el remito, cada uno con `field` (en inglés, por ejemplo `recipient.zip_code`), `code` y `message`. El `code` es lo que debe leer un programa: para las reglas del remito es el tipo de error de validación (`missing`, `greater_than_equal`, `string_too_short`…), y además existen `unknown_province`, `not_an_object` y `rejected_by_expreso` (un campo que Expreso rechazó con un `422`).
  - `reason`: por qué falló la llamada a Expreso (`connection_error`, `service_unavailable`, `provinces_unavailable: …`), cuando el remito quedó `failed`.
- **Respuesta `422`:** el body no es una lista.

La petición es síncrona: responde cuando todos los remitos se procesaron. Un fallo de Expreso no la hace fallar: queda registrado como evento `FAILED` y se cuenta en `failed`.

### `GET /shipments`
El estado actual de cada envío: el último `STATUS_CHECKED` de cada `tracking_id`, del más nuevo al más viejo.
- **Parámetro opcional:** `status` (`CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`).
- **Respuesta `200`:** lista con `note_number`, `tracking_id`, `status`, `estimated_delivery` y `checked_at`.

### `POST /shipments/refresh`
Vuelve a consultar a Expreso el estado de todos los envíos que se sabe que existen (eventos `SENT` y `ALREADY_EXISTED`), registra un `STATUS_CHECKED` o `STATUS_CHECK_FAILED` por cada uno y cierra el lote con `operation="refresh"`. Se conserva la historia: el estado anterior sigue en sus eventos.
- **Respuesta `200`:** `batch_id`, `checked` y `failed`.

### `GET /events`
Eventos de todos los lotes, del más nuevo al más viejo.
- **Filtros opcionales:** `type`, `batch_id`, `note_number` y `tracking_id`. Si se dan varios, deben cumplirse todos.
- **Paginación:** `limit` (1 a 500, por defecto 100) y `offset`.

### `GET /batches`
Los últimos lotes con su `started_at`, si terminaron, su `operation` (`submit` o `refresh`) y sus conteos. Parámetro opcional `limit` (1 a 200, por defecto 50).

### `GET /batches/{batch_id}`
Devuelve el log de un lote. Solo lectura: los eventos los escribe el servicio.
- **Respuesta `200`:** un `BatchReport` con `finished` (si ya tiene su `BATCH_FINISHED`), `counts` (eventos por tipo, calculados) y `events` (todos, en orden).
- **`404`:** el lote no existe.

## Dependencias
FastAPI las arma con `Depends` en cada petición. Están en `app/dependencies.py`:

```
get_event_repository ──► get_shipment_service ──► ShipmentService (+ el ExpresoClient de app.state)
```

- `get_event_repository` usa `lru_cache`: se crea una sola vez y apunta a `DB_PATH` (por defecto `data/logisur.db`).
- El cliente de Expreso no se crea acá: lo crea `create_app` al arrancar, lo guarda en `app.state` y lo cierra al apagar. `get_shipment_service` lo toma de ahí.
- Las pruebas reemplazan estas funciones con `app.dependency_overrides` para usar una base temporal y un gateway falso.

## Configuración
Hay dos lugares, según lo que cambie:
- `app/config/settings.py` lee variables de entorno o el archivo `.env` (que no se commitea; el modelo es `.env.example`). Cambia con el despliegue.
- `app/config/rules.py` tiene datos fijos del negocio: nombre del transportista, alias de provincias, mapeo de servicios, códigos HTTP reintentables y límites de paginación. Los módulos con lógica los importan y no repiten literales.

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
