# Resumen de una corrida contra la API de prueba

Corrida del 28/11/2026 con el export `remitos_2026-09-30.json` del kit del challenge (51 remitos) y la API de prueba de Expreso Andino (`expreso_api.py`), levantados con `docker compose up --build` desde un clon limpio (sin `.env`).

## Resultado

```
1st submission
   {"received": 51, "ignored": 27, "invalid": 3, "duplicates": 1, "sent": 18, "already_existed": 2, "rejected": 0, "failed": 0}
   calls to Expreso: {'create 201': 18, 'create 409': 2, 'provinces 200': 1, 'status 200': 20}
2nd submission (same export)
   {"received": 51, "ignored": 27, "invalid": 3, "duplicates": 1, "sent": 0, "already_existed": 20, "rejected": 0, "failed": 0}
   calls to Expreso: {'create 409': 20, 'provinces 200': 1, 'status 200': 20}
refresh: {'checked': 20, 'failed': 0}
shipments: 20 | unsent: 0
```

Los conteos salen de la respuesta de `POST /shipments`; las llamadas, de `GET /log?batch_id=...`.

## Cómo leerlo

De los 51 remitos del export:

| Qué pasó | Cuántos | Detalle |
| --- | --- | --- |
| No son de Expreso Andino | 27 | `RETIRA CLIENTE` (8), `Cruz del Norte` (13, con dos grafías) y `TRANSPORTE LITORAL` (6). No se validan, no se envían ni se guardan. |
| Son de Andino pero tienen datos inválidos | 3 | Código postal vacío (`R-10000477`), dirección vacía (`R-10000516`) y 0 bultos (`R-10000541`). No se envían; su motivo sale en `results` de la respuesta. |
| Repetido en el export | 1 | `R-10000507` aparece dos veces; se envía una sola vez. |
| Creados en Expreso | 18 | Respuesta `201`. |
| Ya existían en Expreso | 2 | Respuesta `409` con su `tracking_id`. Se toman como envíos existentes. |
| Rechazados o fallidos | 0 | |

Los 20 envíos que Expreso conoce quedan en la tabla `shipments` con su estado, y cada llamada a Expreso (1 de provincias, 20 de creación y 20 de estado) queda en `api_log`.

### Los casos especiales de la API de prueba

| Remito | Qué hace la API | Cómo quedó (primera llamada de creación en el log) |
| --- | --- | --- |
| `R-10000554` | Responde `503` las dos primeras veces | `201` al tercer intento (`attempts` = 3) |
| `R-10000582` | Responde `503` las dos primeras veces | `201` al tercer intento (`attempts` = 3) |
| `R-10000612` | Crea el envío pero responde `500` | `409` al segundo intento, con el `tracking_id` (`attempts` = 2): ya existía |
| `R-10000527` | Ya existe "de la corrida de ayer" | `409` con su `tracking_id` (`attempts` = 1) |

Datos de los remitos que se corrigieron antes de enviar: el peso con coma decimal (`"145,1"`), las provincias sin tilde (`Tucuman`, `Neuquen`) y las abreviadas (`CABA`, `Capital Federal`, `Bs. As.`, `BA`, `Cba`), y el servicio `NORMAL`/`URGENTE` que se envía como `standard`/`express`.

## El mismo export enviado dos veces

En el segundo envío, contra la misma instancia de Expreso, no se crea ningún envío nuevo: Expreso responde `409` para los 20, y se vuelve a consultar el estado de cada uno. La tabla `shipments` sigue teniendo 20 filas.

## Cómo reproducirlo

- `docker compose up --build` y, con los servicios levantados, enviar el export dos veces:
  ```
  curl -X POST localhost:8000/shipments -H "Content-Type: application/json" -d @data/inbox/remitos_2026-09-30.json
  ```
  Cada arranque de Docker empieza limpio (la base vive en memoria del contenedor).
- Sin Docker, `uv run python scripts/run_all.py --fresh` repite la primera corrida. El segundo envío no se ve con ese comando, porque cada ejecución levanta una API de Expreso nueva.
- Las llamadas de un envío están en `GET /log?batch_id=...`, y los envíos con su estado en `GET /shipments`.
