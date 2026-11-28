# 03 · Provincias del export

## Duda
Expreso exige el nombre exacto de la provincia, y el export trae variantes (`Tucuman`, `CABA`, `Capital Federal`, `Bs. As.`, `BA`, `Cba`). ¿Cómo se interpretan?

## Suposición
- Las diferencias de tildes, mayúsculas y espacios no cambian la provincia (`Tucuman` es Tucumán).
- `CABA` y `Capital Federal` son la Ciudad Autónoma de Buenos Aires.
- `BA` y `Bs. As.` son la provincia de Buenos Aires. Los remitos del export con `BA` son de localidades del conurbano, como Pilar, que están en la provincia.
- `Cba` es Córdoba.
- Cualquier otro valor que no coincida con la lista de Expreso se rechaza: no se adivina.

## Decisiones resultantes
- Los alias están en `app/config/rules.py` y los aplica `app/adapters/expreso/mapper.py`; cada uno se comprueba contra la lista que devuelve `GET /v1/provinces`. Ver [06-reglas-de-negocio.md](../modulos/06-reglas-de-negocio.md).
