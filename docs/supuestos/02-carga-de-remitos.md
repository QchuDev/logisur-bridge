# 02 · Carga de remitos

## Duda
¿Cómo se evita duplicar envíos si alguien corre el puente de nuevo, y qué se hace con los remitos que fallan o que traen datos malos?

## Suposición
- Solo interesan los remitos de Expreso Andino que cumplen las reglas de la API del expreso. El resto no se envía ni se guarda: se informa en la respuesta de la carga, con su motivo.
- Un mismo `nro_remito` es el mismo envío. Si Expreso responde que ya existe (`409`), es el mismo y se toma su `tracking_id`, aunque los datos del remito hayan cambiado.
- Un número repetido dentro del mismo export es el mismo remito y se envía una sola vez.
- Un remito inválido no se corrige automáticamente, y no frena a los demás: se informa con su motivo.
- Un remito que falla por un error de Expreso se reintenta volviendo a enviar el export.

## Decisiones resultantes
- [ADR-006 · Log de las llamadas a Expreso y una tabla de envíos](../adr/ADR-006-log-de-llamadas-y-envios.md)
- [ADR-003 · Estructura plana en capas con FastAPI y SQLite](../adr/ADR-003-estructura-en-capas.md)
- Reemplazadas, como historia: [ADR-002](../adr/ADR-002-carga-de-remitos.md), [ADR-004](../adr/ADR-004-carga-y-envio-separados.md) y [ADR-005](../adr/ADR-005-envio-directo-con-eventos.md).
