from datetime import datetime
from enum import Enum
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field

from .rules import (
    BASE_COSTS,
    STARTING_HEALTH,
    STARTING_SUPPLY,
    TORPEDO_DAMAGE,
    TORPEDO_FUSE,
    TORPEDO_RADIUS,
    TORPEDO_SPEED,
)

# Offset coordinates (col, row). Odd rows are shifted half a tile to the right.
Position = tuple[int, int]
# (cols, rows). Rows must be even so the map wraps cleanly.
Bounds = tuple[int, int]


class Direction(str, Enum):
    EAST = "east"
    NORTH_EAST = "north_east"
    NORTH_WEST = "north_west"
    WEST = "west"
    SOUTH_WEST = "south_west"
    SOUTH_EAST = "south_east"


LobbyStatus = Literal["setup", "active", "finished"]
DamageCause = Literal["mine", "torpedo", "collision", "revisit", "safe_zone"]
EliminationCause = Literal["mine", "torpedo", "collision", "revisit", "safe_zone", "conceded"]


class Mine(BaseModel):
    id: str
    owner: str
    position: Position
    placed_day: int


class Torpedo(BaseModel):
    id: str
    owner: str
    position: Position
    direction: Direction
    speed: int
    damage: int
    radius: int
    fuse_remaining: int
    fired_day: int


class ScanAction(BaseModel):
    type: Literal["scan"] = "scan"
    target: Position


class DropMineAction(BaseModel):
    type: Literal["drop_mine"] = "drop_mine"
    target: Position
    sacrifice_mine_id: Optional[str] = None


class DetonateAction(BaseModel):
    type: Literal["detonate"] = "detonate"
    mine_ids: list[str] = Field(min_length=1)


class TorpedoAction(BaseModel):
    type: Literal["torpedo"] = "torpedo"
    direction: Direction
    speed: int = Field(TORPEDO_SPEED[0], ge=TORPEDO_SPEED[0], le=TORPEDO_SPEED[1])
    damage: int = Field(TORPEDO_DAMAGE[0], ge=TORPEDO_DAMAGE[0], le=TORPEDO_DAMAGE[1])
    radius: int = Field(TORPEDO_RADIUS[0], ge=TORPEDO_RADIUS[0], le=TORPEDO_RADIUS[1])
    fuse: int = Field(TORPEDO_FUSE[1], ge=TORPEDO_FUSE[0], le=TORPEDO_FUSE[1])


class EvadeAction(BaseModel):
    type: Literal["evade"] = "evade"
    path: tuple[Position, Position, Position]


Action = Annotated[
    Union[ScanAction, DropMineAction, DetonateAction, TorpedoAction, EvadeAction],
    Field(discriminator="type"),
]


def action_cost(action: Optional[Action]) -> int:
    if action is None:
        return 0
    if isinstance(action, TorpedoAction):
        return (
            BASE_COSTS["torpedo"]
            + (action.speed - TORPEDO_SPEED[0])
            + (action.damage - TORPEDO_DAMAGE[0])
            + (action.radius - TORPEDO_RADIUS[0])
        )
    return BASE_COSTS[action.type]


class DayPlan(BaseModel):
    """One day of a player's queue. `move` is required unless evading or eliminated."""

    move: Optional[Position] = None
    action: Optional[Action] = None


class ScannedSub(BaseModel):
    name: str
    position: Position


class ScannedMine(BaseModel):
    position: Position


class ScannedTorpedo(BaseModel):
    position: Position
    direction: Direction
    speed: int
    damage: int
    radius: int


class ScanResult(BaseModel):
    target: Position
    subs: list[ScannedSub] = []
    mines: list[ScannedMine] = []
    torpedoes: list[ScannedTorpedo] = []


class DamageEntry(BaseModel):
    cause: DamageCause
    amount: int


class PrivateReport(BaseModel):
    """What a single player privately learned during one day's resolution."""

    damage: list[DamageEntry] = []
    collided_with: list[str] = []
    scans: list[ScanResult] = []
    notes: list[str] = []


class SonarArea(BaseModel):
    center: Position
    radius: int
    count: int


class MineExplosionEvent(BaseModel):
    type: Literal["mine_explosion"] = "mine_explosion"
    day: int
    position: Position
    radius: int


class TorpedoExplosionEvent(BaseModel):
    type: Literal["torpedo_explosion"] = "torpedo_explosion"
    day: int
    position: Position
    radius: int


class EliminationEvent(BaseModel):
    type: Literal["elimination"] = "elimination"
    day: int
    name: str
    cause: EliminationCause
    position: Optional[Position]


class SonarEvent(BaseModel):
    type: Literal["sonar"] = "sonar"
    day: int
    areas: list[SonarArea]


class SafeZoneWarningEvent(BaseModel):
    type: Literal["safe_zone_warning"] = "safe_zone_warning"
    day: int
    shrinks_on_day: int
    new_radius: int


class SafeZoneShrinkEvent(BaseModel):
    type: Literal["safe_zone_shrink"] = "safe_zone_shrink"
    day: int
    radius: int


class GameOverEvent(BaseModel):
    type: Literal["game_over"] = "game_over"
    day: int
    winners: list[str]
    draw: bool


PublicEvent = Annotated[
    Union[
        MineExplosionEvent,
        TorpedoExplosionEvent,
        EliminationEvent,
        SonarEvent,
        SafeZoneWarningEvent,
        SafeZoneShrinkEvent,
        GameOverEvent,
    ],
    Field(discriminator="type"),
]


class Player(BaseModel):
    id: str
    name: str
    health: int = STARTING_HEALTH
    supply: int = STARTING_SUPPLY
    alive: bool = True
    # None before the game starts and after elimination.
    position: Optional[Position] = None
    # Most recent tiles left behind, capped at VISITED_LIMIT.
    visited: list[Position] = []
    full_history: list[Position] = []
    kills: int = 0
    eliminated_day: Optional[int] = None
    elimination_cause: Optional[EliminationCause] = None
    queue: list[DayPlan] = []
    reports: dict[int, PrivateReport] = {}


class SafeZone(BaseModel):
    center: Position
    radius: int


class Lobby(BaseModel):
    id: str
    status: LobbyStatus = "setup"
    bounds: Bounds
    # Number of days that have been resolved.
    current_day: int = 0
    created_at: datetime
    started_at: Optional[datetime] = None
    first_resolution_at: Optional[datetime] = None
    players: list[Player] = []
    mines: list[Mine] = []
    torpedoes: list[Torpedo] = []
    safe_zone: Optional[SafeZone] = None
    public_log: list[PublicEvent] = []
    winners: Optional[list[str]] = None
