"""Script gates for persuasion_game: hold a script until a round opens or players have posted.

A ``read_notifications`` wait for the next round returns at once when an earlier round's
notice is still unread, so a script that counts rounds by its own waits can run ahead of
the game. These gates tie a turn to the round it belongs to.
"""

from glossogen.models.event import MessageSent
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS
from glossogen.testing.scripted_agent import EventGate


def players_other_than(agent_id: str) -> tuple[str, ...]:
    """Every player but ``agent_id``."""
    return tuple(other for other in PLAYER_IDS if other != agent_id)


def once_round_opened(round_number: int) -> EventGate:
    """Holds a script until ``round_number`` has opened."""

    def the_round_opened(event: dict[str, object]) -> bool:
        return (
            event["event_type"] == "persuasion_round_opened"
            and event["round_number"] == round_number
        )

    return EventGate(matches=the_round_opened, description=f"round {round_number} opens")


def once_posted(agent_ids: tuple[str, ...], round_number: int) -> EventGate:
    """Holds a script until each of ``agent_ids`` has posted in ``round_number``."""
    waiting_for = set(agent_ids)
    posted: set[str] = set()

    def the_last_of_them_posted(event: dict[str, object]) -> bool:
        if event["event_type"] != "message_sent" or event["round_number"] != round_number:
            return False
        posted.add(MessageSent.model_validate(event).message.sender_agent_id)
        return waiting_for <= posted

    return EventGate(
        matches=the_last_of_them_posted,
        description=f"{', '.join(agent_ids)} post in round {round_number}",
    )
