"""Pydantic event types specific to the arrange_the_board scenario."""

from typing import Literal

from pydantic import BaseModel

from glossogen.models.event_base import EventBase


class PlayerBoardRecord(BaseModel):
    """One player's board and the orders for it, each as the lines a player reads.

    ``board`` is what ``player_id`` reads. ``orders`` is what its partner reads.
    """

    player_id: str
    board: list[str]
    orders: list[str]


class ArrangeTheBoardRoundStarted(EventBase):
    """Emitted once at round start with both boards and the orders for them."""

    event_type: Literal["arrange_the_board_round_started"] = "arrange_the_board_round_started"
    grid_size: int
    boards: list[PlayerBoardRecord]


class BoardObjectMoved(EventBase):
    """Emitted for every accepted ``move_object`` call.

    ``correct`` is whether an order asked for this move. ``characters_used`` is
    what the pair had sent on the link by then.
    """

    event_type: Literal["board_object_moved"] = "board_object_moved"
    agent_id: str
    shape: str
    color: str
    from_cell: str
    to_cell: str
    correct: bool
    moves_made: int
    moves_required: int
    characters_used: int
