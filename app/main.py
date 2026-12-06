"""FastAPI entry point: serves the page and the precomputed orchid scene."""

from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.orchid import build_scene

STATIC = Path(__file__).resolve().parent.parent / "static"



@lru_cache(maxsize=1)
def scene() -> dict:
    return build_scene()


@asynccontextmanager
async def lifespan(_app):
    scene()  # build once at boot so the first visitor waits for nothing
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.get("/api/scene")
def get_scene() -> JSONResponse:
    return JSONResponse(scene())


@app.get("/healthz")
def health() -> dict:
    return {"ok": True}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
