from fastapi import Depends, FastAPI
from . import auth
from .data.settings import Settings, get_settings
from .routes import detections, diagnostics, effector_action, live, recordings, review


app = FastAPI()
app.include_router(detections.router)
app.include_router(effector_action.router)
app.include_router(recordings.router)
app.include_router(diagnostics.router)
app.include_router(live.router)
app.include_router(review.router)
app.include_router(auth.router)


@app.get("/")
async def root(settings: Settings = Depends(get_settings)):
    return {"message": f"Welcome to {settings.app_name}!"}
