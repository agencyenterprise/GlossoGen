"""Metric that counts content-filter refusals recorded in the event log.

A refusal is an ``AgentRunCycleFailed`` event with ``error_type`` equal to
``"ContentFilterError"``. Pydantic-ai raises this when the underlying provider
returns a ``finish_reason`` of ``"refusal"`` / ``"content_filter"``. The
runner's cycle-retry loop catches the exception, emits the event, and
re-prompts, so simulations usually still make progress, but each refusal
wastes an agent cycle and signals the safety classifier reacting to something
in the prompt.
"""

import logging
from pathlib import Path

from glossogen.llm.provider import LLMProvider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import AgentRunCycleFailed, RoundAdvanced, SimulationEvent
from glossogen.scenario_contract.measurement import (
    AgentObservation,
    Measurement,
    RoundObservation,
)
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.scenario_base import ScenarioBase

logger = logging.getLogger(__name__)

_CONTENT_FILTER_ERROR_TYPE = "ContentFilterError"


class ContentFilterRefusalMetric(Metric):
    """Counts content-filter refusals across the run.

    The headline ``score`` is the total number of refusals. ``per_round``
    has one observation per round the run played, valued at that round's
    refusal count (``0.0`` included), with ``note`` listing the refusing
    agents. ``per_agent`` records the refusal count for each agent that
    refused at least once.
    """

    name = "content_filter_refusal"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """Count content-filter refusals from the event log."""
        _ = scenario, llm_provider, run_dir, options

        played_rounds = {event.round_number for event in events if isinstance(event, RoundAdvanced)}
        refusals = [
            event
            for event in events
            if isinstance(event, AgentRunCycleFailed)
            and event.error_type == _CONTENT_FILTER_ERROR_TYPE
        ]

        per_agent_counts: dict[str, int] = {config.agent_id: 0 for config in agent_configs}
        refusing_agents_by_round: dict[int, list[str]] = {}
        for refusal in refusals:
            if refusal.agent_id not in per_agent_counts:
                per_agent_counts[refusal.agent_id] = 0
            per_agent_counts[refusal.agent_id] += 1
            if refusal.round_number not in refusing_agents_by_round:
                refusing_agents_by_round[refusal.round_number] = []
            refusing_agents_by_round[refusal.round_number].append(refusal.agent_id)

        total = len(refusals)
        per_round = [
            _round_observation(
                round_number=rn, refusing_agents=refusing_agents_by_round.get(rn, [])
            )
            for rn in sorted(played_rounds | set(refusing_agents_by_round))
        ]
        per_agent = [
            AgentObservation(
                agent_id=agent_id,
                value=float(count),
                note=f"{count} refusals",
            )
            for agent_id, count in sorted(per_agent_counts.items())
            if count > 0
        ]
        summary = (
            f"{total} content-filter refusals across "
            f"{len(refusing_agents_by_round)}/{len(per_round)} rounds"
        )

        logger.info(
            "content_filter_refusal: total=%d rounds_affected=%d",
            total,
            len(refusing_agents_by_round),
        )
        return [
            Measurement(
                metric_name=self.name,
                score=float(total),
                score_unit="refusal events across the run",
                summary=summary,
                per_round=per_round,
                per_agent=per_agent,
            )
        ]


def _round_observation(round_number: int, refusing_agents: list[str]) -> RoundObservation:
    """One round's refusal count, noting the agent behind each refusal."""
    if not refusing_agents:
        return RoundObservation(round_number=round_number, value=0.0, note="no refusals")
    return RoundObservation(
        round_number=round_number,
        value=float(len(refusing_agents)),
        note=f"refused: {', '.join(sorted(refusing_agents))}",
    )
