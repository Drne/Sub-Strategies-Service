from dataclasses import dataclass
from typing import Optional

from .hex import in_bounds, is_adjacent
from .models import (
    Bounds,
    DayPlan,
    DetonateAction,
    DropMineAction,
    EvadeAction,
    Lobby,
    Player,
    Position,
    ScanAction,
    action_cost,
)
from .rules import DAILY_SUPPLY, MINE_LIMIT, QUEUE_LIMIT


@dataclass
class _SimState:
    position: Optional[Position]
    supply: int
    # (mine id, position) for the player's own mines.
    mines: list[tuple[str, Position]]


def _validate_day(plan: DayPlan, state: _SimState, alive: bool, bounds: Bounds) -> Optional[str]:
    """Returns an error message, or None. Advances `state` to the expected end-of-day state."""
    move, action = plan.move, plan.action

    if not alive:
        if move is not None:
            return "Eliminated players cannot move"
        if action is not None and not isinstance(action, ScanAction):
            return "Eliminated players can only scan"

    cost = action_cost(action)
    if state.supply < cost:
        return f"Not enough supply: {action.type} costs {cost}, expected supply is {state.supply}"

    if alive:
        if isinstance(action, EvadeAction):
            if move is not None:
                return "Evading replaces the normal move; omit `move`"
            previous = state.position
            for index, tile in enumerate(action.path, start=1):
                if not in_bounds(tile, bounds) or not is_adjacent(previous, tile, bounds):
                    return f"Evade step {index} must be an in-bounds tile adjacent to the previous one"
                previous = tile
            state.position = previous
        else:
            if move is None or not in_bounds(move, bounds) or not is_adjacent(state.position, move, bounds):
                return "Move must be an in-bounds tile adjacent to the submarine"
            state.position = move

    if isinstance(action, ScanAction):
        if not in_bounds(action.target, bounds):
            return "Scan target is out of bounds"
    elif isinstance(action, DropMineAction):
        if not in_bounds(action.target, bounds) or not is_adjacent(state.position, action.target, bounds):
            return "Mines must be dropped on a tile adjacent to the submarine after moving"
        remaining = state.mines
        if action.sacrifice_mine_id is not None:
            if not any(mine_id == action.sacrifice_mine_id for mine_id, _ in remaining):
                return f"Mine {action.sacrifice_mine_id} does not exist"
            remaining = [mine for mine in remaining if mine[0] != action.sacrifice_mine_id]
        if len(remaining) >= MINE_LIMIT:
            return f"You already have {MINE_LIMIT} mines; name one to sacrifice"
        if any(position == action.target for _, position in remaining):
            return "You already have a mine on that tile"
        state.mines = [*remaining, (f"planned-{len(remaining)}", action.target)]
    elif isinstance(action, DetonateAction):
        owned = {mine_id for mine_id, _ in state.mines}
        missing = next((mine_id for mine_id in action.mine_ids if mine_id not in owned), None)
        if missing is not None:
            return f"Mine {missing} does not exist"
        state.mines = [mine for mine in state.mines if mine[0] not in action.mine_ids]

    state.supply += DAILY_SUPPLY - cost
    return None


def validate_queue(lobby: Lobby, player: Player, queue: list[DayPlan]) -> Optional[str]:
    """
    Validates a queue from the player's own point of view and returns an error message, or None.
    Other players' moves can't be known, so each entry is re-validated against the real state when it runs.
    """
    if len(queue) > QUEUE_LIMIT:
        return f"Queue cannot be longer than {QUEUE_LIMIT} days"

    state = _SimState(
        position=player.position,
        supply=player.supply,
        mines=[(mine.id, mine.position) for mine in lobby.mines if mine.owner == player.id],
    )
    for index, plan in enumerate(queue, start=1):
        error = _validate_day(plan, state, player.alive, lobby.bounds)
        if error:
            return f"Day {index}: {error}"
    return None
