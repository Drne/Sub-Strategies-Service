import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from . import database as db
from .service import resolve_lobby
from .timeutil import EASTERN, RESOLUTION_TIME

logger = logging.getLogger(__name__)


async def resolve_due_lobbies() -> None:
    for lobby_id in await db.active_lobby_ids():
        try:
            resolved = await resolve_lobby(lobby_id, only_if_due=True)
            if resolved:
                logger.info("Resolved day %s of lobby %s", resolved.current_day, lobby_id)
        except Exception:
            logger.exception("Failed to resolve lobby %s", lobby_id)


def create_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=EASTERN)
    scheduler.add_job(
        resolve_due_lobbies,
        CronTrigger(hour=RESOLUTION_TIME.hour, minute=RESOLUTION_TIME.minute, timezone=EASTERN),
        misfire_grace_time=3600,
        coalesce=True,
    )
    return scheduler
