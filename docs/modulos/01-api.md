# 01 · API

Recibe las peticiones HTTP, las pasa al servicio y arma las dependencias. No tiene lógica de negocio.

## Archivos
- `app/main.py`: crea la aplicación FastAPI y registra los routers.
- `app/controllers/shipments_controller.py`: el endpoint que crea los envíos.
- `app/controllers/batches_controller.py`: el endpoint de lectura del log de un lote.
- `app/dependencies.py`: arma el repositorio, el servicio y el cliente que usan los controllers.
- `app/config.py`: la configuración.

## Endpoints

### `POST /shipments`
Crea en Expreso Andino los envíos de una lista de remitos.
- **Body:** lista de remitos. Acepta el export tal como sale de LogiSur (claves en español) y también los nombres en inglés del modelo (`note_number`, `packages`…). Solo se valida la estructura.
- **Respuesta `200`:** un `SubmitResult` con el `batch_id` y los conteos: `received`, `ignored`, `invalid`, `duplicates`, `sent`, `already_existed`, `rejected` y `failed`.
- **Respuesta `422`:** el body no es una lista de remitos con la estructura esperada.

La petición es síncrona: responde cuando todos los remitos se procesaron. Un fallo de Expreso no la hace fallar: queda registrado como evento `FAILED` y se cuenta en `failed`.

### `GET /batches/{batch_id}`
Devuelve el log de un lote. Solo lectura: los eventos los escribe el servicio.
- **Respuesta `200`:** un `BatchReport` con `finished` (si ya tiene su `BATCH_FINISHED`), `counts` (eventos por tipo, calculados) y `events` (todos, en orden).
- **`404`:** el lote no existe.

## Dependencias
FastAPI las arma con `Depends` en cada petición. Están en `app/dependencies.py`:

```
get_event_repository ──► get_shipment_service ──► ShipmentService (+ un ExpresoClient nuevo)
```

- `get_event_repository` usa `lru_cache`: se crea una sola vez y apunta a `data/logisur.db`.
- Las pruebas reemplazan estas funciones con `app.dependency_overrides` para usar una base temporal y un gateway falso.

## Configuración
`app/config.py` lee variables de entorno o el archivo `.env` (que no se commitea; el modelo es `.env.example`).

| Variable | Obligatoria | Por defecto |
| --- | --- | --- |
| `EXPRESO_API_KEY` | sí | ninguno: nunca queda en el código |
| `EXPRESO_BASE_URL` | no | `http://localhost:9000` |

El puerto 9000 evita chocar con el 8000, que usa este backend: `python3 expreso_api.py 9000`.

## Cómo correrlo
Desde la raíz del repo:

```
uv run uvicorn app.main:app --reload
```

La documentación interactiva queda en `http://localhost:8000/docs`. Para correr todo junto, ver `scripts/run_all.py` en el [README de módulos](README.md).
