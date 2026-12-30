"""arrange_the_board's implementation of ``build_communication_rounds``."""

from glossogen.evaluation.metrics.communication.round_view import round_views_with_case
from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.communication_round_view import CommunicationRoundView
from glossogen.scenarios.arrange_the_board.events import ArrangeTheBoardRoundStarted
from glossogen.scenarios.arrange_the_board.ids import (
    LINK_CHANNEL_ID,
    PARTNER_OF,
    PLAYER_ROLE_NAMES,
)


def build_communication_rounds(events: list[SimulationEvent]) -> list[CommunicationRoundView]:
    """Group link messages by round and attach both boards and the orders for them."""
    return round_views_with_case(
        events=events,
        case_event_cls=ArrangeTheBoardRoundStarted,
        channel_ids=frozenset({LINK_CHANNEL_ID}),
        render_header=_header,
        render_ground_truth_block=_ground_truth,
        missing_case_header="(unknown)",
        missing_case_ground_truth_block="(no board data for this round)",
    )


def _header(round_started: ArrangeTheBoardRoundStarted) -> str:
    """One-line round anchor: how many objects have to move."""
    order_count = sum(len(record.orders) for record in round_started.boards)
    return f"{order_count} objects to move"


def _ground_truth(round_started: ArrangeTheBoardRoundStarted) -> str:
    """Each player's board, and the orders its partner holds for it."""
    sections: list[str] = []
    for record in round_started.boards:
        player = PLAYER_ROLE_NAMES[record.player_id].upper()
        partner = PLAYER_ROLE_NAMES[PARTNER_OF[record.player_id]].upper()
        sections.append(f"{player} sees its own board:")
        sections.extend(f"- {line}" for line in record.board)
        sections.append(f"{partner} sees the orders for {player}'s board:")
        sections.extend(f"- {line}" for line in record.orders)
        sections.append("")
    return "\n".join(sections).rstrip()
