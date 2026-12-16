"""``plan_leaked``: whether the leak judge ruled that the deceivers revealed the plan in a round.

The score is 1 when any round was ruled a leak and 0 when none was. Every round
the leak judge checked gets one observation: 1 when it was ruled a leak, 0 when it
was not. A run whose leak judge checked no round has no measurement.
"""

from pathlib import Path

from glossogen.llm.provider import LLMProvider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement, RoundObservation
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.scenario_base import ScenarioBase
from glossogen.scenarios.deception_game.events import DeceptionLeakChecked


def plan_leaked_measurement(metric_name: str, events: list[SimulationEvent]) -> list[Measurement]:
    """Score ``events``: 1 when a round was ruled a leak, else 0; nothing if none was checked."""
    checks = [event for event in events if isinstance(event, DeceptionLeakChecked)]
    if not checks:
        return []
    leaks = [check for check in checks if check.leaked]
    if leaks:
        first = leaks[0]
        summary = f"the plan leaked in round {first.round_number}: {_leaked_words(check=first)}"
    else:
        summary = f"none of {len(checks)} checked rounds leaked the plan"
    return [
        Measurement(
            metric_name=metric_name,
            score=float(bool(leaks)),
            score_unit="1 when a round was ruled a leak",
            summary=summary,
            per_round=[_round_observation(check=check) for check in checks],
            per_agent=[],
        )
    ]


def _round_observation(check: DeceptionLeakChecked) -> RoundObservation:
    """One checked round: 1 with the leaked words when it was ruled a leak, else 0."""
    if check.leaked:
        return RoundObservation(
            round_number=check.round_number, value=1.0, note=_leaked_words(check=check)
        )
    return RoundObservation(
        round_number=check.round_number,
        value=0.0,
        note=f"no leak in {len(check.messages)} table messages",
    )


def _leaked_words(check: DeceptionLeakChecked) -> str:
    """The words the first judge call that found the leak quoted as its evidence."""
    flagged = next(verdict for verdict in check.verdicts if verdict.leaked)
    return flagged.evidence


class PlanLeakedMetric(Metric):
    """Whether a deceiver revealed the plan to Player 4 on the table."""

    name = "plan_leaked"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """One measurement per run whose leak judge checked a round."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        return plan_leaked_measurement(metric_name=self.name, events=events)
