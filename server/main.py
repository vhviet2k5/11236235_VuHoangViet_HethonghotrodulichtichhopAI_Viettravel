"""VietTravel API server: bridges the Python agent to the web app."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from viettravel.config import get_settings

from .auth import router as auth_router
from .chat import router as chat_router
from .places import router as places_router
from .places_admin import router as places_admin_router
from .route_plans import router as route_plans_router
from .trips import router as trips_router


def create_app() -> FastAPI:
    app = FastAPI(title="VietTravel API", version="0.1.0")
    upload_dir = Path(get_settings().database_path).resolve().parent / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=upload_dir), name="uploads")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(trips_router)
    app.include_router(places_router)
    app.include_router(places_admin_router)
    app.include_router(route_plans_router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
