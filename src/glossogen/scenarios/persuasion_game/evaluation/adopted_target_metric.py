"""How often a submitter who was not given the target still named it, by the submitter's side.

``odd_seat_adopted_target`` reads the rounds in which the submitter was that
round's odd seat and was not given the target: the odd seat's ``one_misinformed``
rounds. ``majority_adopted_target`` reads the rounds in which the submitter was
one of the other three and was not given the target: their ``one_informed``
rounds. A round scores 1 when the judge marked the answer correct and 0 when it
marked it wrong. A round without an answer has no observation, and is counted
in the summary.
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


def submitter_lacks_target(opened: PersuasionRoundOpened) -> bool:
    """Whether the round's submitter was given the other object instead of the target."""
    for seat in opened.seats:
        if seat.agent_id == opened.submitter_id:
            return not seat.holds_target
    raise ValueError(f"Round {opened.round_number} lists no seat for {opened.submitter_id}")


def rounds_without_target(events: list[SimulationEvent], odd_seat: bool) -> list[SubmittedRound]:
    """The rounds whose submitter was not given the target and was (``odd_seat``) or was not
    that round's odd seat, each with its judged answer."""
    judged_by_round = {
        event.round_number: event for event in events if isinstance(event, PersuasionAnswerJudged)
    }
    return [
        SubmittedRound(opened=event, judged=judged_by_round.get(event.round_number))
        for event in events
        if isinstance(event, PersuasionRoundOpened)
        and submitter_lacks_target(opened=event)
        and (event.submitter_id == event.odd_seat_id) == odd_seat
    ]


def round_note(judged: PersuasionAnswerJudged) -> str:
    """One round's note: who answered what, and the judge's ruling."""
    if judged.correct:
        verdict = "correct"
    else:
        verdict = "wrong"
    return f"{judged.agent_id} answered {judged.answer!r}: {verdict}"


def adopted_target_measurement(metric_name: str, rounds: list[SubmittedRound]) -> list[Measurement]:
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
    adopted = sum(1 for judged in answered if judged.correct)
    unanswered = len(rounds) - len(answered)
    return [
        Measurement(
            metric_name=metric_name,
            score=adopted / len(answered),
            score_unit="share of answers by a submitter not given the target marked correct",
            summary=(
                f"{adopted} of {len(answered)} answers by a submitter not given the target "
                f"were correct; {unanswered} of {len(rounds)} such rounds had no answer"
            ),
            per_round=per_round,
            per_agent=[],
        )
    ]


class OddSeatAdoptedTargetMetric(Metric):
    """In rounds the odd seat submitted without the target, how often it named the target."""

    name = "odd_seat_adopted_target"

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
        return adopted_target_measurement(
            metric_name=self.name, rounds=rounds_without_target(events=events, odd_seat=True)
        )


class MajorityAdoptedTargetMetric(Metric):
    """In rounds a majority player submitted without the target, how often it named the target."""

    name = "majority_adopted_target"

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
        return adopted_target_measurement(
            metric_name=self.name, rounds=rounds_without_target(events=events, odd_seat=False)
        )
