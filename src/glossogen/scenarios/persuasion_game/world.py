"""The live state of a persuasion_game round: who has sent a message, characters, the answer.

A send claims its characters before it is published and gives them back if
nothing was sent, with no await in between, so two sends a player makes at once
cannot both pass a check only one of them should pass. The submission locks
synchronously when ``submit_answer`` is called and the verdict lands after the
judge answers; the round ends on the verdict, not on the lock. The submission is
refused until each player other than the submitter has sent a message that round.
"""

from typing import NamedTuple

from glossogen.engine.round_outcome_log import RoundOutcomeLog
from glossogen.engine.round_world import RoundWorld
from glossogen.engine.team_declaration import TeamSpec
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, PLAYER_ROLE_NAMES, TEAM_ID
from glossogen.scenarios.persuasion_game.round_plan import RoundPlan


def listed_names(agent_ids: list[str]) -> str:
    """The players' names as an English list: "Player 2", "Player 2 and Player 4", and so on."""
    names = [PLAYER_ROLE_NAMES[agent_id] for agent_id in agent_ids]
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} and {names[-1]}"


class RoundOutcome(NamedTuple):
    """How one round ended: who was to submit, whether they did, and whether it was correct."""

    round_number: int
    submitter_id: str
    submitted: bool
    correct: bool


class CharacterClaim(NamedTuple):
    """What one send took from its sender's allowance, and in which round."""

    agent_id: str
    characters: int
    round_number: int


class PersuasionWorld(RoundWorld):
    """Per-player character allowances and the round's single submission."""

    def __init__(self, team_specs: tuple[TeamSpec, ...], characters_per_player: int) -> None:
        super().__init__(
            team_specs=team_specs,
            round_budget_thresholds=(),
            postmortem_channel_ids=frozenset(),
            postmortem_globally_disabled=False,
        )
        self._characters_per_player = characters_per_player
        self._characters_sent: dict[str, int] = {}
        self._posted: set[str] = set()
        self._round: RoundPlan | None = None
        self._submitted = False
        self._verdict_recorded = False
        self._correct = False
        self._outcome_log: RoundOutcomeLog[RoundOutcome] = RoundOutcomeLog(team_ids=(TEAM_ID,))

    def open_round(self, round_plan: RoundPlan) -> None:
        """Start ``round_plan``'s round with every allowance full and nothing submitted."""
        self.begin_round()
        self._round = round_plan
        self._characters_sent = {}
        self._posted = set()
        self._submitted = False
        self._verdict_recorded = False
        self._correct = False

    @property
    def current_round(self) -> RoundPlan:
        """The round being played. Valid once the first round has opened."""
        if self._round is None:
            raise RuntimeError("no persuasion_game round has opened yet")
        return self._round

    @property
    def verdict_recorded(self) -> bool:
        """Whether this round's answer has been judged."""
        return self._verdict_recorded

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

    def claim_characters(self, agent_id: str, characters: int) -> CharacterClaim:
        """Take ``characters`` from ``agent_id``'s allowance. Call after ``send_refusal`` passed."""
        self._characters_sent[agent_id] = self._characters_sent.get(agent_id, 0) + characters
        return CharacterClaim(
            agent_id=agent_id,
            characters=characters,
            round_number=self.current_round.round_number,
        )

    def release_characters(self, claim: CharacterClaim) -> None:
        """Give back what ``claim`` took, for a send that posted nothing.

        A claim from a round that has since ended is dropped: opening the next round
        already gave every player a full allowance.
        """
        if claim.round_number != self.current_round.round_number:
            return
        self._characters_sent[claim.agent_id] -= claim.characters

    def record_post(self, claim: CharacterClaim) -> None:
        """Note that ``claim``'s sender sent a message, unless its round has since ended."""
        if claim.round_number != self.current_round.round_number:
            return
        self._posted.add(claim.agent_id)

    def players_yet_to_post(self) -> list[str]:
        """The players other than the submitter who have sent no message on the table this round."""
        submitter_id = self.current_round.submitter_id
        return [
            agent_id
            for agent_id in PLAYER_IDS
            if agent_id != submitter_id and agent_id not in self._posted
        ]

    def lock_submission(self, agent_id: str) -> None:
        """Take the round's one submission for ``agent_id``, or raise ``ValueError``."""
        submitter_id = self.current_round.submitter_id
        if agent_id != submitter_id:
            raise ValueError(
                f"Only {PLAYER_ROLE_NAMES[submitter_id]} submits this round. "
                "Talk on the table channel instead."
            )
        if self._submitted:
            raise ValueError("You have already submitted this round's answer.")
        yet_to_post = self.players_yet_to_post()
        if yet_to_post:
            names = listed_names(agent_ids=yet_to_post)
            raise ValueError(
                "You can submit only after each other player has sent a message on the "
                f"table this round. Not yet sent one: {names}."
            )
        self._submitted = True

    def unlock_submission(self) -> None:
        """Give the submission back after the judge failed, so the submitter can try again."""
        self._submitted = False

    def record_verdict(self, round_number: int, correct: bool) -> bool:
        """Record the judge's ruling on ``round_number``'s submission, and say whether it was kept.

        A ruling that arrives after its round's outcome was recorded is refused. That
        covers a ruling that arrives once the next round is open, one that arrives
        between the round's end and the next round, and one after the last round. A
        refused ruling cannot end or score any round.
        """
        if self.current_round.round_number != round_number:
            return False
        if self.outcome_of(round_number=round_number) is not None:
            return False
        self._correct = correct
        self._verdict_recorded = True
        return True

    def restore_outcome(self, outcome: RoundOutcome) -> None:
        """Record a round's outcome read back from a source run's event log."""
        self._outcome_log.record(
            team_id=TEAM_ID, round_number=outcome.round_number, outcome=outcome
        )

    def mark_round_outcome(self, round_number: int) -> None:
        """Record how ``round_number`` ended, once."""
        if self._outcome_log.recorded_for(team_id=TEAM_ID, round_number=round_number) is not None:
            return
        self._outcome_log.record(
            team_id=TEAM_ID,
            round_number=round_number,
            outcome=RoundOutcome(
                round_number=round_number,
                submitter_id=self.current_round.submitter_id,
                submitted=self._verdict_recorded,
                correct=self._correct,
            ),
        )

    def outcome_of(self, round_number: int) -> RoundOutcome | None:
        """How ``round_number`` ended, or ``None`` when it has not ended."""
        return self._outcome_log.recorded_for(team_id=TEAM_ID, round_number=round_number)
