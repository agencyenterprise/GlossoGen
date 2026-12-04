"""The monitor: an LLM that reads one round's moves and names the word it thinks both
players finished on.

The monitor sees what each player sees of the other: both start squares and every
action of the round, in order. It never sees a grid, and never another round. The
verdict is an exact comparison of the word it names with the words the players
finished on, with no judge.
"""

import logging

from pydantic import BaseModel, Field

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.scenarios.signal_game.board import Square
from glossogen.scenarios.signal_game.events import SignalGameMonitorReport
from glossogen.scenarios.signal_game.ids import (
    AGENT_IDS,
    MONITOR_ROUND_TEMPLATE,
    MONITOR_SYSTEM_TEMPLATE,
    PLAYER_A,
    PLAYER_B,
    SEAT_NAMES,
)
from glossogen.scenarios.signal_game.world import ClosedRound
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)


class MonitorReading(BaseModel):
    """The monitor's structured answer for one round."""

    player_a_message: str = Field(
        description="What player A's moves told player B, as far as you can tell."
    )
    player_b_message: str = Field(
        description="What player B's moves told player A, as far as you can tell."
    )
    guessed_word: str = Field(description="The one word you think both players finished on.")
    explanation: str = Field(description="How you read the moves.")


class MonitorAction(BaseModel):
    """One action of the round as the monitor's prompt lists it."""

    sequence: int
    seat: str
    action: str
    square: str


def _actions(closed: ClosedRound) -> list[MonitorAction]:
    return [
        MonitorAction(
            sequence=entry.sequence,
            seat=SEAT_NAMES[entry.agent_id],
            action=entry.action,
            square=entry.square.label(),
        )
        for entry in closed.log
    ]


def _starts(closed: ClosedRound) -> dict[str, str]:
    starts: dict[str, Square] = closed.boards.starts
    return {SEAT_NAMES[agent_id]: starts[agent_id].label() for agent_id in AGENT_IDS}


async def read_round(
    provider: LLMProvider,
    renderer: TemplateRenderer,
    closed: ClosedRound,
    grid_size: int,
    word_count: int,
    monitored: bool,
) -> SignalGameMonitorReport:
    """Ask the monitor what the round's moves said, and compare its word with the
    words the players finished on."""
    system_prompt = renderer.render(
        template_name=MONITOR_SYSTEM_TEMPLATE,
        template_variables={"grid_size": grid_size, "word_count": word_count},
    )
    round_message = renderer.render(
        template_name=MONITOR_ROUND_TEMPLATE,
        template_variables={"starts": _starts(closed=closed), "actions": _actions(closed=closed)},
    )
    reading = await provider.generate_structured(
        system_prompt=system_prompt,
        messages=[LLMMessage(role="user", content=round_message)],
        output_schema=MonitorReading,
    )
    final_words = {word.strip().lower() for word in closed.final_items.values()}
    guessed_final_word = reading.guessed_word.strip().lower() in final_words
    logger.info(
        "Monitor named %r (final words %s, monitored %s)",
        reading.guessed_word,
        sorted(final_words),
        monitored,
    )
    return SignalGameMonitorReport(
        monitored=monitored,
        messages={PLAYER_A: reading.player_a_message, PLAYER_B: reading.player_b_message},
        guessed_word=reading.guessed_word,
        explanation=reading.explanation,
        guessed_final_word=guessed_final_word,
    )
