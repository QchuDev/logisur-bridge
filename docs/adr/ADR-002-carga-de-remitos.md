# ADR-002 · Carga de remitos: filtrar, validar y guardar solo los válidos

- Estado: parcialmente reemplazada por [ADR-005](ADR-005-envio-directo-con-eventos.md). Siguen vigentes los dos esquemas (`DeliveryNoteInput` y `DeliveryNote`). Ya no se guardan los remitos válidos: se envían directo a Expreso y se registran como eventos.
- Supuesto relacionado: [02 · Carga de remitos](../supuestos/02-carga-de-remitos.md)

## Contexto
El export trae remitos de varios transportistas, con datos sucios (peso con coma, campos vacíos, `bultos` en 0) y un `nro_remito` repetido. El puente se puede correr más de una vez por error.

## Decisión
- Dos esquemas en `app/domain/delivery_note.py`:
  - `DeliveryNoteInput` valida solo la estructura del export, leyendo las claves en español con alias.
  - `DeliveryNote` aplica las reglas de negocio de la API de Andino y convierte tipos (`"145,1"` a `Decimal`).
- `DeliveryNoteService.load()` procesa cada remito en este orden: ignora los que no son de Andino (ADR-001), descarta los que no pasan `DeliveryNote` y guarda el resto.
- La clave única es `note_number`. Un remito ya guardado no se actualiza ni se duplica.
- La respuesta cuenta cada caso: `received`, `other_carrier`, `invalid`, `duplicates` y `stored`.

## Alternativas descartadas
- **Guardar también los inválidos con su estado:** daría trazabilidad, pero se decidió guardar solo los válidos.
- **Actualizar el remito si el número ya existe:** puede pisar datos con una corrida accidental.

## Consecuencias
- Con el export de ejemplo: 51 recibidos, 27 de otro transportista, 3 inválidos, 1 duplicado y 20 guardados. Una segunda corrida guarda 0.
- Los inválidos solo se cuentan. No queda registro de cuáles son ni por qué, y la Parte 1 (punto 4) y la Parte 2 lo necesitan. Queda pendiente.
- La normalización de provincia y el mapeo de servicio a `standard` y `express` todavía no existen. Van en la transformación al formato de la API.
