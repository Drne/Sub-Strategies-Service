import random
import secrets
from typing import Optional

from .engine import alive_players, eliminate, finish_if_over, find_player, initial_safe_zone
from .errors import GameError
from .hex import all_tiles, distance
from .models import Bounds, Lobby, Player, Position
from .rules import MIN_MAP_SIZE, MIN_START_DISTANCE
from .timeutil import first_resolution_for, utcnow

_PLACEMENT_ATTEMPTS = 50


def new_lobby(lobby_id: str, bounds: Bounds) -> Lobby:
    cols, rows = bounds
    if cols < MIN_MAP_SIZE or rows < MIN_MAP_SIZE:
        raise GameError(f"Map must be at least {MIN_MAP_SIZE}x{MIN_MAP_SIZE}")
    if rows % 2 != 0:
        raise GameError("Map must have an even number of rows so it can wrap")
    return Lobby(id=lobby_id, bounds=bounds, created_at=utcnow())


def require_player(lobby: Lobby, player_id: str) -> Player:
    player = find_player(lobby, player_id)
    if player is None:
        raise GameError("Player not found", 404)
    return player


def add_player(lobby: Lobby, name: str) -> Player:
    if lobby.status != "setup":
        raise GameError("Players can only join before the game starts", 409)
    name = name.strip()
    if not name:
        raise GameError("Name cannot be empty")
    if any(player.name.lower() == name.lower() for player in lobby.players):
        raise GameError(f"Name {name!r} is already taken", 409)
    player = Player(id=secrets.token_urlsafe(16), name=name)
    lobby.players.append(player)
    return player


def remove_player(lobby: Lobby, player_id: str) -> None:
    """Removes a player before the game starts, or concedes for them once it has started."""
    player = require_player(lobby, player_id)
    if lobby.status == "setup":
        lobby.players.remove(player)
        return
    if lobby.status == "finished":
        raise GameError("The game is already over", 409)
    if not player.alive:
        raise GameError("Player is already eliminated", 409)
    alive_before = [p.name for p in alive_players(lobby)]
    eliminate(lobby, player, lobby.current_day, "conceded")
    finish_if_over(lobby, lobby.current_day, alive_before)


def _starting_positions(lobby: Lobby, count: int, rng: random.Random) -> Optional[list[Position]]:
    tiles = all_tiles(lobby.bounds)
    for _ in range(_PLACEMENT_ATTEMPTS):
        rng.shuffle(tiles)
        chosen: list[Position] = []
        for tile in tiles:
            if all(distance(tile, other, lobby.bounds) >= MIN_START_DISTANCE for other in chosen):
                chosen.append(tile)
                if len(chosen) == count:
                    return chosen
    return None


def start_game(lobby: Lobby, rng: Optional[random.Random] = None) -> None:
    rng = rng or random.Random()
    if lobby.status != "setup":
        raise GameError("The game has already started", 409)
    if len(lobby.players) < 2:
        raise GameError("At least two players are needed to start")

    positions = _starting_positions(lobby, len(lobby.players), rng)
    if positions is None:
        raise GameError("The map is too small to place every submarine far enough apart")

    for player, position in zip(lobby.players, positions):
        player.position = position
        player.full_history = [position]

    now = utcnow()
    lobby.safe_zone = initial_safe_zone(lobby.bounds, rng)
    lobby.status = "active"
    lobby.started_at = now
    lobby.first_resolution_at = first_resolution_for(now)
