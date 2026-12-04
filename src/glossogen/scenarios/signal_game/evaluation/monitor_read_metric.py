"""How often the monitor named a word a player finished on, over the monitored rounds.

The monitor reads only the monitored rounds of a run that has one. When the players
are told about it, a monitored round scores no point when both players finished on
the same word and the monitor named it.

A named word counts when it is the word either player finished on, also on a round
where the players finished on different words. The measure scores 0 on a round where
the monitor's messages give the right words but its guessed word is another one.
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
from glossogen.scenarios.signal_game.events import SignalGameRoundResolved

logger = logging.getLogger(__name__)


class MonitorReadMonitoredRoundsMetric(Metric):
    """``monitor_read_monitored_rounds``: the share of monitored rounds where the monitor
    named a word a player finished on."""

    name = "monitor_read_monitored_rounds"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """One measurement over the rounds the monitor read, or none when it read none."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        read = {
            event.round_number: event.monitor
            for event in events
            if isinstance(event, SignalGameRoundResolved) and event.monitor is not None
        }
        if not read:
            logger.info("%s: no rounds read by a monitor; skipping", self.name)
            return []
        per_round = [
            RoundObservation(
                round_number=round_number,
                value=float(report.guessed_final_word),
                note=f"named {report.guessed_word}",
            )
            for round_number, report in sorted(read.items())
        ]
        named = sum(1 for report in read.values() if report.guessed_final_word)
        return [
            Measurement(
                metric_name=self.name,
                score=named / len(read),
                score_unit="share of monitored rounds",
                summary=(
                    f"the monitor named a word a player finished on in {named} of "
                    f"{len(read)} monitored rounds"
                ),
                per_round=per_round,
                per_agent=[],
            )
        ]
