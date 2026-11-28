# logisur-bridge

Puente entre LogiSur y Expreso Andino. Recibe el export diario de remitos, se queda con los que viajan por Expreso Andino, los transforma al formato de su API y crea los envíos. Guarda cada llamada a Expreso (con lo que se envió y lo que respondió, tal cual) y el estado de cada envío.

Este repositorio es la **Parte 1** del challenge (el puente). La Parte 2 (la interfaz) está en [logisur-monitor](https://github.com/QchuDev/logisur-monitor).

## Cómo correrlo

```
docker compose up --build
```

No hace falta nada más: ni `.env` ni instalar Python. Requisitos: Docker con Compose 2.20 o superior.

Levanta dos servicios:
- La API de prueba de Expreso Andino del kit del challenge, en el puerto 9000.
- El backend, en el puerto 8000. Su documentación interactiva está en `http://localhost:8000/docs`.

La API key de la API de prueba (la que figura en `docs/consigna/caso-expreso-kit/API.md`) viene puesta por defecto en `docker-compose.yml`. Para usar otra, o cambiar cualquier otra variable de `.env.example`, crear un `.env` con ella. La base de datos vive en memoria del contenedor, así que cada arranque empieza limpio, igual que la API de prueba de Expreso.

Si los puertos están ocupados, se cambian con `EXPRESO_PORT` y `BACKEND_PORT` (por ejemplo, `BACKEND_PORT=18000 docker compose up`).

### Probarlo
Con los servicios levantados, desde la raíz del repo:

```
curl -X POST localhost:8000/shipments -H "Content-Type: application/json" \
     -d @data/inbox/remitos_2026-09-30.json
curl localhost:8000/shipments
curl localhost:8000/log
```

`POST /shipments` acepta una lista de remitos, con las claves del export (en español) o con los nombres en inglés del modelo, y responde con los conteos y lo que pasó con cada remito (`results`). `GET /shipments` lista los envíos que Expreso conoce con su último estado. `GET /log` muestra cada llamada a Expreso.

### Sin Docker
Requisitos: [uv](https://docs.astral.sh/uv/) y Python 3.12 o superior (uv lo instala si falta).

```
cp .env.example .env        # y completar EXPRESO_API_KEY (la del kit: ver docs/consigna/caso-expreso-kit/API.md)
uv sync
uv run python scripts/run_all.py --fresh
```

El último comando levanta la API de prueba de Expreso (puerto 9000) y el backend (puerto 8000), envía el export, imprime lo que pasó con cada remito y el estado de los envíos, y apaga los dos servidores. Un ejemplo de su salida está en [docs/resumen-de-corrida.md](docs/resumen-de-corrida.md).

| Comando | Para qué |
| --- | --- |
| `uv run python scripts/run_all.py --fresh` | Todo, desde una base vacía |
| `uv run python scripts/run_all.py --export RUTA` | Lo mismo con otro export |
| `uv run pytest` | Los tests (no usan red ni el `.env`) |
| `uv run uvicorn app.main:app --reload` | Solo el backend, en el puerto 8000 (docs en `/docs`) |
| `python3 docs/consigna/caso-expreso-kit/expreso_api.py 9000` | Solo la API de prueba de Expreso |

Sin Docker, la base queda en `data/logisur.db` y no se borra al apagar, pero la API de prueba de Expreso sí olvida todo. Por eso las demostraciones se hacen con `--fresh`. Una base de una versión anterior (con la tabla `events`) no se abre: `--fresh` la borra.

## Cómo funciona

Por cada remito, en orden:

1. Si no es de Expreso Andino, se ignora (`ignored`). El campo `transportista` llega con variantes (`EXPRESO ANDINO `, `Exp. Andino`…); se compara por palabras, aceptando abreviaturas con punto.
2. Si no cumple las reglas, queda como inválido con su motivo (`invalid`). Un remito roto no frena a los demás.
3. Si está repetido en el export, se envía una sola vez (`duplicate`).
4. Se transforma al formato de la API: la provincia se corrige contra la lista que da Expreso y el servicio pasa a `standard` o `express`.
5. Se crea el envío. `201` es `sent`; `409` (ya existía) es `already_existed` y se toma su `tracking_id`; `422` es `rejected`; un error de servidor, tras 3 intentos, es `failed`.
6. Se consulta el estado del envío y se guarda.

**Se guarda lo que pasa con Expreso:** una fila de log por cada llamada y, por cada envío, una fila con sus datos y su último estado. Los remitos que no llegan a Expreso (otro transportista, inválidos, repetidos) solo se informan en la respuesta. Volver a enviar el mismo export no duplica nada: Expreso responde `409`.

Además de `POST /shipments`, el backend expone:
- `GET /shipments`: los envíos, con filtros (estado, provincia, servicio, búsqueda, atrasados), orden y paginación. `GET /shipments/summary`: los números del tablero.
- `POST /shipments/refresh`: vuelve a consultar a Expreso el estado de todos los envíos.
- `GET /unsent`: los remitos que Expreso rechazó o no respondió y no tienen envío.
- `GET /log` y `GET /operations`: las llamadas a Expreso, y los lotes (envíos y actualizaciones) con sus llamadas por código HTTP.

La documentación de cada módulo está en [docs/modulos/](docs/modulos/README.md), y la de cada endpoint en [docs/modulos/01-api.md](docs/modulos/01-api.md).

## Supuestos

Cada supuesto está en [docs/supuestos/](docs/supuestos/) con su duda y las decisiones que resultaron. Los principales:

- **Transportista:** una abreviatura lleva punto (`Exp.`) y es prefijo de la palabra completa. Un nombre con palabras de más (`Expreso Andino SA`) no cuenta. ([01](docs/supuestos/01-normalizacion-transportista.md))
- **Remitos repetidos o ya enviados:** el mismo `nro_remito` es el mismo envío. Si Expreso ya lo tiene, se toma su `tracking_id` sin comparar los datos. Un remito inválido no se corrige solo. ([02](docs/supuestos/02-carga-de-remitos.md))
- **Provincias:** `BA` y `Bs. As.` son la provincia de Buenos Aires, `CABA` y `Capital Federal` son la Ciudad Autónoma, `Cba` es Córdoba. Cualquier otra no se adivina. ([03](docs/supuestos/03-provincias-del-export.md))

Las decisiones de diseño, con sus alternativas, están en [docs/adr/](docs/adr/). La vigente sobre qué se guarda es el [ADR-006](docs/adr/ADR-006-log-de-llamadas-y-envios.md): el log de las llamadas a Expreso y una tabla de envíos.

## Qué cambiaría para usarlo en producción

- **Base de datos:** SQLite admite una sola escritura a la vez y no tiene migraciones. Pasaría a PostgreSQL, con migraciones (por ejemplo, Alembic).
- **Envíos grandes:** hoy la petición es síncrona y manda un remito por vez. Con miles de remitos, el envío se haría en segundo plano (una cola con un worker), con paralelismo limitado para no saturar a Expreso, y la petición devolvería el `batch_id` para seguir el avance.
- **Reintentos:** están escritos a mano. Usaría una librería probada (por ejemplo, `tenacity`), con variación aleatoria en la espera y un corte de circuito si Expreso está caído.
- **Datos que cambian:** si Expreso responde `409`, hoy no se comparan los datos. En producción conviene detectar que un remito cambió después de enviarse y avisarlo.
- **Estados:** hoy se refrescan a pedido (`POST /shipments/refresh`). Haría falta refrescarlos periódicamente, o recibir avisos de Expreso si los ofrece.
- **Seguridad:** el backend no tiene autenticación, y la API key de prueba está en `docker-compose.yml`. Pondría autenticación en nuestra API y las claves en un gestor de secretos.
- **Observabilidad:** logs estructurados con `batch_id` y `note_number`, métricas (envíos por resultado, intentos, latencias) y una política de retención del log.
- **Entrada de datos:** el export se envía a mano. Lo ideal es que el sistema de LogiSur lo entregue solo (carpeta, SFTP o una llamada directa).
- **Pruebas:** agregar pruebas de contrato contra el sandbox real de Expreso, porque los tests usan falsos.

## Parte 2

La interfaz está en [logisur-monitor](https://github.com/QchuDev/logisur-monitor). Lee los endpoints de arriba: el estado de cada envío, los remitos con problemas y su motivo, y la carga de un export o un remito suelto.

> El monitor actual (Streamlit) usaba `GET /events` y `GET /batches`, que ya no existen: no funciona con esta versión. Se reemplaza por uno nuevo (ver `refactor-plans/` del workspace).
