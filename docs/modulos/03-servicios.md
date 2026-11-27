# 03 · Servicios

La lógica del puente. Usan los repositorios, el cliente de Expreso y las reglas de negocio, y no saben nada de HTTP.

## `DeliveryNoteService` (carga)
Archivo: `app/services/delivery_note_service.py`.

`load(inputs)` abre un lote nuevo (un `batch_id` aleatorio) y procesa cada remito en este orden:

1. **¿Es Expreso Andino?** Se compara con `is_same_carrier`. Si no lo es, evento `IGNORED` y se sigue con el siguiente. No se valida.
2. **¿Cumple las reglas?** Se llama a `to_delivery_note()`. Si falla, evento `INVALID` con los errores y el remito crudo. No se guarda.
3. **¿Ya estaba guardado?** El repositorio guarda por `note_number`. Si ya existía, evento `DUPLICATE` y el remito guardado no se modifica.
4. Si no, se guarda como `PENDING` y se registra `STORED`.

Devuelve un `LoadResult` con el `batch_id` y los conteos.

**Idempotencia:** cargar el mismo export dos veces no guarda nada nuevo. La segunda vez todos los válidos salen como `DUPLICATE`.

## `DispatchService` (envío)
Archivo: `app/services/dispatch_service.py`.

`dispatch(batch_id)`:

1. Comprueba el lote. Si no existe lanza `BatchNotFoundError`. Si ya terminó, `BatchAlreadyFinishedError`.
2. Lee los remitos `PENDING`. Incluye los que quedaron pendientes en lotes anteriores: sus eventos se registran en este lote.
3. Si hay pendientes, lee la lista de provincias de Expreso, una sola vez. Si no se puede leer, el error sube y **el lote queda abierto**.
4. Por cada remito transforma al formato de la API y lo envía:

| Resultado | Estado del remito | Evento |
| --- | --- | --- |
| Provincia que no se reconoce | `REJECTED`, sin llamar a la API | `REJECTED` con el motivo |
| `201` creado | `SENT` con su `tracking_id` | `SENT` |
| `409` ya existía | `SENT` con el `tracking_id` que devolvió Expreso | `ALREADY_EXISTED` |
| `422` datos rechazados | `REJECTED` con el motivo | `REJECTED` con los campos |
| Error de servidor tras los reintentos | sigue `PENDING` | `FAILED` |

5. Registra `BATCH_FINISHED` con los conteos del lote y devuelve un `DispatchResult`.

**Por qué un `409` cuenta como enviado:** significa que Expreso ya tiene ese envío, por una corrida anterior o porque se perdió la respuesta de una petición que sí lo creó. Es el caso de `R-10000612`, que crea el envío pero responde `500`: el reintento recibe un `409` con el `tracking_id`.

**Idempotencia:** solo se toman los `PENDING`. Un remito `SENT` o `REJECTED` no se vuelve a enviar.
