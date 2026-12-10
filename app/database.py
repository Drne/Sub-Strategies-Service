import os
from typing import Any, Optional

from pymongo import AsyncMongoClient

from .models import Lobby
from .timeutil import utcnow

_client: Optional[AsyncMongoClient] = None
_db: Any = None


async def connect() -> None:
    global _client, _db
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        raise RuntimeError("MONGODB_URI is not set")
    _client = AsyncMongoClient(uri)
    _db = _client[os.environ.get("MONGODB_DB", "sub-strategies")]
    await _db.lobbies.create_index("id", unique=True)
    await _db.backups.create_index([("lobby_id", 1), ("day", 1)], unique=True)


async def close() -> None:
    if _client is not None:
        await _client.close()


def _dump(lobby: Lobby) -> dict[str, Any]:
    return lobby.model_dump(mode="json")


async def fetch_lobby(lobby_id: str) -> Optional[Lobby]:
    doc = await _db.lobbies.find_one({"id": lobby_id}, {"_id": 0})
    return Lobby.model_validate(doc) if doc else None


async def lobby_exists(lobby_id: str) -> bool:
    return await _db.lobbies.count_documents({"id": lobby_id}, limit=1) > 0


async def insert_lobby(lobby: Lobby) -> None:
    await _db.lobbies.insert_one(_dump(lobby))


async def save_lobby(lobby: Lobby) -> None:
    await _db.lobbies.replace_one({"id": lobby.id}, _dump(lobby))


async def active_lobby_ids() -> list[str]:
    return [doc["id"] async for doc in _db.lobbies.find({"status": "active"}, {"id": 1})]


async def save_backup(lobby: Lobby) -> None:
    """Snapshots the lobby as it was before resolving day `current_day + 1`."""
    await _db.backups.replace_one(
        {"lobby_id": lobby.id, "day": lobby.current_day},
        {"lobby_id": lobby.id, "day": lobby.current_day, "created_at": utcnow(), "lobby": _dump(lobby)},
        upsert=True,
    )


async def list_backups(lobby_id: str) -> list[dict[str, Any]]:
    cursor = _db.backups.find({"lobby_id": lobby_id}, {"_id": 0, "day": 1, "created_at": 1}).sort("day", 1)
    return [doc async for doc in cursor]


async def fetch_backup(lobby_id: str, day: int) -> Optional[Lobby]:
    doc = await _db.backups.find_one({"lobby_id": lobby_id, "day": day}, {"_id": 0, "lobby": 1})
    return Lobby.model_validate(doc["lobby"]) if doc else None
