from app.domain.delivery_note import DeliveryNote, DeliveryNoteInput
from app.services.ports import CallResult

PROVINCES = [
    "Buenos Aires", "Ciudad Autónoma de Buenos Aires", "Córdoba", "Entre Ríos",
    "Neuquén", "Santa Fe", "Tucumán",
]


def raw_note(**changes) -> dict:
    """A note as it comes in the LogiSur export (Spanish keys). `destinatario` is merged."""
    note = {
        "nro_remito": "R-10000001",
        "fecha_remito": "2026-09-30",
        "cliente": "Textil Del Plata SRL",
        "destinatario": {
            "razon_social": "Ferretería El Tornillo",
            "direccion": "Sarmiento 3442",
            "localidad": "Córdoba",
            "provincia": "Córdoba",
            "codigo_postal": "5000",
            "telefono": "1146366340",
        },
        "bultos": 2,
        "peso_kg": 82.9,
        "volumen_m3": 0.89,
        "valor_declarado": 1500.5,
        "transportista": "Expreso Andino",
        "servicio": "NORMAL",
        "observaciones": "",
    }
    recipient_changes = changes.pop("destinatario", {})
    note.update(changes)
    note["destinatario"] = {**note["destinatario"], **recipient_changes}
    return note


def make_input(**changes) -> DeliveryNoteInput:
    return DeliveryNoteInput.model_validate(raw_note(**changes))


def make_note(**changes) -> DeliveryNote:
    return make_input(**changes).to_delivery_note()


def call_result(http_status: int | None, body: dict | None = None, attempts: int = 1) -> CallResult:
    """What a fake gateway returns when Expreso answered what the call expects."""
    return CallResult(http_status=http_status, attempts=attempts, body=body)


def failure(http_status: int | None, error: str, attempts: int = 1) -> CallResult:
    """What a fake gateway returns when the call failed: no response, or an error answer."""
    body = {"error": error} if http_status else None
    return CallResult(http_status=http_status, attempts=attempts, body=body, error=error)
