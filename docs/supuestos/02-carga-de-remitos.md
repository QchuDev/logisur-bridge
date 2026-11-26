# 02 · Carga de remitos

## Duda
¿Qué remitos se guardan al recibir el export y cómo se evita duplicarlos si alguien corre el puente de nuevo?

## Suposición
- Solo interesan los remitos de Expreso Andino que cumplen las reglas de la API del expreso. El resto no se guarda.
- `nro_remito` identifica un remito. Si llega uno ya guardado, es el mismo y no se vuelve a guardar, aunque los datos difieran.
- Un remito inválido no se corrige automáticamente.

## Decisiones resultantes
- [ADR-002 · Carga de remitos: filtrar, validar y guardar solo los válidos](../adr/ADR-002-carga-de-remitos.md)
- [ADR-003 · Estructura plana en capas con FastAPI y SQLite](../adr/ADR-003-estructura-en-capas.md)
