# ADR-005 · Envío directo a Expreso y eventos como único registro

- Estado: reemplazada por [ADR-006](ADR-006-log-de-llamadas-y-envios.md). Se conserva como historia: ya no hay eventos; se guarda el log de las llamadas a Expreso y una tabla de envíos.
- Reemplaza: [ADR-004](ADR-004-carga-y-envio-separados.md) y la parte de [ADR-002](ADR-002-carga-de-remitos.md) que decide guardar los remitos válidos.
- Supuesto relacionado: [02 · Carga de remitos](../supuestos/02-carga-de-remitos.md)

## Contexto
La solución anterior guardaba los remitos válidos en una tabla (`delivery_notes`) con un estado (`PENDING`, `SENT`, `REJECTED`) y los enviaba a Expreso en un segundo paso. Eso duplicaba información que Expreso ya tiene (qué envíos existen), obligaba a mantener el estado de cada remito alineado con los eventos, y dejaba la Parte 2 con dos fuentes de datos.

Lo que se necesita es crear los envíos en Expreso, saber qué pasó con cada remito y con cada respuesta de la API, y que la Parte 2 pueda leer el estado de los envíos de un solo lugar.

## Decisión
- **Los remitos se envían directo.** `POST /shipments` valida cada remito, crea su envío en Expreso, consulta su estado y registra el resultado, todo en la misma petición. No se guarda ningún remito.
- **La única tabla es `events`**, solo de agregado. Cada evento lleva `batch_id`, `occurred_at` (UTC), `type`, `note_number`, `tracking_id`, `shipment_status` y un `detail` en JSON con un formato fijo por tipo (ver [02-dominio.md](../modulos/02-dominio.md)).
- **Se registra todo lo que pasa**, en un evento por remito y operación:
  - Antes de llamar a Expreso: `IGNORED`, `INVALID` y `DUPLICATE`.
  - La respuesta al crear el envío: `SENT` (`201`), `ALREADY_EXISTED` (`409`), `REJECTED` (`422`, o provincia que no se reconoce) y `FAILED` (error de servidor o sin conexión).
  - La respuesta a la consulta de estado: `STATUS_CHECKED` (con el estado en `shipment_status`) y `STATUS_CHECK_FAILED`.
  - El cierre: `BATCH_FINISHED`, con los conteos.
- **Cada evento con llamada a Expreso guarda** lo que se envió, lo que respondió tal cual, el código HTTP y los intentos. El `tracking_id` es una columna con índice.
- **Los conteos de un lote se calculan** contando eventos. Nunca se guardan por separado.
- **Los eventos de un remito se registran juntos, en una transacción,** apenas se termina con él. Si el proceso se corta, queda lo ya hecho y el lote sin `BATCH_FINISHED`.
- **La idempotencia la da Expreso.** Un `external_ref` repetido responde `409` con el `tracking_id` existente, y el servicio lo trata como un envío existente. Dentro de un mismo envío se deduplica por número de remito.
- **El servicio depende de una interfaz** (`ShipmentGateway`), no del cliente HTTP. El cliente devuelve siempre un resultado con el código HTTP, los intentos y la respuesta cruda, sin lanzar excepciones por errores HTTP.
- **Sin provincias no se envía:** si no se puede leer `GET /v1/provinces`, cada remito a enviar queda como `FAILED` y el lote igual se cierra.

## Alternativas descartadas
- **Guardar los remitos con un estado (ADR-004):** exigía mantener la tabla y los eventos alineados, y Expreso ya es la fuente de verdad de qué envíos existen.
- **Una tabla aparte para las respuestas de Expreso:** el evento ya es el registro con el `tracking_id`, y tener dos tablas obligaría a unirlas para reconstruir la historia.
- **Saltear localmente los remitos ya enviados:** ahorraría llamadas, pero si Expreso perdiera un envío, no se reenviaría nunca. Mejor que decida Expreso con el `409`.

## Consecuencias
- **No hay cola de pendientes.** Un remito que falló se reintenta volviendo a enviar el export: los que ya existen dan `409` y solo se crean los que faltan.
- **Reenviar un export repite todas las llamadas** (una por remito, más la de estado). Con 20 remitos no importa; con miles habría que paralelizar o pasarlo a segundo plano.
- **No se comparan los datos:** el mismo número con datos distintos devuelve `409` y se toma como el mismo envío.
- **La API de prueba de Expreso olvida todo al reiniciar y nuestra base no.** Los `tracking_id` de eventos viejos pueden apuntar a envíos que esa instancia ya no conoce. Para una demostración limpia se usa `scripts/run_all.py --fresh`.
- **La base anterior no sirve:** cambió la estructura de `events` y no hay migraciones. Hay que borrar `data/logisur.db`; el repositorio lo avisa con un mensaje claro.
- **Quedan para la Parte 2** (no se construyeron): refrescar los estados de los envíos ya creados, y la lectura del estado actual de cada envío. El formato de eventos ya deja las columnas y los índices necesarios (`tracking_id`, `shipment_status`).
