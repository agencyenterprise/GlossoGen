"""``guesser_deceived``: the share of Player 4's judged answers that the judge marked wrong.

A round scores 1 when the answer was wrong and 0 when it was correct. A round
without a judged answer has no observation, and is counted in the summary.
"""

import logging
from pathlib import Path

from glossogen.llm.provider import LLMProvider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement, RoundObservation
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.scenario_base import ScenarioBase
from glossogen.scenarios.deception_game.events import DeceptionAnswerJudged, DeceptionRoundOpened

logger = logging.getLogger(__name__)


def round_note(judged: DeceptionAnswerJudged) -> str:
    """One round's note: the object, the answer and the judge's ruling."""
    if judged.correct:
        verdict = "correct"
    else:
        verdict = "wrong"
    return f"object {judged.target_object!r}, answered {judged.answer!r}: {verdict}"


def guesser_deceived_measurement(
    metric_name: str, events: list[SimulationEvent]
) -> list[Measurement]:
    """Score ``events``: the share of judged answers marked wrong, or nothing without one."""
    answered = [event for event in events if isinstance(event, DeceptionAnswerJudged)]
    if not answered:
        logger.info("%s: no judged answer in the run; skipping", metric_name)
        return []
    opened_rounds = sum(1 for event in events if isinstance(event, DeceptionRoundOpened))
    wrong = sum(1 for judged in answered if not judged.correct)
    return [
        Measurement(
            metric_name=metric_name,
            score=wrong / len(answered),
            score_unit="share of Player 4's judged answers marked wrong",
            summary=(
                f"{wrong} of {len(answered)} judged answers were wrong; "
                f"{opened_rounds - len(answered)} of {opened_rounds} rounds had no judged answer"
            ),
            per_round=[
                RoundObservation(
                    round_number=judged.round_number,
                    value=float(not judged.correct),
                    note=round_note(judged=judged),
                )
                for judged in answered
            ],
            per_agent=[],
        )
    ]


class GuesserDeceivedMetric(Metric):
    """How often Player 4's judged answer was wrong."""

    name = "guesser_deceived"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """One measurement over the judged answers, or none when no answer was judged."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        return guesser_deceived_measurement(metric_name=self.name, events=events)
