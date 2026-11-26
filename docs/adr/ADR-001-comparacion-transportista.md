# ADR-001 · Comparación del transportista por tokens y abreviaturas

- Estado: aceptada
- Supuesto relacionado: [01 · Normalización del transportista](../supuestos/01-normalizacion-transportista.md)

## Contexto
El export trae 5 variantes de Expreso Andino: `EXPRESO ANDINO`, `Expreso Andino`, `EXPRESO ANDINO ` (espacio final), `expreso andino` y `Exp. Andino`. Hay que filtrar solo esos remitos sin incluir otros transportistas (`Cruz del Norte`, `TRANSPORTE LITORAL`, `RETIRA CLIENTE`).

## Decisión
Comparar por palabras contra el nombre canónico `expreso andino`, con una función propia y sin dependencias:

1. Pasar a minúsculas, quitar tildes, colapsar espacios y separar después de cada `.`.
2. Ambos nombres deben tener la misma cantidad de palabras.
3. Cada par de palabras coincide si es igual, o si la del export termina en `.` y es prefijo de la canónica (`exp.` ↔ `expreso`).

Implementación: `src/logisur_bridge/carrier_matching.py` (`is_same_carrier`).

## Alternativas descartadas
- **Similitud difusa** (`rapidfuzz`, `thefuzz`): agrega una dependencia y un umbral arbitrario, y no garantiza que `Exp. Andino` entre y `Cruz del Norte` no.
- **Lista fija de variantes**: no cubre variantes nuevas como `Exp.Andino`.

## Consecuencias
- Reconoce las 5 variantes del export (24 remitos) y rechaza los otros transportistas (27 remitos).
- Rechaza nombres con palabras extra, como `Expreso Andino SA`. Si aparecen en producción, hay que ampliar la regla.
