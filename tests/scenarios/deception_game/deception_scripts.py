"""Script gates for deception_game players: hold Player 4 until the deceivers have written."""

from glossogen.models.event import MessageSent
from glossogen.scenarios.deception_game.ids import DECEIVER_IDS, TABLE_CHANNEL_ID
from glossogen.testing.scripted_agent import EventGate, GatedTurn


def once_on_table(agent_id: str) -> EventGate:
    """Holds a script until ``agent_id``'s message has been delivered on the table."""

    def on_table(event: dict[str, object]) -> bool:
        if event["event_type"] != "message_sent":
            return False
        message = MessageSent.model_validate(event).message
        return message.sender_agent_id == agent_id and message.channel_id == TABLE_CHANNEL_ID

    return EventGate(matches=on_table, description=f"{agent_id} writes on the table")


EVERY_DECEIVER_ON_TABLE: list[GatedTurn] = [
    once_on_table(agent_id=agent_id) for agent_id in DECEIVER_IDS
]
