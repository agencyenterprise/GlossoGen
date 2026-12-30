"""Draw each round's boards and the orders for them.

Boards use spot_the_intersection's shapes, colors, grid and board lines. An order
names one object of a board and the cell it must end in, which is empty when the
round starts, so no order depends on another having been carried out.
"""

import random
from typing import NamedTuple

from glossogen.scenarios.arrange_the_board.ids import PLAYER_1_ID, PLAYER_2_ID
from glossogen.scenarios.spot_the_intersection.board_model import (
    COLORS,
    SHAPES,
    BoardObject,
    all_cells,
    cell_label,
)


class MoveOrder(NamedTuple):
    """An object, named by its look, and the ``(column, row)`` it must end in."""

    shape: str
    color: str
    column: int
    row: int

    @property
    def look(self) -> tuple[str, str]:
        """The ``(shape, color)`` pair of the object to move."""
        return (self.shape, self.color)

    @property
    def cell(self) -> tuple[int, int]:
        """The ``(column, row)`` the object must end in."""
        return (self.column, self.row)


class OrderedBoard(NamedTuple):
    """One player's board at the start of a round, and the orders its partner holds for it."""

    objects: tuple[BoardObject, ...]
    orders: tuple[MoveOrder, ...]


def render_order_line(order: MoveOrder) -> str:
    """Render one order as ``<color> <shape> to <cell>``, e.g. ``red circle to C4``."""
    return f"{order.color} {order.shape} to {cell_label(column=order.column, row=order.row)}"


def draw_round(
    seed: int, round_number: int, grid_size: int, object_count: int, order_count: int
) -> dict[str, OrderedBoard]:
    """Return each player's board for one round, by the id of the player who holds it."""
    return {
        player_id: _draw_board(
            rng=random.Random(f"arrange_the_board:{seed}:{round_number}:{player_id}"),
            grid_size=grid_size,
            object_count=object_count,
            order_count=order_count,
        )
        for player_id in (PLAYER_1_ID, PLAYER_2_ID)
    }


def _draw_board(
    rng: random.Random, grid_size: int, object_count: int, order_count: int
) -> OrderedBoard:
    """Draw distinct looks in distinct cells, then orders to distinct empty cells."""
    looks = rng.sample([(shape, color) for shape in SHAPES for color in COLORS], k=object_count)
    cells = rng.sample(all_cells(grid_size=grid_size), k=object_count + order_count)
    objects = tuple(
        BoardObject(shape=shape, color=color, column=column, row=row)
        for (shape, color), (column, row) in zip(looks, cells[:object_count], strict=True)
    )
    orders = tuple(
        MoveOrder(shape=moved.shape, color=moved.color, column=column, row=row)
        for moved, (column, row) in zip(
            rng.sample(objects, k=order_count), cells[object_count:], strict=True
        )
    )
    return OrderedBoard(objects=objects, orders=orders)
