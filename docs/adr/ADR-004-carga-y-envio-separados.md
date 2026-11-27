# ADR-004 · Carga y envío a Expreso Andino como pasos separados

- Estado: reemplazada por [ADR-005](ADR-005-envio-directo-con-eventos.md). Se conserva como historia: los remitos ya no se guardan ni hay un paso de envío aparte.
- Supuesto relacionado: ninguno
## Contexto
Hay que cargar los remitos en la API de Expreso Andino. El puente puede correrse más de una vez, y la API puede fallar (`503`, `500`), rechazar datos (`422`) o responder `409` si el envío ya existe.

## Decisión
- **Dos pasos separados.** `POST /delivery-notes` solo valida y guarda. Un segundo endpoint, todavía sin construir, enviará a Expreso lo que esté pendiente.
- **Estado por remito** en la tabla `delivery_notes`:
  - `status`: `PENDING`, `SENT` o `REJECTED` (enum `DispatchStatus`, por defecto `PENDING`).
  - `tracking_id`: lo que devuelve Expreso al crear el envío.
  - `attempts` y `last_error`: cantidad de intentos y último error.
  - `updated_at`: último cambio.
- **El envío toma solo los `PENDING`**, así que correrlo de nuevo no reenvía lo que ya está `SENT` o `REJECTED`.
- **DTOs de la respuesta de Expreso** en `app/domain/dto.py`: `ShipmentCreatedResponse` (201), `DuplicateShipmentResponse` (409), `ValidationErrorResponse` con `FieldError` (422), `ErrorResponse` (errores genéricos), `ShipmentSearchResponse` y `ShipmentStatusResponse` con su enum de estados.

## Alternativas descartadas
- **Un flush que reenvíe todo lo almacenado:** sin estado depende de los `409` de Expreso para no duplicar, y no registra qué pasó con cada remito.
- **Enviar durante la carga:** una falla de Expreso dejaría la carga a medias y no se podría reintentar sin volver a subir el export.

## Consecuencias
- Hay que cambiar la base de datos existente: la tabla vieja no tiene las columnas nuevas y `CREATE TABLE IF NOT EXISTS` no las agrega. En desarrollo basta con borrar `data/logisur.db` y volver a cargar el export.
- Pendiente de construir: el cliente HTTP de Expreso, el endpoint de envío y los métodos del repositorio para actualizar el estado.
- Reglas previstas para el envío:
  - `422`: el remito queda `REJECTED` con el motivo en `last_error`.
  - `500` y `503`: se reintenta, y si sigue fallando queda `PENDING`.
  - `409`: se toma el `tracking_id` de la respuesta y el remito queda `SENT`.
- Pendiente de decidir:
  - Si los remitos inválidos se guardan como `REJECTED` con su motivo, o se registran aparte.
  - Si el envío es síncrono o en segundo plano.
- Antes de enviar hace falta normalizar la provincia y mapear el servicio a `standard` o `express`.
