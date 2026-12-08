import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from app import workspace
from app.db import create_tables, workspace as current_workspace
from app.offline import router as offline_router
from app.routes import router
from app.seed import seed_if_empty

# Endpoints that never touch the register, so they don't create a workspace (health pings, voice).
NO_WORKSPACE = ("/api/health", "/api/tts", "/api/stt")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if workspace.single_file():
        create_tables()
        seed_if_empty()
    else:
        workspace.directory().mkdir(parents=True, exist_ok=True)
        await run_in_threadpool(workspace.sweep)
    try:
        yield
    finally:
        try:
            from app.voice import sarvam
            await sarvam.close_clients()
        except ImportError:
            pass


app = FastAPI(lifespan=lifespan, version="0.1")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(offline_router)


@app.middleware("http")
async def demo_workspace(request: Request, call_next):
    path = request.url.path
    if workspace.single_file() or not path.startswith("/api/") or path.startswith(NO_WORKSPACE):
        return await call_next(request)
    ws = (workspace.clean(request.headers.get(workspace.HEADER))
          or workspace.clean(request.query_params.get("ws"))
          or workspace.clean(request.cookies.get(workspace.COOKIE)))
    fresh = ws is None
    ws = ws or workspace.new_id()
    await run_in_threadpool(workspace.ensure, ws)
    token = current_workspace.set(ws)
    try:
        response = await call_next(request)
    finally:
        current_workspace.reset(token)
    if fresh:
        response.set_cookie(workspace.COOKIE, ws, max_age=workspace.IDLE_SECONDS, samesite="lax")
    return response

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
