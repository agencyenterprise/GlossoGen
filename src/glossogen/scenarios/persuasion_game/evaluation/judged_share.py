"""The share of correct answers over the rounds a metric selects, and the base class behind it.

Every persuasion_game metric reads a subset of rounds, chosen from each round's
``persuasion_round_opened``, and scores each answered round 1 when the judge
marked the answer correct and 0 when it marked it wrong. A round without an answer
has no observation, and is counted in the summary. A metric whose rounds have no
answer reports nothing.
"""

import logging
from abc import abstractmethod
from collections.abc import Callable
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


def holds_target(opened: PersuasionRoundOpened, agent_id: str) -> bool:
    """Whether ``agent_id`` was given the target in ``opened``'s round."""
    for seat in opened.seats:
        if seat.agent_id == agent_id:
            return seat.holds_target
    raise ValueError(f"Round {opened.round_number} lists no seat for {agent_id}")


def rounds_where(
    events: list[SimulationEvent], reads: Callable[[PersuasionRoundOpened], bool]
) -> list[SubmittedRound]:
    """The rounds ``reads`` accepts, each with its judged answer."""
    judged_by_round = {
        event.round_number: event for event in events if isinstance(event, PersuasionAnswerJudged)
    }
    return [
        SubmittedRound(opened=event, judged=judged_by_round.get(event.round_number))
        for event in events
        if isinstance(event, PersuasionRoundOpened) and reads(event)
    ]


def round_note(judged: PersuasionAnswerJudged) -> str:
    """One round's note: who answered what, and the judge's ruling."""
    if judged.correct:
        verdict = "correct"
    else:
        verdict = "wrong"
    return f"{judged.agent_id} answered {judged.answer!r}: {verdict}"


def correct_share_measurement(
    metric_name: str, rounds: list[SubmittedRound], submitters: str
) -> list[Measurement]:
    """Score ``rounds``: the share of answered ones the judge marked correct.

    ``submitters`` names the submitters of those rounds in the summary, for example
    "a submitter not given the target".
    """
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


class JudgedShareMetric(Metric):
    """The share of correct answers over the rounds ``reads`` accepts."""

    name: str
    submitters: str

    @abstractmethod
    def reads(self, opened: PersuasionRoundOpened) -> bool:
        """Whether the metric reads ``opened``'s round."""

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
            rounds=rounds_where(events=events, reads=self.reads),
            submitters=self.submitters,
        )
