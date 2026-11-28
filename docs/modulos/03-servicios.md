# 03 · Servicios

La lógica del puente. Usan el repositorio de eventos, la interfaz `ShipmentGateway` (ver [05-cliente-expreso.md](05-cliente-expreso.md)) y las reglas de negocio, y no saben nada de HTTP.

## `ShipmentService`
Archivo: `app/services/shipment_service.py`.

Toma los remitos de un export y crea sus envíos en Expreso. **No guarda remitos:** lo único que se guarda son los eventos. Quien sabe qué envíos existen es Expreso.

`submit(notes)` recibe los remitos como llegaron (dicts, sin validar), abre un lote nuevo (un `batch_id` aleatorio) y procesa cada uno, en orden. Los eventos de cada remito se registran juntos, en una transacción, apenas termina con él. Devuelve un `SubmitResult` con los conteos y un `NoteResult` por remito.

### Qué pasa con cada remito
0. **¿Es un objeto?** Si no lo es (un texto, un número…), evento `INVALID` con el error `not_an_object`.
1. **¿Es Expreso Andino?** Se lee el transportista del remito (`transportista` o `carrier`). Si no está o no es un texto, `INVALID` con `carrier`. Si no es Expreso Andino (`is_same_carrier`), evento `IGNORED` con el transportista original, y no se valida nada más.
2. **¿Cumple las reglas?** Se valida con `DeliveryNote`. Si falla, evento `INVALID` con los errores (campo, código y mensaje) y el remito crudo.
3. **¿Ya apareció en este mismo envío?** Si el número está repetido, evento `DUPLICATE` con la posición de la primera aparición. Solo se envía la primera.
4. **Provincias:** se leen de Expreso una vez por envío (`functools.cache` sobre el gateway) y se recuerda el resultado, también si falló.
5. **Transformación:** se arma el cuerpo de `POST /v1/shipments`.
6. **Creación del envío** y su resultado:

| Respuesta de Expreso | Evento | Se consulta el estado |
| --- | --- | --- |
| No se pudieron leer las provincias | `FAILED` con `provinces_unavailable`, sin llamar a Expreso | no |
| Provincia que no se reconoce | `REJECTED` con el motivo, sin llamar a Expreso | no |
| `201` creado | `SENT` con su `tracking_id` | sí |
| `409` ya existía | `ALREADY_EXISTED` con el `tracking_id` que devolvió Expreso | sí |
| `422` datos rechazados | `REJECTED` con los campos y mensajes | no |
| Error de servidor tras los reintentos, o sin conexión | `FAILED` | no |

7. **Consulta de estado**, solo para los envíos que Expreso conoce (`SENT` y `ALREADY_EXISTED`): `STATUS_CHECKED` con el estado (`CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`) y la fecha estimada, o `STATUS_CHECK_FAILED` si la consulta falla. Que falle la consulta no cambia que el envío existe.

Al terminar se registra `BATCH_FINISHED` con los conteos del lote. Devuelve un `SubmitResult`.

Cada evento con llamada a Expreso guarda lo que se envió, lo que se respondió tal cual, el código HTTP y los intentos. El formato está en [02-dominio.md](02-dominio.md).

### Idempotencia y reintentos
- **Reenviar el mismo export no duplica nada.** Expreso responde `409` para cada `external_ref` que ya tiene, junto con su `tracking_id`. El servicio lo trata como un envío existente, no como un error.
- **Un `409` es un éxito.** Significa que Expreso ya tiene ese envío, por un envío anterior o porque se perdió la respuesta de una petición que sí lo creó. Es el caso de `R-10000612`, que crea el envío pero responde `500`: el reintento recibe un `409` con el `tracking_id`.
- **No hay cola de pendientes.** Un remito que falló (`FAILED`) se reintenta volviendo a enviar el export: los que ya existen dan `409` y solo se crean los que faltan.
- **No se comparan los datos.** Si el mismo número llegara con datos distintos, Expreso responde `409` y se trata como el mismo envío.

### Si el proceso se interrumpe
Los eventos de cada remito ya registrados se conservan, y el lote queda **sin** `BATCH_FINISHED`. Se puede ver con `GET /batches/{batch_id}` (`finished: false`).

### Limitaciones
- Procesa los remitos de a uno, y por cada envío creado hace una llamada más para consultar su estado. Con 20 remitos no importa. Con miles habría que paralelizar o pasarlo a segundo plano.
- La interfaz no puede consultar el estado más tarde: esa operación (refrescar los estados) todavía no existe.
