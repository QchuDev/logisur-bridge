# 02 · Carga de remitos

## Duda
¿Cómo se evita duplicar envíos si alguien corre el puente de nuevo, y qué se hace con los remitos que fallan o que traen datos malos?

## Suposición
- Solo interesan los remitos de Expreso Andino que cumplen las reglas de la API del expreso. El resto se registra pero no se envía.
- Un mismo `nro_remito` es el mismo envío. Si Expreso responde que ya existe (`409`), es el mismo y se toma su `tracking_id`, aunque los datos del remito hayan cambiado.
- Un número repetido dentro del mismo export es el mismo remito y se envía una sola vez.
- Un remito inválido no se corrige automáticamente: queda registrado con su motivo.
- Un remito que falla por un error de Expreso se reintenta volviendo a enviar el export.

## Decisiones resultantes
- [ADR-005 · Envío directo a Expreso y eventos como único registro](../adr/ADR-005-envio-directo-con-eventos.md)
- [ADR-002 · Carga de remitos: filtrar, validar y guardar solo los válidos](../adr/ADR-002-carga-de-remitos.md) (los esquemas de entrada y de dominio)
- [ADR-003 · Estructura plana en capas con FastAPI y SQLite](../adr/ADR-003-estructura-en-capas.md)
