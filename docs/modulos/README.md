# Módulos del backend

El backend recibe remitos de LogiSur, crea en Expreso Andino los envíos de los que viajan por ese transportista y registra como eventos todo lo que pasa, incluidas las respuestas de Expreso.

## Un módulo por responsabilidad

| Documento | Responsabilidad | Código |
| --- | --- | --- |
| [01-api.md](01-api.md) | Recibir las peticiones HTTP y armar las dependencias | `app/main.py`, `app/api/`, `app/dependencies.py`, `app/config/` |
| [02-dominio.md](02-dominio.md) | Modelos de datos: remitos, eventos, resultados y respuestas de Expreso | `app/domain/` |
| [03-servicios.md](03-servicios.md) | La lógica: filtrar, validar, crear el envío y registrar | `app/services/` |
| [04-persistencia.md](04-persistencia.md) | Guardar y leer los eventos en SQLite | `app/adapters/sqlite_store.py` |
| [05-cliente-expreso.md](05-cliente-expreso.md) | Hablar con la API de Expreso Andino | `app/adapters/expreso/`, `app/services/ports.py` |
| [06-reglas-de-negocio.md](06-reglas-de-negocio.md) | Reconocer el transportista y transformar al formato de la API | `app/domain/carrier.py`, `app/adapters/expreso/mapper.py` |

## Flujo completo

```
remitos (export JSON o lista)
   │
   ▼  POST /shipments
┌──────────────────────────────────┐
│ ShipmentService.submit           │  Por cada remito, en orden:
│  1. ¿es Expreso Andino?          │   no            -> IGNORED
│  2. ¿cumple las reglas?          │   no            -> INVALID (con el motivo)
│  3. ¿repetido en este envío?     │   sí            -> DUPLICATE
│  4. transforma al formato API    │   provincia mal -> REJECTED
│  5. POST /v1/shipments           │   201 creado    -> SENT
│                                  │   409 ya existía-> ALREADY_EXISTED
│                                  │   422 rechazado -> REJECTED
│                                  │   5xx / sin red -> FAILED
│  6. GET /v1/shipments/{id}       │   (SENT y ALREADY_EXISTED)
│                                  │   200           -> STATUS_CHECKED
│                                  │   falla         -> STATUS_CHECK_FAILED
└──────────────────────────────────┘
   │
   ▼  evento BATCH_FINISHED (cierra el lote)
   │
   ▼  GET /batches/{batch_id}   (el log del lote)
```

## Conceptos

- **Lote (batch):** lo que agrupa los eventos de un envío de remitos. No es una tabla: es el `batch_id` que se genera al empezar y que comparten todos sus eventos.
- **Evento:** un hecho registrado, que solo se agrega y nunca se modifica. Es lo único que se guarda. Los conteos de un lote se calculan contando sus eventos.
- **Estado de un envío:** lo informa Expreso (`CREATED`, `IN_TRANSIT`, `DELIVERED` o `EXCEPTION`) y queda en el evento `STATUS_CHECKED`, junto con su `tracking_id`.
- **Idempotencia:** la da Expreso. Un remito que ya existe vuelve como `409` con su `tracking_id`, así que reenviar el mismo export no duplica nada.
- **Decisiones de diseño:** en `docs/adr/` (ver [ADR-005](../adr/ADR-005-envio-directo-con-eventos.md)) y los supuestos en `docs/supuestos/`.

## Pruebas

Están en `tests/`, un archivo por módulo. Se corren con `uv run pytest`. Ninguna usa la red ni el `.env` real: usan un transporte falso de `httpx` y un gateway falso que se comporta como Expreso.

## Correr todo con un comando

```
uv run python scripts/run_all.py [--export RUTA] [--fresh]
```

`scripts/run_all.py` levanta la API de prueba de Expreso (puerto 9000) y el backend (puerto 8000), envía el export, imprime el log del lote y el estado de los envíos, y apaga los dos servidores. Con `--fresh` borra antes `data/logisur.db`. La salida de los servidores queda en `data/logs/`. Necesita el archivo `.env` con `EXPRESO_API_KEY` (modelo: `.env.example`).

La API de prueba de Expreso olvida todo al apagarse. Si la base de este proyecto conserva eventos de una corrida anterior, apuntan a envíos que la instancia nueva ya no conoce. Para una demostración limpia, usar `--fresh`.
