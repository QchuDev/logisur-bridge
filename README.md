# logisur-bridge

Puente entre LogiSur y Expreso Andino. Lee el export diario de remitos, se queda con los que viajan por Expreso Andino, los transforma al formato de su API, crea los envíos y deja registrado como eventos todo lo que pasó, incluidas las respuestas de Expreso.

Este repositorio es la **Parte 1** del challenge (el puente). La Parte 2 no está construida todavía.

## Cómo correrlo

### Con Docker (lo más simple)
Requisitos: Docker con Compose 2.20 o superior.

```
cp .env.example .env        # y completar EXPRESO_API_KEY (la del kit: ver docs/consigna/caso-expreso-kit/API.md)
docker compose up --build
```

Levanta la API de prueba de Expreso (puerto 9000) y el backend (puerto 8000, documentación en `http://localhost:8000/docs`). La base de datos vive en memoria, así que cada arranque empieza limpio, igual que la API de prueba de Expreso. Para levantar también la interfaz, usar el `docker compose up` de [logisur-monitor](https://github.com/QchuDev/logisur-monitor), que incluye este archivo.

Si los puertos están ocupados, se cambian con `EXPRESO_PORT` y `BACKEND_PORT` (por ejemplo, `BACKEND_PORT=18000 docker compose up`).

### Sin Docker
Requisitos: [uv](https://docs.astral.sh/uv/) y Python 3.12 o superior (uv lo instala si falta).

```
cp .env.example .env        # y completar EXPRESO_API_KEY (la del kit: ver docs/consigna/caso-expreso-kit/API.md)
uv sync
uv run python scripts/run_all.py --fresh
```

El último comando hace todo: levanta la API de prueba de Expreso (puerto 9000) y el backend (puerto 8000), envía el export, imprime el log del lote y el estado de los envíos, y apaga los dos servidores. Un ejemplo de su salida está en [docs/resumen-de-corrida.md](docs/resumen-de-corrida.md).

| Comando | Para qué |
| --- | --- |
| `uv run python scripts/run_all.py --fresh` | Todo, desde una base vacía |
| `uv run python scripts/run_all.py --export RUTA` | Lo mismo con otro export |
| `uv run pytest` | Los tests (no usan red ni el `.env`) |
| `uv run uvicorn app.main:app --reload` | Solo el backend, en el puerto 8000 (docs en `/docs`) |
| `python3 docs/consigna/caso-expreso-kit/expreso_api.py 9000` | Solo la API de prueba de Expreso |

La API de prueba guarda sus datos en memoria y los pierde al apagarse; la base de este proyecto (`data/logisur.db`) no. Por eso las demostraciones se hacen con `--fresh`.

### Usar la API a mano
```
curl -X POST localhost:8000/shipments -H "Content-Type: application/json" \
     -d @data/inbox/remitos_2026-09-30.json
curl localhost:8000/shipments
```
`POST /shipments` acepta una lista de remitos, tanto con las claves del export (en español) como con los nombres en inglés del modelo, y responde con los conteos y lo que pasó con cada remito (`results`). `GET /shipments` lista los envíos que Expreso conoce con su último estado.

## Cómo funciona

Por cada remito, en orden:

1. Si no es de Expreso Andino, se ignora (`ignored`). El campo `transportista` llega con variantes (`EXPRESO ANDINO `, `Exp. Andino`…); se compara por palabras, aceptando abreviaturas con punto.
2. Si no cumple las reglas, queda como inválido con su motivo (`invalid`). Un remito roto no frena a los demás.
3. Si está repetido en el export, se envía una sola vez (`duplicate`).
4. Se transforma al formato de la API: la provincia se corrige contra la lista que da Expreso y el servicio pasa a `standard` o `express`.
5. Se crea el envío. `201` es `sent`; `409` (ya existía) es `already_existed` y se toma su `tracking_id`; `422` es `rejected`; un error de servidor, tras 3 intentos, es `failed`.
6. Se consulta el estado del envío y se guarda.

**Se guarda lo que pasa con Expreso:** una fila de log por cada llamada (con lo que se envió y lo que respondió, tal cual) y, por cada envío, una fila con sus datos y su último estado. Los remitos que no llegan a Expreso (otro transportista, inválidos, repetidos) solo se informan en la respuesta. Volver a enviar el mismo export no duplica nada: Expreso responde `409`.

La documentación de cada módulo está en [docs/modulos/](docs/modulos/README.md).

## Supuestos

Cada supuesto está en [docs/supuestos/](docs/supuestos/) con su duda y las decisiones que resultaron. Los principales:

- **Transportista:** una abreviatura lleva punto (`Exp.`) y es prefijo de la palabra completa. Un nombre con palabras de más (`Expreso Andino SA`) no cuenta. ([01](docs/supuestos/01-normalizacion-transportista.md))
- **Remitos repetidos o ya enviados:** el mismo `nro_remito` es el mismo envío. Si Expreso ya lo tiene, se toma su `tracking_id` sin comparar los datos. Un remito inválido no se corrige solo. ([02](docs/supuestos/02-carga-de-remitos.md))
- **Provincias:** `BA` y `Bs. As.` son la provincia de Buenos Aires, `CABA` y `Capital Federal` son la Ciudad Autónoma, `Cba` es Córdoba. Cualquier otra no se adivina. ([03](docs/supuestos/03-provincias-del-export.md))

Las decisiones de diseño, con sus alternativas, están en [docs/adr/](docs/adr/). La más importante es el [ADR-005](docs/adr/ADR-005-envio-directo-con-eventos.md): los remitos se envían directo y los eventos son el único registro.

## Qué cambiaría para usarlo en producción

- **Base de datos:** SQLite admite una sola escritura a la vez y no tiene migraciones. Pasaría a PostgreSQL, con migraciones (por ejemplo, Alembic).
- **Envíos grandes:** hoy la petición es síncrona y manda un remito por vez. Con miles de remitos, el envío se haría en segundo plano (una cola con un worker), con paralelismo limitado para no saturar a Expreso, y la petición devolvería el `batch_id` para seguir el avance.
- **Reintentos:** están escritos a mano. Usaría una librería probada (por ejemplo, `tenacity`), con variación aleatoria en la espera y un corte de circuito si Expreso está caído.
- **Datos que cambian:** si Expreso responde `409`, hoy no se comparan los datos. En producción conviene detectar que un remito cambió después de enviarse y avisarlo.
- **Estados:** hoy el estado se consulta al crear el envío. Haría falta refrescarlo periódicamente (o recibir avisos de Expreso, si los ofrece) y guardar la historia de cambios.
- **Seguridad:** el backend no tiene autenticación y la API key vive en un `.env`. Pondría autenticación en nuestra API y las claves en un gestor de secretos.
- **Observabilidad:** logs estructurados con `batch_id` y `note_number`, métricas (envíos por resultado, intentos, latencias) y una política de retención de eventos.
- **Entrada de datos:** el export se envía a mano. Lo ideal es que el sistema de LogiSur lo entregue solo (carpeta, SFTP o una llamada directa).
- **Pruebas:** agregar pruebas de contrato contra el sandbox real de Expreso, porque los tests usan falsos.

## Parte 2

La interfaz está en otro repositorio: [logisur-monitor](https://github.com/QchuDev/logisur-monitor). Es una app web (Streamlit) para el equipo de operaciones que lee los envíos de este backend: muestra el estado de cada envío, los remitos con problemas y su motivo, y permite cargar un export o un remito suelto. Para eso este backend expone, además de `POST /shipments`:

- `GET /shipments`: los envíos que Expreso conoce y su último estado, con filtros (estado, provincia, servicio, búsqueda, atrasados), orden y paginación. `GET /shipments/summary`: los números del tablero.
- `POST /shipments/refresh`: vuelve a consultar a Expreso el estado de todos los envíos conocidos.
- `GET /unsent`: los remitos que Expreso rechazó o no respondió y no tienen envío.
- `GET /log` y `GET /operations`: las llamadas a Expreso con lo enviado y lo respondido, y los lotes (envíos y actualizaciones) con sus llamadas por código HTTP.

> El monitor actual (Streamlit) usaba `GET /events` y `GET /batches`, que ya no existen: no funciona con esta versión. En el refactor en curso (`refactor-plans/`) se reemplaza por uno nuevo que usa estos endpoints.
