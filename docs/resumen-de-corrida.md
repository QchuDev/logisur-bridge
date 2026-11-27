# Resumen de una corrida contra la API de prueba

Corrida del 27/11/2026 con el export `remitos_2026-09-30.json` del kit del challenge (51 remitos) y la API de prueba de Expreso Andino (`expreso_api.py`).

```
uv run python scripts/run_all.py --fresh
```

## Resultado

```
== Submit (remitos_2026-09-30.json) ==
received=51  ignored=27  invalid=3  duplicates=1  sent=18  already_existed=2  rejected=0  failed=0

== Log of batch 0ea16119af30451c8988e70503fe0551 ==
finished: yes
  IGNORED             27
      RETIRA CLIENTE: 8
      Cruz del Norte: 7
      TRANSPORTE LITORAL: 6
      CRUZ DEL NORTE: 6
  INVALID             3
      R-10000477  recipient.zip_code: String should have at least 1 character
      R-10000516  recipient.street: String should have at least 1 character
      R-10000541  packages: Input should be greater than or equal to 1
  DUPLICATE           1
      R-10000507  repeated, first at position 14
  SENT                18
  ALREADY_EXISTED     2
      R-10000527  tracking_id AND5A8C356E
      R-10000612  tracking_id ANDA184CDD3
  STATUS_CHECKED      20

== Shipment status according to Expreso ==
  IN_TRANSIT    8
  DELIVERED     7
  CREATED       3
  EXCEPTION     2
      R-10000527  AND5A8C356E  (estimated 2026-10-06)
      R-10000572  ANDCCF97549  (estimated 2026-10-03)
```

## Cómo leerlo

De los 51 remitos del export:

| Qué pasó | Cuántos | Detalle |
| --- | --- | --- |
| No son de Expreso Andino | 27 | `RETIRA CLIENTE` (8), `Cruz del Norte` (13, con dos grafías) y `TRANSPORTE LITORAL` (6). No se validan ni se envían. |
| Son de Andino pero tienen datos inválidos | 3 | Código postal vacío (`R-10000477`), dirección vacía (`R-10000516`) y 0 bultos (`R-10000541`). No se envían. Quedan registrados con su motivo y el remito crudo. |
| Repetido en el export | 1 | `R-10000507` aparece dos veces; se envía una sola vez. |
| Creados en Expreso | 18 | Respuesta `201`. |
| Ya existían en Expreso | 2 | Respuesta `409` con su `tracking_id`. Se toman como envíos existentes. |
| Rechazados o fallidos | 0 | |

Los 20 envíos que Expreso conoce (creados más ya existentes) tienen su estado registrado (`STATUS_CHECKED`).

### Los casos especiales de la API de prueba

| Remito | Qué hace la API | Cómo quedó |
| --- | --- | --- |
| `R-10000554` | Responde `503` las dos primeras veces | `SENT`, `201` al tercer intento |
| `R-10000582` | Responde `503` las dos primeras veces | `SENT`, `201` al tercer intento |
| `R-10000612` | Crea el envío pero responde `500` | `ALREADY_EXISTED`: el segundo intento recibe `409` con el `tracking_id` (`attempts` = 2) |
| `R-10000527` | Ya existe "de la corrida de ayer" | `ALREADY_EXISTED`: `409` con su `tracking_id` |

Datos de los remitos que se corrigieron antes de enviar: el peso con coma decimal (`"145,1"`), las provincias sin tilde (`Tucuman`, `Neuquen`) y las abreviadas (`CABA`, `Capital Federal`, `Bs. As.`, `BA`, `Cba`), y el servicio `NORMAL`/`URGENTE` que se envía como `standard`/`express`.

## El mismo export enviado dos veces

Contra una misma instancia de la API de Expreso, se envió el mismo export dos veces seguidas:

```
1st submission
   {"received": 51, "ignored": 27, "invalid": 3, "duplicates": 1, "sent": 18, "already_existed": 2, "rejected": 0, "failed": 0}
   events by type: {"ALREADY_EXISTED": 2, "DUPLICATE": 1, "IGNORED": 27, "INVALID": 3, "SENT": 18, "STATUS_CHECKED": 20} | finished: True
2nd submission (same export)
   {"received": 51, "ignored": 27, "invalid": 3, "duplicates": 1, "sent": 0, "already_existed": 20, "rejected": 0, "failed": 0}
   events by type: {"ALREADY_EXISTED": 20, "DUPLICATE": 1, "IGNORED": 27, "INVALID": 3, "STATUS_CHECKED": 20} | finished: True
```

En el segundo envío no se crea ningún envío nuevo: Expreso responde `409` para los 20, y se registra el estado de cada uno otra vez.

## Cómo reproducirlo

- `uv run python scripts/run_all.py --fresh` repite la primera corrida.
- El segundo envío contra la misma instancia no se ve con ese comando: cada ejecución levanta una API de Expreso nueva, que olvida todo al apagarse. Para verlo hay que levantar la API de prueba y el backend a mano (comandos en el [README](../README.md)) y enviar el export dos veces con `POST /shipments`.
- El log completo de un lote está en `GET /batches/{batch_id}`.
