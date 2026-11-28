# ADR-003 · Estructura plana en capas con FastAPI y SQLite

- Estado: aceptada, con las carpetas reemplazadas por [ADR-006](ADR-006-log-de-llamadas-y-envios.md): hoy son `api/`, `services/`, `domain/`, `adapters/` y `config/`. Sigue vigente lo demás (sin `src/`, SQLite de la librería estándar, dependencias por constructor, una conexión por operación).
- Supuesto relacionado: [02 · Carga de remitos](../supuestos/02-carga-de-remitos.md)

## Contexto
El puente recibe el export por una API propia. Es una aplicación, no una librería que se publique.

## Decisión
- Código en `app/`, sin `src/` ni `__init__.py`, y sin `[build-system]` en `pyproject.toml`. Se corre desde la raíz con `uv run uvicorn app.main:app --reload`.
- Tres capas:
  - `controllers/`: recibe la petición y delega.
  - `services/`: contiene la lógica (hoy, `ShipmentService`).
  - `repositories/`: guarda y consulta los eventos en SQLite (`data/logisur.db`).
  - `clients/`: habla con la API de Expreso, detrás de la interfaz `ShipmentGateway`.
- El servicio recibe sus dependencias por constructor. `get_shipment_service()` arma la cadena con `Depends` y `lru_cache`, y se puede reemplazar en pruebas con `dependency_overrides`.
- SQLite con la librería estándar: no requiere instalar nada y permite consultas.
- Las conexiones se abren por operación, para evitar problemas entre hilos.

## Alternativas descartadas
- **Layout `src/` con paquete instalable:** agrega una carpeta anidada y un build-system que una app no necesita.
- **Archivos JSON como almacenamiento:** no permite consultar ni garantiza unicidad.

## Consecuencias
- Hay que ejecutar siempre desde la raíz del repo. Desde otra carpeta falla el import de `app`.
- Para producción habría que cambiar SQLite por una base con acceso concurrente, y revisar la configuración de la ruta de la base.
