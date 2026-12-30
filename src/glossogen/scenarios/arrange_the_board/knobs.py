"""Configuration knobs for the arrange_the_board scenario."""

from typing import Self

from pydantic import Field, model_validator

from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.spot_the_intersection.board_model import COLORS, MAX_GRID_SIZE, SHAPES


class ArrangeTheBoardKnobs(BaseKnobs):
    """Knobs for a run of arrange_the_board.

    ``seed`` generates the boards and the orders. ``grid_size`` is the squares per
    side of a board. Each board holds ``object_count`` objects, no two with the
    same color and shape, and ``order_count`` of them have to move.
    """

    seed: int
    grid_size: int = Field(ge=1, le=MAX_GRID_SIZE)
    object_count: int = Field(ge=1, le=len(COLORS) * len(SHAPES))
    order_count: int = Field(ge=1)

    @model_validator(mode="after")
    def _validate_boards_can_be_built(self) -> Self:
        if self.order_count > self.object_count:
            raise ValueError(
                f"order_count ({self.order_count}) must not exceed object_count "
                f"({self.object_count}): each order moves a different object"
            )
        cells = self.grid_size * self.grid_size
        if self.object_count + self.order_count > cells:
            raise ValueError(
                f"a {self.grid_size}x{self.grid_size} board has {cells} cells, too few for "
                f"{self.object_count} objects and {self.order_count} empty cells to move to"
            )
        return self

    @model_validator(mode="after")
    def _validate_unsupported_platform_knobs(self) -> Self:
        if self.scheduled_events:
            raise ValueError("arrange_the_board does not support scheduled_events")
        if self.channel_noise_level > 0:
            raise ValueError("arrange_the_board does not support channel noise")
        return self
