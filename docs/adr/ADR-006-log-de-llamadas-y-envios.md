# ADR-006 · Log de las llamadas a Expreso y una tabla de envíos

- Estado: aceptada
- Reemplaza: [ADR-005](ADR-005-envio-directo-con-eventos.md) (los eventos como único registro), lo que quedaba vigente de [ADR-002](ADR-002-carga-de-remitos.md) (los dos esquemas del remito) y las carpetas de [ADR-003](ADR-003-estructura-en-capas.md).
- Supuesto relacionado: [02 · Carga de remitos](../supuestos/02-carga-de-remitos.md)

## Contexto
La aplicación es sencilla: cargar remitos en Expreso Andino y ver qué pasó. El diseño anterior (ADR-005) lo registraba todo como eventos: 10 tipos, cada uno con su modelo de detalle, y una sola tabla. Cada lector tenía que reconstruir el estado de un envío uniendo eventos, y la interfaz terminaba haciendo varias llamadas y uniéndolas por su cuenta.

Además, el cuerpo de `POST /shipments` se validaba entero antes de llegar al servicio: un solo remito sin un campo hacía fallar todo el lote con un `422`, sin procesar ni registrar nada.

## Decisión
- **Se guarda lo que pasa con Expreso, en dos tablas** que se escriben juntas, en una transacción:
  - `api_log`: una fila por llamada a Expreso (provincias, crear el envío, consultar su estado), con el JSON enviado y el recibido tal cual, el código HTTP, los intentos y nuestra lectura del error. Solo se agregan filas.
  - `shipments`: una fila por envío que Expreso conoce, con los datos enviados y su último estado. Un `201` lo inserta, un `409` lo inserta si no estaba, una consulta de estado con `200` lo actualiza. Lo demás solo va al log.
- **Lo que no llega a Expreso no se guarda.** Los remitos de otro transportista, inválidos o repetidos se informan en la respuesta de `POST /shipments` (`results`, uno por remito, con su motivo), y nada más.
- **Un lote es solo un `batch_id`.** No hay evento de cierre ni tabla de lotes.
- **Cada remito se valida por separado**, sobre el JSON tal como llegó. `POST /shipments` solo exige que el cuerpo sea una lista. Hay un solo esquema de remito (`DeliveryNote`), que lee las claves del export con alias.
- **Los errores de un remito tienen un código estable** (`missing`, `greater_than_equal`, `unknown_province`, `rejected_by_expreso`…), para que la interfaz no dependa de los textos.
- **El cliente de Expreso devuelve un solo resultado neutro** (`CallResult`: código HTTP, intentos, cuerpo crudo y error) en vez de un modelo por cada respuesta. El servicio decide por el código HTTP.
- **El backend arma lo que la interfaz muestra**: envíos con filtros y paginación, resumen, remitos sin enviar, log y operaciones. La interfaz no une nada.
- **Carpetas por capa:** `api/` (HTTP), `services/` (la lógica y la interfaz del transportista), `domain/` (el remito y sus reglas), `adapters/` (Expreso y SQLite) y `config/` (lo que cambia con el despliegue, separado de los datos fijos del negocio).

## Alternativas descartadas
- **Solo el log, sin tabla de envíos:** una sola tabla, pero cada lectura del estado actual es una consulta compleja sobre el historial, y la interfaz la necesita en todas las pantallas.
- **Guardar también los remitos que no llegan a Expreso:** permitiría volver a verlos, pero agrega una tabla y un ciclo de vida que el problema no pide.
- **Una tabla de lotes:** distinguiría un lote cortado de uno completo, pero es otra tabla para un dato que nadie usa.
- **Publicar un `openapi.json` y generar los tipos de la interfaz:** se probó y se sacó. Eran más de 1.500 líneas para algo que el servicio no usa; FastAPI ya publica `/docs` solo.

## Consecuencias
- La tabla `shipments` se puede reconstruir desde el log, porque guarda lo enviado y lo respondido.
- Un remito inválido solo se ve en la respuesta de la carga: si se cierra esa pantalla, no se puede volver a ver.
- Un lote cortado por una caída no se distingue de uno completo.
- La base anterior (tabla `events`) no se abre: no hay migraciones. La estructura se identifica con `PRAGMA user_version`.
- El monitor anterior (Streamlit), que leía los eventos, deja de funcionar.
