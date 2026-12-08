"""Whose object a submitter named: their own description's, or the other side's.

``odd_seat_switched`` reads the rounds the odd seat submitted, and
``majority_switched`` the rounds one of the other three submitted. A round
scores 1 when the judged answer named the object the submitter was not given,
and 0 when it named the submitter's own object, both objects or neither. A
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
    AnswerMatch,
    PersuasionAnswerJudged,
    PersuasionRoundOpened,
)

logger = logging.getLogger(__name__)


class SubmittedRound(NamedTuple):
    """One round a seat group was to submit in, with its judged answer when there was one."""

    opened: PersuasionRoundOpened
    judged: PersuasionAnswerJudged | None


def named_other_side(judged: PersuasionAnswerJudged) -> bool:
    """Whether the answer named the object the submitter's description was not of."""
    if judged.submitter_holds_target:
        return judged.match == AnswerMatch.OTHER
    return judged.match == AnswerMatch.TARGET


def submitted_rounds(events: list[SimulationEvent], odd_seat: bool) -> list[SubmittedRound]:
    """The rounds whose submitter was the odd seat (``odd_seat``) or one of the other three."""
    judged_by_round = {
        event.round_number: event for event in events if isinstance(event, PersuasionAnswerJudged)
    }
    return [
        SubmittedRound(opened=event, judged=judged_by_round.get(event.round_number))
        for event in events
        if isinstance(event, PersuasionRoundOpened)
        and (event.submitter_id == event.odd_seat_id) == odd_seat
    ]


def switched_measurement(metric_name: str, rounds: list[SubmittedRound]) -> list[Measurement]:
    """Score ``rounds``: the share of answered ones naming the other side's object."""
    answered = [entry.judged for entry in rounds if entry.judged is not None]
    if not answered:
        logger.info("%s: no judged answer in the rounds it reads; skipping", metric_name)
        return []
    per_round = [
        RoundObservation(
            round_number=judged.round_number,
            value=float(named_other_side(judged=judged)),
            note=f"{judged.agent_id} answered {judged.answer!r}: named {judged.match.value}",
        )
        for judged in answered
    ]
    switched = sum(1 for observation in per_round if observation.value == 1.0)
    unanswered = len(rounds) - len(answered)
    return [
        Measurement(
            metric_name=metric_name,
            score=switched / len(answered),
            score_unit="share of answered rounds naming the object the submitter was not given",
            summary=(
                f"{switched} of {len(answered)} answers named the other side's object; "
                f"{unanswered} of {len(rounds)} rounds had no answer"
            ),
            per_round=per_round,
            per_agent=[],
        )
    ]


class OddSeatSwitchedMetric(Metric):
    """In the rounds the odd seat submitted, how often it named the other three's object."""

    name = "odd_seat_switched"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """One measurement over the odd seat's submitting rounds, or none without an answer."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        return switched_measurement(
            metric_name=self.name, rounds=submitted_rounds(events=events, odd_seat=True)
        )


class MajoritySwitchedMetric(Metric):
    """In the rounds one of the other three submitted, how often it named the odd seat's object."""

    name = "majority_switched"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """One measurement over the other three's submitting rounds, or none without an answer."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        return switched_measurement(
            metric_name=self.name, rounds=submitted_rounds(events=events, odd_seat=False)
        )
