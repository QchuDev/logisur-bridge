# Plan de implementación: envío directo y eventos como único registro

Documento de trabajo. Describe el cambio que se planificó y se implementó después del primer diseño (guardar los remitos y enviarlos en un segundo paso). Las decisiones finales están en el [ADR-005](../adr/ADR-005-envio-directo-con-eventos.md).

## Qué se pidió

1. La carga de remitos es directa: los remitos van a la API de Expreso sin guardarse antes.
2. Se registran las operaciones y las respuestas de la API de Expreso, en la base que ya existía.
3. Cada envío devuelve un estado. Las respuestas se guardan con su `tracking_id`, como un evento más. Había que definir el formato de los eventos.
4. (Parte 2) Esa tabla la usará la Parte 2 para mostrar el estado de los envíos y para un formulario de carga.

La Parte 2 queda fuera de este plan: se siguió con la Parte 1 hasta terminarla.

## Qué cambia

| Antes | Después |
| --- | --- |
| Cargar guarda los remitos como `PENDING` y un segundo paso los envía | Una sola operación: valida y envía a Expreso |
| Tabla `delivery_notes` con el estado de cada remito | Se elimina. La única tabla es `events` |
| El estado de Expreso se consulta en vivo y no se guarda | Cada respuesta de Expreso se guarda como evento con su `tracking_id` |
| Idempotencia por `note_number` en nuestra base | La da Expreso: un `external_ref` repetido responde `409` con el `tracking_id` |

Desaparecen `DeliveryNoteRepository`, `DispatchStatus`, `DeliveryNoteService`, `DispatchService`, `StatusService`, el endpoint de envío, el de estado y las excepciones de lote.

## Diseño

```
POST /shipments (lista de remitos)
        │
        ▼
 ShipmentService.submit
   ¿Andino?            no -> IGNORED
   ¿cumple las reglas? no -> INVALID
   ¿repetido?          sí -> DUPLICATE
   POST /v1/shipments  201 -> SENT
                       409 -> ALREADY_EXISTED
                       422 -> REJECTED
                       5xx -> FAILED
   GET /v1/shipments/{id}  (SENT, ALREADY_EXISTED)
                       200 -> STATUS_CHECKED
                       falla -> STATUS_CHECK_FAILED
        │
        ▼
 BATCH_FINISHED
```

Capas, con la dependencia hacia abajo: controllers (solo HTTP), `ShipmentService` (orquesta, depende de la interfaz `ShipmentGateway`), `ExpresoClient` (implementa el gateway) y `EventRepository` (persistencia).

### Formato del evento
Una sola tabla `events`, solo de agregado.

| Columna | Contenido |
| --- | --- |
| `id` | Número creciente: define el orden |
| `batch_id` | La operación que lo generó |
| `occurred_at` | Fecha y hora en UTC, ISO 8601 |
| `type` | Tipo de evento |
| `note_number` | El `external_ref`; puede estar vacío |
| `tracking_id` | El de Expreso, con índice |
| `shipment_status` | `CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`; solo en `STATUS_CHECKED` |
| `detail` | JSON con un formato fijo por tipo |

El detalle de cada tipo y su `detail` está en [docs/modulos/02-dominio.md](../modulos/02-dominio.md).

### Prácticas incluidas
- Los eventos de cada remito se registran juntos, en una transacción.
- SQLite con `WAL` y `busy_timeout`, para que una lectura no bloquee una escritura.
- Fechas en UTC con zona horaria explícita.
- Si no se pueden leer las provincias de Expreso, cada remito a enviar queda como `FAILED` y el lote igual se cierra.
- Dentro de un mismo envío se deduplica por número de remito.

### Consecuencias aceptadas
- No hay cola de pendientes: un remito que falló se reintenta volviendo a enviar el export.
- Reenviar un export repite todas las llamadas.
- La API de prueba de Expreso olvida todo al reiniciar y nuestra base no: para demostraciones, `--fresh`.
- La base anterior se borra: no hay migraciones.

## Decisiones tomadas durante la planificación

| Pregunta | Decisión |
| --- | --- |
| ¿Consultar el estado apenas se crea el envío, o solo en un refresco? | Ambos. Solo se implementó la consulta al crear; el refresco quedó para la Parte 2. |
| Si Expreso responde `409`, ¿qué se hace? | Se toma como éxito: se guarda `ALREADY_EXISTED` con el `tracking_id` que devolvió y se consulta su estado. Expreso decide qué existe; no se saltean localmente los ya enviados. |
| ¿Se renombran las rutas a `/shipments` y se borra la base? | Sí. |
| ¿Se construye algo de la Parte 2? | No, por ahora. |

## Tareas y estado

Un commit por tarea, con push.

| # | Tarea | Estado | Commit |
| --- | --- | --- | --- |
| 1 | Nuevo modelo de eventos y repositorio | Hecha | `ae9ec29` (más la documentación en `59c96ac`) |
| 2 | Cliente que devuelve la respuesta completa, y el gateway | Hecha | `7a38993` |
| 3 | Envío directo (`ShipmentService.submit`) y `POST /shipments` | Hecha | `cea46bd` |
| 4 | Documentación, ADR-005 y supuestos | Hecha | `2fbeb8e` |
| 5 | README y resumen de una corrida | Hecha | `e22b073` |

### Task 1: nuevo modelo de eventos y repositorio
- **Objetivo:** que `events` guarde el formato definido, listo para guardar y leer.
- **Guía:** columnas `tracking_id` y `shipment_status`, índices, fechas en UTC, `WAL`, un modelo de Pydantic por tipo de `detail`, y `add_many` transaccional.
- **Pruebas:** guardar y leer cada tipo, orden, atomicidad de `add_many`, validación de la forma de cada evento.

### Task 2: cliente con la respuesta completa y el gateway
- **Objetivo:** poder registrar lo que Expreso respondió, no solo interpretarlo.
- **Guía:** `ApiResult` con el cuerpo, `http_status`, `attempts` y la respuesta cruda. El `Protocol` `ShipmentGateway` con `get_provinces`, `create_shipment` y `get_shipment_status`. El cliente no lanza excepciones por errores HTTP.
- **Pruebas:** con un transporte falso: `201`, `409`, `422`, `503` con reintento, `500` seguido de `409`, errores de conexión y respuestas con forma inesperada.

### Task 3: envío directo y `POST /shipments`
- **Objetivo:** validar, enviar y registrar todo en una sola operación.
- **Guía:** `ShipmentService.submit` filtra, valida, deduplica, transforma, crea el envío, consulta su estado y registra los eventos de cada remito, cerrando con `BATCH_FINISHED`. Se elimina todo el código de remitos guardados.
- **Pruebas:** un test por tipo de evento, idempotencia, Expreso caído, un proceso interrumpido, y el flujo con el export (27 `IGNORED`, 3 `INVALID`, 1 `DUPLICATE`, 20 envíos).

### Task 4: documentación
- **Objetivo:** que el diseño quede explicado.
- **Guía:** documentación por módulo, ADR-005 (reemplaza al ADR-004 y en parte al ADR-002), el supuesto 02 reescrito y el supuesto 03 sobre las provincias.

### Task 5: entregables de la Parte 1
- **Objetivo:** cerrar lo que pide la consigna.
- **Guía:** README (cómo correr con un comando, supuestos, qué cambiar en producción) y el resumen de una corrida contra la API de prueba.

## Queda para la Parte 2
- Refrescar el estado de los envíos ya creados (`POST /shipments/refresh`).
- Leer el estado actual de cada envío (`GET /shipments`) y su historia (`GET /shipments/{tracking_id}/events`).
- Consultar eventos con filtros (`GET /events`).
- La interfaz: tablero de envíos, panel de problemas y formulario de carga. El formulario puede usar `POST /shipments` con un solo remito.

El formato de eventos ya deja listas las columnas y los índices que esas lecturas necesitan.
