from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
RESOLUTION_TIME = time(12, 0)
FIRST_RESOLUTION_LEAD = timedelta(hours=12)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def next_resolution_after(moment: datetime) -> datetime:
    """The first noon Eastern strictly after `moment`, in UTC."""
    local = moment.astimezone(EASTERN)
    candidate = datetime.combine(local.date(), RESOLUTION_TIME, tzinfo=EASTERN)
    if candidate <= local:
        candidate = datetime.combine(local.date() + timedelta(days=1), RESOLUTION_TIME, tzinfo=EASTERN)
    return candidate.astimezone(timezone.utc)


def first_resolution_for(start: datetime) -> datetime:
    """The first noon Eastern at least FIRST_RESOLUTION_LEAD after the game starts."""
    return next_resolution_after(start + FIRST_RESOLUTION_LEAD - timedelta(microseconds=1))
