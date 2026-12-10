import random
import secrets
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional, Union

from .errors import GameError
from .hex import distance, max_distance_from, neighbors, step, tiles_in_radius
from .models import (
    Bounds,
    DamageCause,
    DamageEntry,
    DayPlan,
    DetonateAction,
    DropMineAction,
    EliminationCause,
    EliminationEvent,
    EvadeAction,
    GameOverEvent,
    Lobby,
    Mine,
    MineExplosionEvent,
    Player,
    Position,
    PrivateReport,
    SafeZone,
    SafeZoneShrinkEvent,
    SafeZoneWarningEvent,
    ScanAction,
    ScannedMine,
    ScannedSub,
    ScannedTorpedo,
    ScanResult,
    SonarArea,
    SonarEvent,
    Torpedo,
    TorpedoAction,
    TorpedoExplosionEvent,
    action_cost,
)
from .rules import (
    COLLISION_DAMAGE,
    DAILY_SUPPLY,
    EVADE_STEPS,
    MINE_BLAST_RADIUS,
    MINE_CENTER_DAMAGE,
    MINE_CHAIN_RADIUS,
    MINE_EDGE_DAMAGE,
    MINE_LIMIT,
    REVISIT_DAMAGE,
    SAFE_ZONE_DAMAGE,
    SAFE_ZONE_MIN_RADIUS,
    SCAN_RADIUS,
    SONAR_INTERVAL,
    SONAR_RADIUS,
    VISITED_LIMIT,
    is_safe_zone_shrink_day,
)
from .validation import validate_queue

Blast = Union[Mine, Torpedo]


@dataclass
class _Context:
    lobby: Lobby
    day: int
    rng: random.Random
    plans: dict[str, Optional[DayPlan]] = field(default_factory=dict)
    # Players whose remaining queue is cleared at the end of the day.
    clear_queue: set[str] = field(default_factory=set)
    over: bool = False


def short_id() -> str:
    return secrets.token_hex(4)


def alive_players(lobby: Lobby) -> list[Player]:
    return [player for player in lobby.players if player.alive]


def find_player(lobby: Lobby, player_id: str) -> Optional[Player]:
    return next((player for player in lobby.players if player.id == player_id), None)


def _sub_at(lobby: Lobby, position: Position) -> Optional[Player]:
    return next((p for p in lobby.players if p.alive and p.position == position), None)


def report_for(player: Player, day: int) -> PrivateReport:
    return player.reports.setdefault(day, PrivateReport())


def eliminate(lobby: Lobby, player: Player, day: int, cause: EliminationCause) -> None:
    lobby.public_log.append(EliminationEvent(day=day, name=player.name, cause=cause, position=player.position))
    player.health = 0
    player.alive = False
    player.position = None
    player.eliminated_day = day
    player.elimination_cause = cause
    player.queue = []


def finish_if_over(lobby: Lobby, day: int, alive_before: list[str]) -> bool:
    """Ends the game if at most one submarine remains. `alive_before` decides a draw when everyone dies at once."""
    if lobby.status == "finished":
        return True
    alive = alive_players(lobby)
    if len(alive) > 1:
        return False
    winners = [alive[0].name] if alive else alive_before
    lobby.status = "finished"
    lobby.winners = winners
    lobby.public_log.append(GameOverEvent(day=day, winners=winners, draw=len(winners) > 1))
    return True


def initial_safe_zone(bounds: Bounds, rng: random.Random) -> SafeZone:
    center = (rng.randrange(bounds[0]), rng.randrange(bounds[1]))
    return SafeZone(center=center, radius=max_distance_from(center, bounds))


def _damage(ctx: _Context, victim: Player, amount: int, cause: DamageCause, source_id: Optional[str]) -> None:
    if not victim.alive:
        return
    victim.health -= amount
    report_for(victim, ctx.day).damage.append(DamageEntry(cause=cause, amount=amount))

    if victim.health <= 0:
        if source_id and source_id != victim.id:
            source = find_player(ctx.lobby, source_id)
            if source:
                source.kills += 1
        eliminate(ctx.lobby, victim, ctx.day, cause)


def _charge(player: Player, plan: DayPlan) -> None:
    player.supply -= action_cost(plan.action)


def _explode(ctx: _Context, initial: list[Blast]) -> None:
    """
    Explodes the given mines and torpedoes, following chain reactions. Every chained explosion
    credits kills to whoever owned the explosion that started it.
    """
    lobby = ctx.lobby
    bounds = lobby.bounds
    exploding = {blast.id for blast in initial}
    lobby.mines = [mine for mine in lobby.mines if mine.id not in exploding]
    lobby.torpedoes = [torpedo for torpedo in lobby.torpedoes if torpedo.id not in exploding]
    queue = deque((blast, blast.owner) for blast in initial)

    while queue:
        blast, credit = queue.popleft()
        center = blast.position

        if isinstance(blast, Mine):
            lobby.public_log.append(MineExplosionEvent(day=ctx.day, position=center, radius=MINE_BLAST_RADIUS))
            for player in alive_players(lobby):
                dist = distance(player.position, center, bounds)
                if dist <= MINE_BLAST_RADIUS:
                    amount = MINE_CENTER_DAMAGE if dist == 0 else MINE_EDGE_DAMAGE
                    _damage(ctx, player, amount, "mine", credit)
            destroy_radius, chain_radius = MINE_BLAST_RADIUS, MINE_CHAIN_RADIUS
        else:
            lobby.public_log.append(TorpedoExplosionEvent(day=ctx.day, position=center, radius=blast.radius))
            for player in alive_players(lobby):
                if distance(player.position, center, bounds) <= blast.radius:
                    _damage(ctx, player, blast.damage, "torpedo", credit)
            destroy_radius = chain_radius = blast.radius

        lobby.torpedoes = [t for t in lobby.torpedoes if distance(t.position, center, bounds) > destroy_radius]
        chained = [mine for mine in lobby.mines if distance(mine.position, center, bounds) <= chain_radius]
        chained_ids = {mine.id for mine in chained}
        lobby.mines = [mine for mine in lobby.mines if mine.id not in chained_ids]
        queue.extend((mine, credit) for mine in chained)


def _is_torpedo_triggered(lobby: Lobby, torpedo: Torpedo) -> bool:
    return _sub_at(lobby, torpedo.position) is not None or any(
        mine.position == torpedo.position for mine in lobby.mines
    )


def _trigger_torpedoes_under_subs(ctx: _Context) -> None:
    """Torpedoes explode when a submarine ends a movement step on their tile."""
    triggered = [t for t in ctx.lobby.torpedoes if _sub_at(ctx.lobby, t.position)]
    if triggered:
        _explode(ctx, triggered)


def _move_subs(ctx: _Context, intents: dict[str, Position]) -> set[str]:
    """
    Moves submarines simultaneously. A collision cancels the moves involved and costs each sub 1 health:
    two subs entering the same tile, two subs swapping tiles, or a sub entering a tile whose occupant
    isn't leaving. Cancellations can cause further collisions, so this repeats until stable.
    Returns the ids of the subs that moved.
    """
    lobby = ctx.lobby
    moving = {pid for pid in intents if (player := find_player(lobby, pid)) and player.alive}
    partners: dict[str, list[str]] = {}

    def collide(ids: list[str]) -> None:
        for pid in ids:
            partners.setdefault(pid, []).extend(other for other in ids if other != pid)

    changed = True
    while changed:
        changed = False

        by_target: dict[Position, list[str]] = {}
        for pid in moving:
            by_target.setdefault(intents[pid], []).append(pid)
        for target, ids in by_target.items():
            if len(ids) < 2:
                continue
            occupant = _sub_at(lobby, target)
            involved = ids + [occupant.id] if occupant and occupant.id not in moving else ids
            moving.difference_update(ids)
            collide(involved)
            changed = True

        for pid in list(moving):
            if pid not in moving:
                continue
            occupant = _sub_at(lobby, intents[pid])
            if occupant is None or occupant.id == pid:
                continue
            if occupant.id not in moving:
                moving.discard(pid)
                collide([pid, occupant.id])
                changed = True
            elif intents[occupant.id] == find_player(lobby, pid).position:
                moving.discard(pid)
                moving.discard(occupant.id)
                collide([pid, occupant.id])
                changed = True

    revisits: list[Player] = []
    for pid in moving:
        player = find_player(lobby, pid)
        target = intents[pid]
        if target in player.visited:
            revisits.append(player)
        player.visited = [*player.visited, player.position][-VISITED_LIMIT:]
        player.full_history.append(target)
        player.position = target

    for pid, others in partners.items():
        player = find_player(lobby, pid)
        unique_others = list(dict.fromkeys(others))
        report_for(player, ctx.day).collided_with.extend(find_player(lobby, o).name for o in unique_others)
        ctx.clear_queue.add(pid)
        _damage(ctx, player, COLLISION_DAMAGE, "collision", unique_others[0])
    for player in revisits:
        _damage(ctx, player, REVISIT_DAMAGE, "revisit", None)

    _trigger_torpedoes_under_subs(ctx)
    return moving


def _random_move(ctx: _Context, player: Player) -> Position:
    options = neighbors(player.position, ctx.lobby.bounds)
    fresh = [tile for tile in options if tile not in player.visited]
    return ctx.rng.choice(fresh or options)


def _plan(ctx: _Context, player: Player) -> Optional[DayPlan]:
    return ctx.plans.get(player.id)


def _prepare_plans(ctx: _Context) -> None:
    for player in ctx.lobby.players:
        entry, player.queue = (player.queue[0], player.queue[1:]) if player.queue else (None, [])

        if entry is None:
            if player.alive:
                report_for(player, ctx.day).notes.append("No plan submitted; moved randomly.")
            ctx.plans[player.id] = None
            continue

        error = validate_queue(ctx.lobby, player, [entry])
        if error:
            report_for(player, ctx.day).notes.append(
                f"Plan was invalid ({error}); moved randomly and queue cleared."
            )
            ctx.clear_queue.add(player.id)
            ctx.plans[player.id] = None
            continue
        ctx.plans[player.id] = entry


def _evade_stage(ctx: _Context) -> None:
    evaders = [p for p in alive_players(ctx.lobby) if isinstance(getattr(_plan(ctx, p), "action", None), EvadeAction)]
    for player in evaders:
        _charge(player, _plan(ctx, player))

    active = evaders
    for step_index in range(EVADE_STEPS):
        if not active:
            break
        intents = {player.id: _plan(ctx, player).action.path[step_index] for player in active}
        moved = _move_subs(ctx, intents)
        active = [player for player in active if player.alive and player.id in moved]


def _torpedo_movement_stage(ctx: _Context) -> None:
    lobby = ctx.lobby
    max_speed = max((torpedo.speed for torpedo in lobby.torpedoes), default=0)

    for tick in range(1, max_speed + 1):
        movers = [torpedo for torpedo in lobby.torpedoes if torpedo.speed >= tick]
        for torpedo in movers:
            torpedo.position = step(torpedo.position, torpedo.direction, lobby.bounds)
        hits = [torpedo for torpedo in movers if _is_torpedo_triggered(lobby, torpedo)]
        if hits:
            _explode(ctx, hits)

    for torpedo in lobby.torpedoes:
        torpedo.fuse_remaining -= 1
    expired = [torpedo for torpedo in lobby.torpedoes if torpedo.fuse_remaining <= 0]
    if expired:
        _explode(ctx, expired)


def _detonate_stage(ctx: _Context) -> None:
    blasts: list[Blast] = []
    for player in alive_players(ctx.lobby):
        plan = _plan(ctx, player)
        if plan is None or not isinstance(plan.action, DetonateAction):
            continue
        mine_ids = plan.action.mine_ids
        mines = [m for m in ctx.lobby.mines if m.owner == player.id and m.id in mine_ids]
        if len(mines) < len(mine_ids):
            report_for(player, ctx.day).notes.append(
                "Some of your mines had already exploded before you could detonate them."
            )
        blasts.extend(mines)
    if blasts:
        _explode(ctx, blasts)


def _movement_stage(ctx: _Context) -> None:
    intents: dict[str, Position] = {}
    for player in alive_players(ctx.lobby):
        plan = _plan(ctx, player)
        if plan is not None and isinstance(plan.action, EvadeAction):
            continue
        intents[player.id] = plan.move if plan is not None else _random_move(ctx, player)
    _move_subs(ctx, intents)


def _fire_torpedo_stage(ctx: _Context) -> None:
    for player in alive_players(ctx.lobby):
        plan = _plan(ctx, player)
        if not player.alive or plan is None or not isinstance(plan.action, TorpedoAction):
            continue
        _charge(player, plan)
        action = plan.action
        torpedo = Torpedo(
            id=short_id(),
            owner=player.id,
            position=step(player.position, action.direction, ctx.lobby.bounds),
            direction=action.direction,
            speed=action.speed,
            damage=action.damage,
            radius=action.radius,
            fuse_remaining=action.fuse,
            fired_day=ctx.day,
        )
        ctx.lobby.torpedoes.append(torpedo)
        if _is_torpedo_triggered(ctx.lobby, torpedo):
            _explode(ctx, [torpedo])


def _drop_mine_failure(lobby: Lobby, player: Player, action: DropMineAction) -> Optional[str]:
    own_mines = [mine for mine in lobby.mines if mine.owner == player.id]
    if action.target not in neighbors(player.position, lobby.bounds):
        return "the target tile is no longer adjacent to your submarine"
    if action.sacrifice_mine_id is not None:
        if not any(mine.id == action.sacrifice_mine_id for mine in own_mines):
            return f"mine {action.sacrifice_mine_id} no longer exists"
        own_mines = [mine for mine in own_mines if mine.id != action.sacrifice_mine_id]
    if len(own_mines) >= MINE_LIMIT:
        return f"you already have {MINE_LIMIT} mines"
    if any(mine.position == action.target for mine in own_mines):
        return "you already have a mine on that tile"
    return None


def _drop_mine_stage(ctx: _Context) -> None:
    lobby = ctx.lobby
    for player in alive_players(lobby):
        plan = _plan(ctx, player)
        if plan is None or not isinstance(plan.action, DropMineAction):
            continue
        action = plan.action

        failure = _drop_mine_failure(lobby, player, action)
        if failure:
            report_for(player, ctx.day).notes.append(f"Mine drop failed: {failure}. Queue cleared.")
            ctx.clear_queue.add(player.id)
            continue

        _charge(player, plan)
        if action.sacrifice_mine_id is not None:
            lobby.mines = [mine for mine in lobby.mines if mine.id != action.sacrifice_mine_id]
        lobby.mines.append(Mine(id=short_id(), owner=player.id, position=action.target, placed_day=ctx.day))


def _scan_stage(ctx: _Context) -> None:
    lobby = ctx.lobby
    for player in lobby.players:
        plan = _plan(ctx, player)
        can_act = player.alive or (player.eliminated_day is not None and player.eliminated_day < ctx.day)
        if not can_act or plan is None or not isinstance(plan.action, ScanAction):
            continue
        _charge(player, plan)
        target = plan.action.target

        def in_range(position: Position) -> bool:
            return distance(position, target, lobby.bounds) <= SCAN_RADIUS

        report_for(player, ctx.day).scans.append(ScanResult(
            target=target,
            subs=[
                ScannedSub(name=other.name, position=other.position)
                for other in alive_players(lobby)
                if other.id != player.id and in_range(other.position)
            ],
            mines=[ScannedMine(position=mine.position) for mine in lobby.mines if in_range(mine.position)],
            torpedoes=[
                ScannedTorpedo(position=t.position, direction=t.direction, speed=t.speed, damage=t.damage, radius=t.radius)
                for t in lobby.torpedoes
                if in_range(t.position)
            ],
        ))


def _sonar_stage(ctx: _Context) -> None:
    if ctx.day % SONAR_INTERVAL != 0:
        return
    areas: dict[Position, SonarArea] = {}
    for player in alive_players(ctx.lobby):
        center = ctx.rng.choice(tiles_in_radius(player.position, SONAR_RADIUS, ctx.lobby.bounds))
        if center in areas:
            areas[center].count += 1
        else:
            areas[center] = SonarArea(center=center, radius=SONAR_RADIUS, count=1)
    ordered = sorted(areas.values(), key=lambda area: (area.center[1], area.center[0]))
    ctx.lobby.public_log.append(SonarEvent(day=ctx.day, areas=ordered))


def _safe_zone_stage(ctx: _Context) -> None:
    lobby, day, zone = ctx.lobby, ctx.day, ctx.lobby.safe_zone
    if zone is None:
        return
    for player in alive_players(lobby):
        if distance(player.position, zone.center, lobby.bounds) > zone.radius:
            _damage(ctx, player, SAFE_ZONE_DAMAGE, "safe_zone", None)

    if is_safe_zone_shrink_day(day) and zone.radius > SAFE_ZONE_MIN_RADIUS:
        zone.radius -= 1
        lobby.public_log.append(SafeZoneShrinkEvent(day=day, radius=zone.radius))
    if is_safe_zone_shrink_day(day + 1) and zone.radius > SAFE_ZONE_MIN_RADIUS:
        lobby.public_log.append(SafeZoneWarningEvent(day=day, shrinks_on_day=day + 1, new_radius=zone.radius - 1))


def _supply_stage(ctx: _Context) -> None:
    for player in ctx.lobby.players:
        player.supply += DAILY_SUPPLY


_STAGES: list[Callable[[_Context], None]] = [
    _evade_stage,
    _torpedo_movement_stage,
    _detonate_stage,
    _movement_stage,
    _fire_torpedo_stage,
    _drop_mine_stage,
    _scan_stage,
    _sonar_stage,
    _safe_zone_stage,
    _supply_stage,
]


def resolve_day(lobby: Lobby, rng: Optional[random.Random] = None) -> Lobby:
    """Resolves one day and returns a new lobby; the input is left untouched."""
    if lobby.status != "active":
        raise GameError(f"Lobby {lobby.id} is not active", 409)

    resolved = lobby.model_copy(deep=True)
    ctx = _Context(lobby=resolved, day=resolved.current_day + 1, rng=rng or random.Random())

    _prepare_plans(ctx)
    for stage in _STAGES:
        alive_before = [player.name for player in alive_players(resolved)]
        stage(ctx)
        ctx.over = finish_if_over(resolved, ctx.day, alive_before)
        if ctx.over:
            break

    for player_id in ctx.clear_queue:
        find_player(resolved, player_id).queue = []
    resolved.current_day = ctx.day
    return resolved
