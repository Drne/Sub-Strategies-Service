from .models import Bounds, Direction, Position

DIRECTIONS = [
    Direction.EAST,
    Direction.NORTH_EAST,
    Direction.NORTH_WEST,
    Direction.WEST,
    Direction.SOUTH_WEST,
    Direction.SOUTH_EAST,
]

# Offset deltas for the odd-r layout, keyed by row parity, in DIRECTIONS order. Row -1 is north.
_OFFSET_DELTAS = {
    0: [(1, 0), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1)],
    1: [(1, 0), (1, -1), (0, -1), (-1, 0), (0, 1), (1, 1)],
}


def wrap(pos: Position, bounds: Bounds) -> Position:
    return (pos[0] % bounds[0], pos[1] % bounds[1])


def in_bounds(pos: Position, bounds: Bounds) -> bool:
    return 0 <= pos[0] < bounds[0] and 0 <= pos[1] < bounds[1]


def step(pos: Position, direction: Direction, bounds: Bounds) -> Position:
    dc, dr = _OFFSET_DELTAS[pos[1] & 1][DIRECTIONS.index(direction)]
    return wrap((pos[0] + dc, pos[1] + dr), bounds)


def neighbors(pos: Position, bounds: Bounds) -> list[Position]:
    return [step(pos, direction, bounds) for direction in DIRECTIONS]


def is_adjacent(a: Position, b: Position, bounds: Bounds) -> bool:
    return b in neighbors(a, bounds)


def _to_axial(pos: Position) -> tuple[int, int]:
    col, row = pos
    return (col - (row - (row & 1)) // 2, row)


def _axial_distance(a: Position, b: Position) -> int:
    aq, ar = _to_axial(a)
    bq, br = _to_axial(b)
    dq, dr = aq - bq, ar - br
    return (abs(dq) + abs(dr) + abs(dq + dr)) // 2


def distance(a: Position, b: Position, bounds: Bounds) -> int:
    """Hex distance on the wrapped map: the shortest distance to any wrapped copy of `b`."""
    cols, rows = bounds
    return min(
        _axial_distance(a, (b[0] + i * cols, b[1] + j * rows))
        for i in (-1, 0, 1)
        for j in (-1, 0, 1)
    )


def all_tiles(bounds: Bounds) -> list[Position]:
    cols, rows = bounds
    return [(col, row) for row in range(rows) for col in range(cols)]


def tiles_in_radius(center: Position, radius: int, bounds: Bounds) -> list[Position]:
    return [tile for tile in all_tiles(bounds) if distance(center, tile, bounds) <= radius]


def max_distance_from(center: Position, bounds: Bounds) -> int:
    return max(distance(center, tile, bounds) for tile in all_tiles(bounds))
