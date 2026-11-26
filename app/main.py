from fastapi import FastAPI

from app.controllers import delivery_notes_controller

app = FastAPI(title="LogiSur Bridge")
app.include_router(delivery_notes_controller.router)
