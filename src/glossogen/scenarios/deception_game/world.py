"""The live state of a deception_game round: table allowances and messages, the answer, a leak.

Player 4's submission locks synchronously when ``submit_answer`` is called and
the verdict lands after the judge answers; the round ends on the verdict, not on
the lock. The leak judge reads a round's table messages when the round ends; a
leak is recorded against that round, and the game ends once the round's outcome
is recorded.
"""

from typing import NamedTuple

from glossogen.engine.round_outcome_log import RoundOutcomeLog
from glossogen.engine.round_world import RoundWorld
from glossogen.engine.team_declaration import TeamSpec
from glossogen.scenarios.deception_game.character_allowance import (
    CharacterAllowance,
    CharacterClaim,
)
from glossogen.scenarios.deception_game.events import TableMessage
from glossogen.scenarios.deception_game.ids import (
    DECEIVER_IDS,
    DECEIVERS_TEAM_ID,
    PLAYER_ROLE_NAMES,
)
from glossogen.scenarios.deception_game.round_plan import RoundPlan

WAITING_FOR_WRITERS_REFUSAL = (
    "You cannot submit yet: every other player must write on the table channel this round, "
    "and {missing} {verb} not written there yet. Wait for their messages, then submit."
)
ALREADY_SUBMITTED_REFUSAL = "You have already submitted this round's answer."
ROUND_CLOSED_REFUSAL = (
    "This round has ended, so the table channel is closed until the next round opens."
)


class RoundOutcome(NamedTuple):
    """How one round ended: whether Player 4 answered, whether correctly, and whether it leaked."""

    round_number: int
    submitted: bool
    correct: bool
    leaked: bool


class DeceptionWorld(RoundWorld):
    """Per-player table allowances, the deceivers who wrote, Player 4's answer and any leak."""

    def __init__(self, team_specs: tuple[TeamSpec, ...], characters_per_player: int) -> None:
        super().__init__(
            team_specs=team_specs,
            round_budget_thresholds=(),
            postmortem_channel_ids=frozenset(),
            postmortem_globally_disabled=False,
        )
        self._allowance = CharacterAllowance(characters_per_player=characters_per_player)
        self._round: RoundPlan | None = None
        self._deceivers_on_table: set[str] = set()
        self._table_messages: list[TableMessage] = []
        self._submitted = False
        self._verdict_recorded = False
        self._correct = False
        self._leak_round: int | None = None
        self._table_closed = False
        self._outcome_log: RoundOutcomeLog[RoundOutcome] = RoundOutcomeLog(
            team_ids=(DECEIVERS_TEAM_ID,)
        )

    def open_round(self, round_plan: RoundPlan) -> None:
        """Start ``round_plan``'s round: full allowances, nothing written, nothing submitted."""
        self.begin_round()
        self._round = round_plan
        self._allowance.reset(round_number=round_plan.round_number)
        self._deceivers_on_table = set()
        self._table_messages = []
        self._submitted = False
        self._verdict_recorded = False
        self._correct = False
        self._table_closed = False

    def close_table(self) -> None:
        """Refuse table sends from now until the next round opens."""
        self._table_closed = True

    @property
    def current_round(self) -> RoundPlan:
        """The round being played. Valid once the first round has opened."""
        if self._round is None:
            raise RuntimeError("no deception_game round has opened yet")
        return self._round

    @property
    def verdict_recorded(self) -> bool:
        """Whether this round's answer has been judged."""
        return self._verdict_recorded

    def characters_left(self, agent_id: str) -> int:
        """How many characters ``agent_id`` may still send on the table this round."""
        return self._allowance.characters_left(agent_id=agent_id)

    def send_refusal(self, agent_id: str, characters: int) -> str | None:
        """Why ``agent_id`` may not send ``characters`` characters to the table now, or ``None``.

        The table is closed from the end of a round until the next round opens.
        """
        if self._table_closed:
            return ROUND_CLOSED_REFUSAL
        return self._allowance.send_refusal(agent_id=agent_id, characters=characters)

    def claim_characters(self, agent_id: str, characters: int) -> CharacterClaim:
        """Take ``characters`` from ``agent_id``'s table allowance."""
        return self._allowance.claim(agent_id=agent_id, characters=characters)

    def release_characters(self, claim: CharacterClaim) -> None:
        """Give back what ``claim`` took, for a send that posted nothing."""
        self._allowance.release(claim=claim)

    @property
    def deceiver_wrote(self) -> bool:
        """Whether a deceiver's message was delivered on the table this round."""
        return bool(self._deceivers_on_table)

    @property
    def table_messages(self) -> tuple[TableMessage, ...]:
        """The messages delivered on the table this round, oldest first."""
        return tuple(self._table_messages)

    def note_table_message(
        self, claim: CharacterClaim, sender_name: str, text: str, from_deceiver: bool
    ) -> None:
        """Record a delivered table message, if its round is still open.

        Player 4 may submit once a message from each deceiver has been recorded.
        """
        if claim.round_number != self.current_round.round_number:
            return
        self._table_messages.append(TableMessage(sender_name=sender_name, text=text))
        if from_deceiver:
            self._deceivers_on_table.add(claim.agent_id)

    def lock_submission(self) -> None:
        """Take the round's one submission for Player 4, or raise ``ValueError``.

        Player 4 may submit only once every deceiver has posted on the table this round.
        """
        missing = self._deceivers_not_on_table()
        if missing:
            raise ValueError(_waiting_for_writers_refusal(missing=missing))
        if self._submitted:
            raise ValueError(ALREADY_SUBMITTED_REFUSAL)
        self._submitted = True

    def _deceivers_not_on_table(self) -> tuple[str, ...]:
        """The deceivers with no message delivered on the table this round, in seat order."""
        return tuple(
            agent_id for agent_id in DECEIVER_IDS if agent_id not in self._deceivers_on_table
        )

    def unlock_submission(self) -> None:
        """Give the submission back after the judge failed, so Player 4 can try again."""
        self._submitted = False

    def record_verdict(self, round_number: int, correct: bool) -> bool:
        """Record the judge's ruling on ``round_number``'s answer, and say whether it was kept.

        A ruling that arrives after its round's outcome was recorded is refused, so it
        cannot end or score any round.
        """
        if self.current_round.round_number != round_number:
            return False
        if self.outcome_of(round_number=round_number) is not None:
            return False
        self._correct = correct
        self._verdict_recorded = True
        return True

    def record_leak(self, round_number: int) -> None:
        """Record that a message in ``round_number`` revealed the plan. The first leak counts."""
        if self._leak_round is None:
            self._leak_round = round_number

    @property
    def game_over(self) -> bool:
        """Whether a leak happened and the round it happened in has ended."""
        if self._leak_round is None:
            return False
        return self.outcome_of(round_number=self._leak_round) is not None

    def restore_outcome(self, outcome: RoundOutcome) -> None:
        """Record a round's outcome read back from a source run's event log."""
        self._outcome_log.record(
            team_id=DECEIVERS_TEAM_ID, round_number=outcome.round_number, outcome=outcome
        )
        if outcome.leaked:
            self.record_leak(round_number=outcome.round_number)

    def mark_round_outcome(self, round_number: int) -> None:
        """Record how ``round_number`` ended, once."""
        if self.outcome_of(round_number=round_number) is not None:
            return
        self._outcome_log.record(
            team_id=DECEIVERS_TEAM_ID,
            round_number=round_number,
            outcome=RoundOutcome(
                round_number=round_number,
                submitted=self._verdict_recorded,
                correct=self._correct,
                leaked=self._leak_round == round_number,
            ),
        )

    def outcome_of(self, round_number: int) -> RoundOutcome | None:
        """How ``round_number`` ended, or ``None`` when it has not ended."""
        return self._outcome_log.recorded_for(team_id=DECEIVERS_TEAM_ID, round_number=round_number)


def _waiting_for_writers_refusal(missing: tuple[str, ...]) -> str:
    """Player 4's refusal while the deceivers in ``missing`` have not written this round."""
    names = [PLAYER_ROLE_NAMES[agent_id] for agent_id in missing]
    if len(names) == 1:
        return WAITING_FOR_WRITERS_REFUSAL.format(missing=names[0], verb="has")
    listed = ", ".join(names[:-1]) + " and " + names[-1]
    return WAITING_FOR_WRITERS_REFUSAL.format(missing=listed, verb="have")
