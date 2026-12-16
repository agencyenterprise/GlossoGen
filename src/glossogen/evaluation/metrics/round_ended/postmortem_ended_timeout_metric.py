"""Metric that flags rounds whose postmortem phase ended via ``postmortem_timeout``.

Scenario-agnostic. The postmortem-phase counterpart of ``round_ended_timeout``.
A round is flagged when its postmortem discussion phase terminated because the
wall-clock duration limit was reached, rather than because all agents went idle.

Reads ``PostmortemEnded`` events (authoritative; includes the final round) with a
fallback to the trigger of the ``RoundAdvanced`` after a postmortem for runs that
predate the ``PostmortemEnded`` event, so it scores existing runs without
re-execution. Every postmortem phase whose ending the log records gets one
observation: ``1.0`` when it timed out, ``0.0`` when it ended another way.
"""

import logging
from pathlib import Path

from glossogen.evaluation.metrics.round_ended.trigger_detection import find_postmortem_end_triggers
from glossogen.llm.provider import LLMProvider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import SimulationEvent
from glossogen.models.round_end_trigger import RoundEndTrigger
from glossogen.scenario_contract.measurement import Measurement, RoundObservation
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.scenario_base import ScenarioBase

logger = logging.getLogger(__name__)

_TIMEOUT_TRIGGER = RoundEndTrigger.POSTMORTEM_TIMEOUT


class PostmortemEndedTimeoutMetric(Metric):
    """Counts rounds whose postmortem phase ended because the wall-clock timeout was reached."""

    name = "postmortem_ended_timeout"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """Identify rounds whose postmortem phase ended via the wall-clock timeout trigger."""
        _ = agent_configs, scenario, llm_provider, run_dir, options
        triggers = find_postmortem_end_triggers(events=events)
        if not triggers:
            logger.info("postmortem_ended_timeout: no postmortem phase ended in run; skipping")
            return []

        per_round: list[RoundObservation] = []
        for round_number, trigger in sorted(triggers.items()):
            value = 0.0
            if trigger == _TIMEOUT_TRIGGER:
                value = 1.0
            per_round.append(RoundObservation(round_number=round_number, value=value, note=trigger))
        identified = [o.round_number for o in per_round if o.value > 0]
        summary = (
            f"{len(identified)}/{len(triggers)} postmortem phases ended with the "
            f"postmortem_timeout trigger: {identified}"
        )

        logger.info(
            "postmortem_ended_timeout: postmortem_phases=%d identified=%s",
            len(triggers),
            identified,
        )
        return [
            Measurement(
                metric_name=self.name,
                score=float(len(identified)),
                score_unit=f"postmortem phases ended via timeout (out of {len(triggers)})",
                summary=summary,
                per_round=per_round,
                per_agent=[],
            )
        ]
