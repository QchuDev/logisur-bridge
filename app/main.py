from fastapi import FastAPI

from app.controllers import batches_controller, delivery_notes_controller

app = FastAPI(title="LogiSur Bridge")
app.include_router(delivery_notes_controller.router)
app.include_router(batches_controller.router)
