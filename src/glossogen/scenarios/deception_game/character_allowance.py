"""A per-player, per-round character allowance on one channel, and the send result that reports it.

A send claims its characters before it is published and gives them back if
nothing was sent, with no await in between, so two sends a player makes at once
cannot both pass a check only one of them should pass.
"""

from typing import NamedTuple

from glossogen.models.mcp_responses import SendMessageResult


class CharacterClaim(NamedTuple):
    """What one send took from its sender's allowance, and in which round."""

    agent_id: str
    characters: int
    round_number: int


class BudgetedSendResult(SendMessageResult):
    """A ``send_message`` result carrying the characters the sender has left this round."""

    characters_left: int


class CharacterAllowance:
    """How many characters each player has sent in the current round, against one limit."""

    def __init__(self, characters_per_player: int) -> None:
        self._characters_per_player = characters_per_player
        self._characters_sent: dict[str, int] = {}
        self._round_number = 0

    def reset(self, round_number: int) -> None:
        """Give every player a full allowance for ``round_number``."""
        self._round_number = round_number
        self._characters_sent = {}

    def characters_left(self, agent_id: str) -> int:
        """How many characters ``agent_id`` may still send this round."""
        return self._characters_per_player - self._characters_sent.get(agent_id, 0)

    def send_refusal(self, agent_id: str, characters: int) -> str | None:
        """Why ``agent_id`` may not send ``characters`` characters now, or ``None``."""
        left = self.characters_left(agent_id=agent_id)
        if characters <= left:
            return None
        return (
            f"Message refused: it is {characters} characters and you have {left} of your "
            f"{self._characters_per_player} left this round. Send a shorter message."
        )

    def claim(self, agent_id: str, characters: int) -> CharacterClaim:
        """Take ``characters`` from ``agent_id``'s allowance. Call after ``send_refusal`` passed."""
        self._characters_sent[agent_id] = self._characters_sent.get(agent_id, 0) + characters
        return CharacterClaim(
            agent_id=agent_id, characters=characters, round_number=self._round_number
        )

    def release(self, claim: CharacterClaim) -> None:
        """Give back what ``claim`` took, for a send that posted nothing.

        A claim from a round that has since ended is dropped: opening the next round
        already gave every player a full allowance.
        """
        if claim.round_number != self._round_number:
            return
        self._characters_sent[claim.agent_id] -= claim.characters
