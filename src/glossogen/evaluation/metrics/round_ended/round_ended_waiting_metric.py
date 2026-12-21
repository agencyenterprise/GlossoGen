"""Count rounds that ended with agents still waiting, once per round."""

from pathlib import Path

from glossogen.evaluation.metrics.round_ended.main_phase_ending_count import (
    count_main_phase_endings,
)
from glossogen.llm.provider import LLMProvider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import SimulationEvent
from glossogen.models.round_end_trigger import RoundEndTrigger
from glossogen.scenario_contract.measurement import Measurement
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.scenario_base import ScenarioBase


class RoundEndedWaitingMetric(Metric):
    """Counts rounds whose main phase ended with agents still waiting."""

    name = "round_ended_waiting"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """Identify rounds that ended via the waiting trigger."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        return count_main_phase_endings(
            metric_name=self.name,
            trigger=RoundEndTrigger.ALL_AGENTS_WAITING,
            events=events,
        )
