import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from . import database as db
from .engine import resolve_day
from .errors import GameError
from .models import Lobby
from .timeutil import utcnow

# Serializes all writes to a lobby within this process, so queue edits can't race the noon resolution.
_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def get_lobby(lobby_id: str) -> Lobby:
    lobby = await db.fetch_lobby(lobby_id)
    if lobby is None:
        raise GameError("Lobby not found", 404)
    return lobby


@asynccontextmanager
async def editing(lobby_id: str) -> AsyncIterator[Lobby]:
    """Loads a lobby under its lock and saves it afterwards, unless the body raises."""
    async with _locks[lobby_id]:
        lobby = await get_lobby(lobby_id)
        yield lobby
        await db.save_lobby(lobby)


async def resolve_lobby(lobby_id: str, only_if_due: bool = False) -> Optional[Lobby]:
    async with _locks[lobby_id]:
        lobby = await get_lobby(lobby_id)
        if only_if_due and (lobby.status != "active" or lobby.first_resolution_at > utcnow()):
            return None
        resolved = resolve_day(lobby)
        await db.save_backup(lobby)
        await db.save_lobby(resolved)
        return resolved


async def restore_backup(lobby_id: str, day: int) -> Lobby:
    async with _locks[lobby_id]:
        backup = await db.fetch_backup(lobby_id, day)
        if backup is None:
            raise GameError(f"No backup for day {day}", 404)
        await db.save_lobby(backup)
        return backup
