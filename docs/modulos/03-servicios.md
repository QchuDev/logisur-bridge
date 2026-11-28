# 03 · Servicios

La lógica del puente. Usan el almacén (`Store`), la interfaz `ShipmentGateway` (ver [05-cliente-expreso.md](05-cliente-expreso.md)) y las reglas de negocio, y no saben nada de HTTP.

## `ShipmentService`
Archivo: `app/services/shipment_service.py`.

Toma los remitos de un export y crea sus envíos en Expreso. **No guarda remitos:** se guarda cada llamada a Expreso (el log) y los envíos que Expreso conoce con su estado. Quien sabe qué envíos existen es Expreso.

`submit(notes)` recibe los remitos como llegaron (dicts, sin validar), abre un lote nuevo (un `batch_id` aleatorio) y procesa cada uno, en orden. Las llamadas de cada remito se registran juntas, en una transacción, apenas termina con él. Devuelve un `SubmitResult` con los conteos y un `NoteResult` por remito.

### Qué pasa con cada remito
0. **¿Es un objeto?** Si no lo es (un texto, un número…), `invalid` con el error `not_an_object`.
1. **¿Es Expreso Andino?** Se lee el transportista del remito (`transportista` o `carrier`). Si no está o no es un texto, `invalid` con `carrier`. Si no es Expreso Andino (`is_same_carrier`), `ignored`, y no se valida nada más.
2. **¿Cumple las reglas?** Se valida con `DeliveryNote`. Si falla, `invalid` con los errores (campo, código y mensaje).
3. **¿Ya apareció en este mismo envío?** Si el número está repetido, `duplicate`. Solo se envía la primera aparición.
4. **Provincias:** se leen de Expreso una vez por envío, y solo si hay algún remito para enviar. Esa llamada se registra en el log (`action = provinces`). El resultado se recuerda, también si falló (`functools.cache`).
5. **Transformación:** el gateway arma el cuerpo de `POST /v1/shipments` (`build_payload`). Si la provincia no se reconoce, `UnknownProvince`.
6. **Creación del envío** y su resultado:

| Respuesta de Expreso | Resultado del remito | Se consulta el estado | Va al log |
| --- | --- | --- | --- |
| No se pudieron leer las provincias | `failed` con `provinces_unavailable` | no | solo la llamada a provincias |
| Provincia que no se reconoce | `rejected` con `unknown_province` | no | no (no hubo llamada) |
| `201` creado | `sent` con su `tracking_id` | sí | sí |
| `409` ya existía | `already_existed` con el `tracking_id` que devolvió Expreso | sí | sí |
| `422` datos rechazados | `rejected` con los campos que Expreso rechazó | no | sí |
| Error de servidor tras los reintentos, o sin conexión | `failed` con el motivo | no | sí |

7. **Consulta de estado**, solo para los envíos que Expreso conoce (`sent` y `already_existed`): se registra en el log y actualiza el estado del envío. Que falle la consulta no cambia que el envío existe: queda sin estado hasta el próximo `refresh`.

Las llamadas que cambian los envíos y el log se escriben juntas (ver [04-persistencia.md](04-persistencia.md)). Cada llamada guarda lo que se envió, lo que se respondió tal cual, el código HTTP y los intentos.

`refresh()` vuelve a consultar el estado de cada envío guardado, registra cada consulta en el log y actualiza su estado. Devuelve cuántos se pudieron consultar (`checked`) y cuántos no (`failed`). El estado anterior sigue en el log.

### Idempotencia y reintentos
- **Reenviar el mismo export no duplica nada.** Expreso responde `409` para cada `external_ref` que ya tiene, junto con su `tracking_id`. El servicio lo trata como un envío existente, no como un error.
- **Un `409` es un éxito.** Significa que Expreso ya tiene ese envío, por un envío anterior o porque se perdió la respuesta de una petición que sí lo creó. Es el caso de `R-10000612`, que crea el envío pero responde `500`: el reintento recibe un `409` con el `tracking_id`.
- **No hay cola de pendientes.** Un remito que falló (`failed`) se reintenta volviendo a enviar el export: los que ya existen dan `409` y solo se crean los que faltan.
- **No se comparan los datos.** Si el mismo número llegara con datos distintos, Expreso responde `409` y se trata como el mismo envío.

### Si el proceso se interrumpe
Lo ya registrado se conserva. No hay forma de saber que un lote quedó a medias: un lote es solo el `batch_id` de sus filas del log.

### Limitaciones
- Procesa los remitos de a uno, y por cada envío creado hace una llamada más para consultar su estado. Con 20 remitos no importa. Con miles habría que paralelizar o pasarlo a segundo plano.
- Dos `refresh` a la vez hacen las consultas dos veces; no hay control de concurrencia.
- Lo que no llega a Expreso (otro transportista, inválidos, repetidos) solo está en la respuesta de `POST /shipments`: si no se guarda en ese momento, no se puede volver a ver.
