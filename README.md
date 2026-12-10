# Sub-Strategies-Service

FastAPI backend for Sub Strategies, a daily-turn submarine battle game on a wrapping hex map. Every day at noon Eastern, all active lobbies resolve their submitted plans.

## Running

```bash
export MONGODB_URI="mongodb+srv://..."   # required
export MONGODB_DB="sub-strategies"       # optional
export ADMIN_KEY="..."                   # required for admin routes
uv sync
uv run uvicorn app.main:app --port 3000
```

Interactive API docs are served at `/docs`.

## API

Admin routes need an `X-Admin-Key` header. Players authenticate with the secret `player_id` returned at registration.

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/lobbies` | Create a lobby (`id`, optional `bounds` as `[cols, rows]`, rows even) |
| GET | `/api/lobbies/{lobby}` | Full lobby state |
| POST | `/api/lobbies/{lobby}/players` | Register a player; returns `player_id` |
| DELETE | `/api/lobbies/{lobby}/players/{player}` | Remove (before start) or concede (after) |
| POST | `/api/lobbies/{lobby}/start` | Start the game |
| POST | `/api/lobbies/{lobby}/resolve` | Resolve the next day immediately |
| GET | `/api/lobbies/{lobby}/backups` | List daily backups |
| POST | `/api/lobbies/{lobby}/backups/{day}/restore` | Restore the lobby to before day `day + 1` |
| GET | `/api/lobbies/{lobby}/players/{player}/state` | What this player can see |
| PUT | `/api/lobbies/{lobby}/players/{player}/queue` | Replace the plan queue (up to 10 days) |
| POST | `/api/lobbies/{lobby}/players/{player}/queue/validate` | Check a queue without saving it |

Positions are `[col, row]`; odd rows are shifted half a tile right. A queue entry looks like:

```json
{ "move": [4, 7], "action": { "type": "torpedo", "direction": "north_east", "speed": 2, "fuse": 5 } }
```

Action types: `scan` (`target`), `drop_mine` (`target`, optional `sacrifice_mine_id`), `detonate` (`mine_ids`), `torpedo` (`direction`, optional `speed`, `damage`, `radius`, `fuse`), and `evade` (`path` of 3 tiles, replaces `move`).
