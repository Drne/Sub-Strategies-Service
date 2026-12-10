import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import database as db
from .errors import GameError
from .routes import admin, players, public
from .scheduler import create_scheduler

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.connect()
    scheduler = create_scheduler()
    scheduler.start()
    yield
    scheduler.shutdown()
    await db.close()


app = FastAPI(title="Sub Strategies", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(admin)
app.include_router(players)
app.include_router(public)


@app.exception_handler(GameError)
async def game_error_handler(_: Request, error: GameError) -> JSONResponse:
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.get("/")
async def root() -> str:
    return "Don't be nosy!"
