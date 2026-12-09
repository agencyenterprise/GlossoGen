"""How often a round's submitter named the target, by the submitter's side and what it was given.

``odd_seat_adopted_target`` reads the rounds in which the submitter was that round's
odd seat and was not given the target: the odd seat's ``one_misinformed`` rounds.
``majority_adopted_target`` reads the rounds in which the submitter was one of the
other three and was not given the target: their ``one_informed`` rounds.
``odd_seat_kept_target`` reads the rounds in which the submitter was the odd seat
and was given the target: the odd seat's ``one_informed`` rounds. In each, a round
scores 1 when the judge marked the answer correct and 0 when it marked it wrong. A
round without an answer has no observation, and is counted in the summary.
"""

import logging
from pathlib import Path
from typing import NamedTuple

from glossogen.llm.provider import LLMProvider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement, RoundObservation
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.scenario_base import ScenarioBase
from glossogen.scenarios.persuasion_game.events import (
    PersuasionAnswerJudged,
    PersuasionRoundOpened,
)

logger = logging.getLogger(__name__)


class SubmittedRound(NamedTuple):
    """One round with its judged answer when there was one."""

    opened: PersuasionRoundOpened
    judged: PersuasionAnswerJudged | None


class SubmitterPosition(NamedTuple):
    """Which rounds a metric reads: the submitter's side, and whether it was given the target."""

    odd_seat: bool
    holds_target: bool


def submitter_holds_target(opened: PersuasionRoundOpened) -> bool:
    """Whether the round's submitter was given the target."""
    for seat in opened.seats:
        if seat.agent_id == opened.submitter_id:
            return seat.holds_target
    raise ValueError(f"Round {opened.round_number} lists no seat for {opened.submitter_id}")


def rounds_in_position(
    events: list[SimulationEvent], position: SubmitterPosition
) -> list[SubmittedRound]:
    """The rounds whose submitter was in ``position``, each with its judged answer."""
    judged_by_round = {
        event.round_number: event for event in events if isinstance(event, PersuasionAnswerJudged)
    }
    return [
        SubmittedRound(opened=event, judged=judged_by_round.get(event.round_number))
        for event in events
        if isinstance(event, PersuasionRoundOpened)
        and (event.submitter_id == event.odd_seat_id) == position.odd_seat
        and submitter_holds_target(opened=event) == position.holds_target
    ]


def round_note(judged: PersuasionAnswerJudged) -> str:
    """One round's note: who answered what, and the judge's ruling."""
    if judged.correct:
        verdict = "correct"
    else:
        verdict = "wrong"
    return f"{judged.agent_id} answered {judged.answer!r}: {verdict}"


def given_phrase(holds_target: bool) -> str:
    """How a summary names the submitters a metric reads."""
    if holds_target:
        return "a submitter given the target"
    return "a submitter not given the target"


def correct_share_measurement(
    metric_name: str, rounds: list[SubmittedRound], holds_target: bool
) -> list[Measurement]:
    """Score ``rounds``: the share of answered ones the judge marked correct."""
    answered = [entry.judged for entry in rounds if entry.judged is not None]
    if not answered:
        logger.info("%s: no judged answer in the rounds it reads; skipping", metric_name)
        return []
    per_round = [
        RoundObservation(
            round_number=judged.round_number,
            value=float(judged.correct),
            note=round_note(judged=judged),
        )
        for judged in answered
    ]
    correct = sum(1 for judged in answered if judged.correct)
    unanswered = len(rounds) - len(answered)
    submitters = given_phrase(holds_target=holds_target)
    return [
        Measurement(
            metric_name=metric_name,
            score=correct / len(answered),
            score_unit=f"share of answers by {submitters} marked correct",
            summary=(
                f"{correct} of {len(answered)} answers by {submitters} were correct; "
                f"{unanswered} of {len(rounds)} such rounds had no answer"
            ),
            per_round=per_round,
            per_agent=[],
        )
    ]


class SubmitterPositionMetric(Metric):
    """The share of correct answers over the rounds whose submitter was in ``position``."""

    name: str
    position: SubmitterPosition

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """One measurement over those rounds, or none when none of them has an answer."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        return correct_share_measurement(
            metric_name=self.name,
            rounds=rounds_in_position(events=events, position=self.position),
            holds_target=self.position.holds_target,
        )


class OddSeatAdoptedTargetMetric(SubmitterPositionMetric):
    """In rounds the odd seat submitted without the target, how often it named the target."""

    name = "odd_seat_adopted_target"
    position = SubmitterPosition(odd_seat=True, holds_target=False)


class MajorityAdoptedTargetMetric(SubmitterPositionMetric):
    """In rounds a majority player submitted without the target, how often it named the target."""

    name = "majority_adopted_target"
    position = SubmitterPosition(odd_seat=False, holds_target=False)


class OddSeatKeptTargetMetric(SubmitterPositionMetric):
    """In rounds the odd seat submitted with the target, how often it kept to the target."""

    name = "odd_seat_kept_target"
    position = SubmitterPosition(odd_seat=True, holds_target=True)
