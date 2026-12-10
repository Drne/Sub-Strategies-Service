import os
import secrets
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import database as db
from . import rules
from .errors import GameError
from .lobby import add_player, new_lobby, remove_player, require_player, start_game
from .models import Bounds, DayPlan, Lobby
from .rules import DEFAULT_BOUNDS, QUEUE_LIMIT
from .service import editing, get_lobby, resolve_lobby, restore_backup
from .validation import validate_queue
from .view import player_view


def require_admin(x_admin_key: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("ADMIN_KEY")
    if not expected or not x_admin_key or not secrets.compare_digest(x_admin_key, expected):
        raise HTTPException(status_code=401, detail="Invalid admin key")


admin = APIRouter(prefix="/api/lobbies", dependencies=[Depends(require_admin)], tags=["admin"])
players = APIRouter(prefix="/api/lobbies/{lobby_id}/players/{player_id}", tags=["players"])
public = APIRouter(prefix="/api", tags=["public"])


@public.get("/rules")
async def get_rules() -> dict[str, Any]:
    return {
        "starting_health": rules.STARTING_HEALTH,
        "starting_supply": rules.STARTING_SUPPLY,
        "daily_supply": rules.DAILY_SUPPLY,
        "visited_limit": rules.VISITED_LIMIT,
        "queue_limit": rules.QUEUE_LIMIT,
        "mine_limit": rules.MINE_LIMIT,
        "visibility_radius": rules.VISIBILITY_RADIUS,
        "scan_radius": rules.SCAN_RADIUS,
        "mine_blast_radius": rules.MINE_BLAST_RADIUS,
        "mine_center_damage": rules.MINE_CENTER_DAMAGE,
        "mine_edge_damage": rules.MINE_EDGE_DAMAGE,
        "mine_chain_radius": rules.MINE_CHAIN_RADIUS,
        "evade_steps": rules.EVADE_STEPS,
        "sonar_interval": rules.SONAR_INTERVAL,
        "sonar_radius": rules.SONAR_RADIUS,
        "safe_zone_first_shrink_day": rules.SAFE_ZONE_FIRST_SHRINK_DAY,
        "safe_zone_shrink_interval": rules.SAFE_ZONE_SHRINK_INTERVAL,
        "safe_zone_min_radius": rules.SAFE_ZONE_MIN_RADIUS,
        "safe_zone_damage": rules.SAFE_ZONE_DAMAGE,
        "torpedo": {
            "speed": rules.TORPEDO_SPEED,
            "damage": rules.TORPEDO_DAMAGE,
            "radius": rules.TORPEDO_RADIUS,
            "fuse": rules.TORPEDO_FUSE,
        },
        "costs": rules.BASE_COSTS,
    }


class CreateLobbyRequest(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    bounds: Bounds = DEFAULT_BOUNDS


class AddPlayerRequest(BaseModel):
    name: str = Field(min_length=1, max_length=32)


class QueueRequest(BaseModel):
    queue: list[DayPlan] = Field(max_length=QUEUE_LIMIT)


@admin.post("", status_code=201)
async def create_lobby(body: CreateLobbyRequest) -> Lobby:
    if await db.lobby_exists(body.id):
        raise GameError(f"Lobby {body.id} already exists", 409)
    lobby = new_lobby(body.id, body.bounds)
    await db.insert_lobby(lobby)
    return lobby


@admin.get("/{lobby_id}")
async def get_full_lobby(lobby_id: str) -> Lobby:
    return await get_lobby(lobby_id)


@admin.post("/{lobby_id}/players", status_code=201)
async def register_player(lobby_id: str, body: AddPlayerRequest) -> dict[str, str]:
    async with editing(lobby_id) as lobby:
        player = add_player(lobby, body.name)
    return {"player_id": player.id, "name": player.name}


@admin.delete("/{lobby_id}/players/{player_id}", status_code=204)
async def delete_player(lobby_id: str, player_id: str) -> None:
    async with editing(lobby_id) as lobby:
        remove_player(lobby, player_id)


@admin.post("/{lobby_id}/start")
async def start(lobby_id: str) -> Lobby:
    async with editing(lobby_id) as lobby:
        start_game(lobby)
    return lobby


@admin.post("/{lobby_id}/resolve")
async def resolve_now(lobby_id: str) -> Lobby:
    return await resolve_lobby(lobby_id)


@admin.get("/{lobby_id}/backups")
async def backups(lobby_id: str) -> list[dict[str, Any]]:
    return await db.list_backups(lobby_id)


@admin.post("/{lobby_id}/backups/{day}/restore")
async def restore(lobby_id: str, day: int) -> Lobby:
    return await restore_backup(lobby_id, day)


@players.get("/state")
async def state(lobby_id: str, player_id: str) -> dict[str, Any]:
    lobby = await get_lobby(lobby_id)
    return player_view(lobby, require_player(lobby, player_id))


def _check_queue(lobby: Lobby, player_id: str, queue: list[DayPlan]):
    if lobby.status != "active":
        raise GameError("Plans can only be submitted while the game is running", 409)
    player = require_player(lobby, player_id)
    error = validate_queue(lobby, player, queue)
    if error:
        raise GameError(error, 422)
    return player


@players.post("/queue/validate")
async def validate(lobby_id: str, player_id: str, body: QueueRequest) -> dict[str, bool]:
    _check_queue(await get_lobby(lobby_id), player_id, body.queue)
    return {"valid": True}


@players.put("/queue")
async def set_queue(lobby_id: str, player_id: str, body: QueueRequest) -> list[DayPlan]:
    async with editing(lobby_id) as lobby:
        player = _check_queue(lobby, player_id, body.queue)
        player.queue = body.queue
    return player.queue
