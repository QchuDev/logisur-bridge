# Módulos del backend

El backend recibe remitos de LogiSur, crea en Expreso Andino los envíos de los que viajan por ese transportista, y guarda cada llamada a Expreso (con su respuesta tal cual) y el estado de cada envío.

## Un módulo por responsabilidad

| Documento | Responsabilidad | Código |
| --- | --- | --- |
| [01-api.md](01-api.md) | Recibir las peticiones HTTP y armar las dependencias | `app/main.py`, `app/api/`, `app/dependencies.py`, `app/config/` |
| [02-dominio.md](02-dominio.md) | Modelos de datos: remito, resultados de un remito y estados de un envío | `app/domain/` |
| [03-servicios.md](03-servicios.md) | La lógica: filtrar, validar, crear el envío y registrar | `app/services/` |
| [04-persistencia.md](04-persistencia.md) | Guardar el log de las llamadas a Expreso y los envíos en SQLite | `app/adapters/sqlite_store.py` |
| [05-cliente-expreso.md](05-cliente-expreso.md) | Hablar con la API de Expreso Andino | `app/adapters/expreso/`, `app/services/ports.py` |
| [06-reglas-de-negocio.md](06-reglas-de-negocio.md) | Reconocer el transportista y transformar al formato de la API | `app/domain/carrier.py`, `app/adapters/expreso/mapper.py` |

## Flujo completo

```
remitos (export JSON o lista)
   │
   ▼  POST /shipments
┌──────────────────────────────────┐
│ ShipmentService.submit           │  Por cada remito, en orden:
│  1. ¿es Expreso Andino?          │   no            -> ignored
│  2. ¿cumple las reglas?          │   no            -> invalid (con el motivo)
│  3. ¿repetido en este envío?     │   sí            -> duplicate
│  4. transforma al formato API    │   provincia mal -> rejected
│  5. POST /v1/shipments           │   201 creado    -> sent
│                                  │   409 ya existía-> already_existed
│                                  │   422 rechazado -> rejected
│                                  │   5xx / sin red -> failed
│  6. GET /v1/shipments/{id}       │   (sent y already_existed)
│                                  │   200           -> actualiza el estado
│                                  │   falla         -> solo al log
└──────────────────────────────────┘
   │
   ▼  cada llamada a Expreso -> api_log, y los envíos -> shipments (una transacción por remito)
   │
   ▼  respuesta: los conteos y un resultado por remito (results)
```

## Conceptos

- **Lote (batch):** lo que agrupa las llamadas de una operación (un envío de remitos o una actualización de estados). No es una tabla: es el `batch_id` que se genera al empezar y que comparten todas sus filas del log.
- **Log (`api_log`):** una fila por llamada a Expreso, que solo se agrega y nunca se modifica. Lo que no llega a Expreso (otro transportista, inválidos, repetidos) no se guarda: se informa en la respuesta.
- **Envío (`shipments`):** una fila por envío que Expreso conoce, con los datos enviados y su último estado.
- **Estado de un envío:** lo informa Expreso (`CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`) y queda en `shipments`; cada consulta queda además en el log.
- **Idempotencia:** la da Expreso. Un remito que ya existe vuelve como `409` con su `tracking_id`, así que reenviar el mismo export no duplica nada.
- **Decisiones de diseño:** en `docs/adr/` (la vigente sobre qué se guarda es la [ADR-006](../adr/ADR-006-log-de-llamadas-y-envios.md); la 002, la 004 y la 005 quedan como historia) y los supuestos en `docs/supuestos/`.

## Pruebas

Están en `tests/`, un archivo por módulo. Se corren con `uv run pytest`. Ninguna usa la red ni el `.env` real: usan un transporte falso de `httpx` y un gateway falso que se comporta como Expreso.

## Correr todo con un comando

```
uv run python scripts/run_all.py [--export RUTA] [--fresh]
```

`scripts/run_all.py` levanta la API de prueba de Expreso (puerto 9000) y el backend (puerto 8000), envía el export, imprime lo que pasó con cada remito y el estado de los envíos, y apaga los dos servidores. Con `--fresh` borra antes `data/logisur.db`. La salida de los servidores queda en `data/logs/`. Necesita el archivo `.env` con `EXPRESO_API_KEY` (modelo: `.env.example`).

La API de prueba de Expreso olvida todo al apagarse. Si la base de este proyecto conserva envíos de una corrida anterior, apuntan a tracking_id que la instancia nueva ya no conoce (al reenviar el export, el `201` los reemplaza). Para una demostración limpia, usar `--fresh`. Una base con la estructura de los eventos (anterior) no se abre: hay que borrarla, y `--fresh` lo hace.
