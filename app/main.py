import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import redis.asyncio as redis
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.dispatch import worker
from app.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db = await asyncpg.create_pool(os.environ["DATABASE_URL"])
    # at most 30 connections (free Redis allows 50); extra requests wait their turn
    pool = redis.BlockingConnectionPool.from_url(
        os.environ["REDIS_URL"], max_connections=30, decode_responses=True)
    app.state.redis = redis.Redis.from_pool(pool)
    await app.state.db.execute((Path(__file__).parent / "schema.sql").read_text())
    task = asyncio.create_task(worker(app.state.db, app.state.redis))
    yield
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await app.state.db.close()
    await app.state.redis.aclose()


app = FastAPI(title="Tomato Live", lifespan=lifespan)
app.include_router(router, prefix="/api")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/docs")  # so the plain link also works


# One consistent error shape for every failure
def error(status: int, message: str):
    return JSONResponse({"error": {"code": status, "message": message}}, status_code=status)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return error(exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return error(422, "Invalid input")
