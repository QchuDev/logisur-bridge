from fastapi import FastAPI

from app.controllers import batches_controller, shipments_controller

app = FastAPI(title="LogiSur Bridge")
app.include_router(shipments_controller.router)
app.include_router(batches_controller.router)
