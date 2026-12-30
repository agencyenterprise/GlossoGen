"""The one tool arrange_the_board offers its players: ``move_object``."""

from collections.abc import Callable

from glossogen.scenario_contract.scenario_base import ScenarioRuntimeHandle
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenarios.arrange_the_board.events import BoardObjectMoved
from glossogen.scenarios.arrange_the_board.ids import MOVE_OBJECT_TOOL, TEAM_ID
from glossogen.scenarios.arrange_the_board.world import ArrangeTheBoardWorld, MoveRefused
from glossogen.scenarios.spot_the_intersection.board_model import (
    COLORS,
    SHAPES,
    Color,
    Shape,
    cell_label,
)
from glossogen.scenarios.spot_the_intersection.board_rendering import parse_cell_label

_DESCRIPTION = (
    "Move one object on your own board: its shape, its color, and the empty cell it goes to, "
    "named by column letter and row number (for example C4). Each object can move once, and a "
    "move is final."
)


def build_tools(
    world: ArrangeTheBoardWorld, grid_size: int, runtime_of: Callable[[], ScenarioRuntimeHandle]
) -> list[ScenarioTool]:
    """Return the ``move_object`` tool."""

    async def move_object(agent_id: str, shape: Shape, color: Color, to_cell: str) -> str:
        """Move one object on the caller's own board."""
        if shape not in SHAPES:
            raise ValueError(f"shape must be one of {', '.join(SHAPES)} (got {shape!r})")
        if color not in COLORS:
            raise ValueError(f"color must be one of {', '.join(COLORS)} (got {color!r})")
        if world.in_postmortem:
            return "Cannot move during the post-round discussion phase. Wait for the next round."
        round_number = runtime_of().current_round
        if world.outcome_of(round_number=round_number) is not None:
            return "This round has ended and been scored. Wait for the next round."
        cell = parse_cell_label(label=to_cell.strip().upper(), grid_size=grid_size)
        try:
            move = world.move(player_id=agent_id, look=(shape, color), cell=cell)
        except MoveRefused as refusal:
            return f"NOT MOVED. {refusal}"
        moves_made = world.moves_made(player_id=agent_id)
        to_label = cell_label(column=cell[0], row=cell[1])
        await runtime_of().event_logger.log(
            event=BoardObjectMoved(
                round_number=round_number,
                agent_id=agent_id,
                shape=shape,
                color=color,
                from_cell=cell_label(column=move.moved.column, row=move.moved.row),
                to_cell=to_label,
                correct=move.correct,
                moves_made=moves_made,
                moves_required=world.order_count,
                characters_used=world.characters_used(team_id=TEAM_ID),
            )
        )
        return (
            f"MOVED. Your {color} {shape} is now at {to_label}. "
            f"You have made {moves_made} of {world.order_count} moves."
        )

    return [ScenarioTool(name=MOVE_OBJECT_TOOL, description=_DESCRIPTION, executor=move_object)]
