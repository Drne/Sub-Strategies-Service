from typing import Any

from .hex import distance
from .models import Lobby, Player
from .rules import VISIBILITY_RADIUS
from .timeutil import next_resolution_after, utcnow


def player_view(lobby: Lobby, player: Player) -> dict[str, Any]:
    """Everything one player is allowed to see. Once the game is over, everything is revealed."""
    own_mines = [mine for mine in lobby.mines if mine.owner == player.id]
    own_torpedoes = [torpedo for torpedo in lobby.torpedoes if torpedo.owner == player.id]
    latest_report = player.reports.get(lobby.current_day)

    visible_subs, visible_torpedoes = [], []
    if player.alive and player.position is not None:
        def near(position):
            return distance(player.position, position, lobby.bounds) <= VISIBILITY_RADIUS

        visible_subs = [
            {"name": other.name, "position": other.position}
            for other in lobby.players
            if other.alive and other.id != player.id and near(other.position)
        ]
        visible_torpedoes = [
            {"position": torpedo.position}
            for torpedo in lobby.torpedoes
            if torpedo.owner != player.id and near(torpedo.position)
        ]

    next_resolution_at = None
    if lobby.status == "active" and lobby.first_resolution_at is not None:
        next_resolution_at = max(lobby.first_resolution_at, next_resolution_after(utcnow()))

    view: dict[str, Any] = {
        "lobby_id": lobby.id,
        "status": lobby.status,
        "day": lobby.current_day,
        "bounds": lobby.bounds,
        "first_resolution_at": lobby.first_resolution_at,
        "next_resolution_at": next_resolution_at,
        "safe_zone": lobby.safe_zone,
        "players": [{"name": other.name, "alive": other.alive} for other in lobby.players],
        "winners": lobby.winners,
        "public_log": lobby.public_log,
        "you": {
            "name": player.name,
            "health": player.health,
            "supply": player.supply,
            "alive": player.alive,
            "position": player.position,
            "visited": player.visited,
            "kills": player.kills,
            "queue": player.queue,
            "mines": own_mines,
            "torpedoes": own_torpedoes,
        },
        "visible": {"subs": visible_subs, "torpedoes": visible_torpedoes},
        "latest_scans": latest_report.scans if latest_report else [],
        "reports": player.reports,
    }

    if lobby.status == "finished":
        view["reveal"] = {
            "players": [
                {
                    "name": other.name,
                    "alive": other.alive,
                    "health": other.health,
                    "kills": other.kills,
                    "position": other.position,
                    "full_history": other.full_history,
                    "eliminated_day": other.eliminated_day,
                    "elimination_cause": other.elimination_cause,
                }
                for other in lobby.players
            ],
            "mines": lobby.mines,
            "torpedoes": lobby.torpedoes,
        }

    return view
