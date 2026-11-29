import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.db import create_tables
from app.routes import router
from app.seed import seed_if_empty


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    seed_if_empty()
    yield


app = FastAPI(lifespan=lifespan, version="0.1")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)

try:
    from app.voice.routes import router as voice_router
except ImportError:
    pass
else:
    app.include_router(voice_router)


try:
    from app.brain.routes import router as brain_router
except ImportError:
    pass
else:
    app.include_router(brain_router)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    error = exc.detail if isinstance(exc.detail, dict) else {"error": exc.detail}
    return JSONResponse(error, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=422)


class SPAFiles(StaticFiles):
    async def get_response(self, path, scope):
        if path == "api" or path.startswith(("api/", "api\\")):
            return JSONResponse({"error": "Not Found"}, status_code=404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            return await super().get_response("index.html", scope)


static_dir = Path(os.getenv("STATIC_DIR") or "../web/dist")
if static_dir.is_dir():
    app.mount("/", SPAFiles(directory=static_dir, html=True), name="web")
