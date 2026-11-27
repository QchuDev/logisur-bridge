# 01 · API

Recibe las peticiones HTTP, las pasa a los servicios y arma las dependencias. No tiene lógica de negocio.

## Archivos
- `app/main.py`: crea la aplicación FastAPI y registra el router.
- `app/controllers/delivery_notes_controller.py`: los endpoints y la construcción de dependencias.
- `app/config.py`: la configuración.

## Endpoints

### `POST /delivery-notes`
Carga un export de remitos.
- **Body:** lista de remitos tal como salen de LogiSur (claves en español). Solo se valida la estructura.
- **Respuesta `202`:** un `LoadResult` con el `batch_id` y los conteos de la carga.
- **Respuesta `422`:** el body no es una lista de remitos con la estructura esperada.

### `POST /delivery-notes/dispatch?batch_id=...`
Envía a Expreso los remitos pendientes y cierra el lote.
- **Parámetro:** `batch_id`, obligatorio, el que devolvió la carga.
- **Respuesta `200`:** un `DispatchResult` con los conteos del envío.
- **`404`:** el lote no existe.
- **`409`:** el lote ya terminó.
- **`502`:** no se pudo leer la lista de provincias de Expreso. El lote queda abierto y los remitos siguen pendientes.
- **`422`:** falta el `batch_id`.

## Dependencias
FastAPI las arma con `Depends` en cada petición:

```
get_repository ──────┐
                     ├─► get_service ───────────► DeliveryNoteService
get_event_repository ┤
                     └─► get_dispatch_service ──► DispatchService (+ un ExpresoClient nuevo)
```

- `get_repository` y `get_event_repository` usan `lru_cache`: se crean una sola vez y apuntan a `data/logisur.db`.
- Las pruebas reemplazan estas funciones con `app.dependency_overrides` para usar una base temporal y un cliente falso.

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

La documentación interactiva queda en `http://localhost:8000/docs`.
