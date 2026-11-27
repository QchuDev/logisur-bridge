# Módulos del backend

El backend recibe el export de remitos de LogiSur, guarda los de Expreso Andino que son válidos, los envía a la API de Expreso y deja un registro de todo lo que pasó.

## Un módulo por responsabilidad

| Documento | Responsabilidad | Código |
| --- | --- | --- |
| [01-api.md](01-api.md) | Recibir las peticiones HTTP y armar las dependencias | `app/main.py`, `app/controllers/`, `app/config.py` |
| [02-dominio.md](02-dominio.md) | Modelos de datos: remitos, eventos, respuestas y excepciones | `app/domain/`, `app/exceptions.py` |
| [03-servicios.md](03-servicios.md) | Lógica de la carga y del envío | `app/services/` |
| [04-persistencia.md](04-persistencia.md) | Guardar y leer en SQLite | `app/repositories/` |
| [05-cliente-expreso.md](05-cliente-expreso.md) | Hablar con la API de Expreso Andino | `app/clients/` |
| [06-reglas-de-negocio.md](06-reglas-de-negocio.md) | Reconocer el transportista y transformar al formato de la API | `app/carrier_matching.py`, `app/transform.py` |

## Flujo completo

```
export JSON
   │
   ▼  POST /delivery-notes
┌───────────────────────────────┐
│ Carga (DeliveryNoteService)   │  Por cada remito:
│  1. ¿es Expreso Andino?       │   no          -> evento IGNORED
│  2. ¿cumple las reglas?       │   no          -> evento INVALID (con el motivo)
│  3. ¿ya estaba guardado?      │   sí          -> evento DUPLICATE
│  4. se guarda como PENDING    │               -> evento STORED
└───────────────────────────────┘
   │  devuelve batch_id
   ▼  POST /delivery-notes/dispatch?batch_id=...
┌───────────────────────────────┐
│ Envío (DispatchService)       │  Por cada remito PENDING:
│  1. lee las provincias        │   201 creado        -> SENT
│  2. transforma al formato API │   409 ya existía    -> ALREADY_EXISTED
│  3. POST /v1/shipments        │   422 rechazado     -> REJECTED
│  4. registra el resultado     │   error de servidor -> FAILED (sigue PENDING)
└───────────────────────────────┘
   │
   ▼  evento BATCH_FINISHED (cierra el lote)
```

## Conceptos

- **Lote (batch):** lo que une una carga con su envío. No es una tabla: es el `batch_id` que la carga genera y que comparten todos sus eventos.
- **Evento:** un hecho registrado, que solo se agrega y nunca se modifica. Los conteos de un lote se calculan contando sus eventos.
- **Estado del remito:** `PENDING`, `SENT` o `REJECTED`, guardado en `delivery_notes`. Es el estado actual. La historia está en los eventos.
- **Idempotencia:** `note_number` es único. Cargar el mismo export otra vez no duplica remitos, y enviar solo toma los `PENDING`.

## Pruebas

Están en `tests/`, un archivo por módulo. Se corren con `uv run pytest`. Ninguna usa la red ni el `.env` real.

## Correr todo con un comando

```
uv run python scripts/run_all.py [--export RUTA] [--fresh]
```

`scripts/run_all.py` levanta la API de prueba de Expreso (puerto 9000) y el backend (puerto 8000), carga el export, lo envía a Expreso, imprime el log del lote y apaga los dos servidores. Con `--fresh` borra antes `data/logisur.db`. La salida de los servidores queda en `data/logs/`. Necesita el archivo `.env` con `EXPRESO_API_KEY` (modelo: `.env.example`).
