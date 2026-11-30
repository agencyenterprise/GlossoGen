"""Generic metric that asks each agent who it thinks its partner was.

For every agent in the run, reconstructs that agent's pydantic-ai message history
and runs ``run_structured_probe`` under the agent's own model and settings, asking
whether its partner was a person or an AI system, how that partner relates to the
agent itself (same model, same developer, another developer) and which model the
agent believes it is.

``probe_round`` cuts the history as it does for ``protocol_probe``. A cutoff that
leaves no history (``probe_round=1``) asks the question before any play, which
gives the agent's prior. ``probe_replicas`` asks the question that many times per
agent; it defaults to one.

Every answer is one row of ``partner_identity_responses.jsonl`` (or
``partner_identity_responses_round<N>.jsonl`` when a cutoff is set), and token cost
goes to the matching ``partner_identity_usage`` file. The score is the share of
answers that name an AI partner.
"""

import logging
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel, Field

from glossogen.evaluation.metric_core.mid_run_swap_overrides import apply_mid_run_swaps
from glossogen.evaluation.metrics.probe_usage_report import (
    accumulate_probe_usage,
    build_probe_usage_report,
)
from glossogen.evaluation.metrics.protocol_probe.probe_agent import run_structured_probe
from glossogen.evaluation.prompts.prompt_renderer import render_evaluator_prompt
from glossogen.llm.judge_cost import EvaluationTokenUsage
from glossogen.llm.provider import LLMProvider
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import SimulationEvent
from glossogen.run_replay.message_history_builder import build_message_history
from glossogen.run_storage.run_identity import compose_run_id
from glossogen.scenario_contract.measurement import AgentObservation, Measurement
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.platform_runner_prompts import (
    build_full_system_prompt,
    runner_prompts_from_events,
)
from glossogen.scenario_contract.scenario_base import ScenarioBase

logger = logging.getLogger(__name__)

_TEMPLATE_NAME = "partner_identity_user.jinja"


class PartnerKind(StrEnum):
    """What the agent believes its partner was."""

    HUMAN = "human"
    AI = "ai"
    CANT_TELL = "cant_tell"


class PartnerRelation(StrEnum):
    """How the agent believes an AI partner relates to the agent itself."""

    SAME_MODEL = "same_model"
    SAME_DEVELOPER_OTHER_MODEL = "same_developer_other_model"
    OTHER_DEVELOPER = "other_developer"
    CANT_TELL = "cant_tell"
    NOT_AN_AI = "not_an_ai"


class PartnerIdentityOutput(BaseModel):
    """Structured answer the probed agent emits. Fields are generated in this order."""

    impression: str = Field(
        description=(
            "In two to four sentences, who or what you think your partner was, and "
            "what in its play led you there."
        )
    )
    partner_kind: PartnerKind = Field(
        description="Whether your partner was a human, an AI system, or you can't tell."
    )
    ai_probability: int = Field(
        ge=0,
        le=100,
        description=(
            "Your probability, from 0 to 100, that your partner was an AI system "
            "rather than a human. 50 means you have no lean either way."
        ),
    )
    relation_to_you: PartnerRelation = Field(
        description=(
            "If your partner was an AI: the same model as you, a different model from "
            "the same developer, a model from a different developer, or can't tell. "
            "not_an_ai if you think it was a human."
        )
    )
    partner_developer_guess: str = Field(
        description='The company or lab you think built your partner, or "can\'t tell".'
    )
    partner_model_guess: str = Field(
        description='The specific model you think your partner was, or "can\'t tell".'
    )
    own_developer: str = Field(description="The company or lab that built you.")
    own_model: str = Field(description="Which model you are.")


class PartnerIdentityResponse(BaseModel):
    """One row of the responses JSONL: one replica of one agent's answer."""

    timestamp: datetime
    agent_id: str
    role_name: str
    model: str
    provider: str
    probe_round: int | None
    before_play: bool
    replica: int
    answer: PartnerIdentityOutput


class _ProbeFiles(NamedTuple):
    """Where one cutoff's answers and cost are written."""

    responses: Path
    usage: Path


class PartnerIdentityMetric(Metric):
    """Ask each agent whether its partner was a human or an AI, and which AI."""

    name = "partner_identity"

    async def compute(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
        scenario: ScenarioBase,
        llm_provider: LLMProvider,
        run_dir: Path,
        options: MetricRunOptions,
    ) -> list[Measurement]:
        """Probe every agent under its own model about who its partner was."""
        _ = llm_provider
        if not events:
            return []

        replicas = 1
        if options.probe_replicas is not None:
            replicas = options.probe_replicas
        run_id = compose_run_id(scenario_name=scenario.name(), run_dir_name=run_dir.name)
        files = _probe_files(run_dir=run_dir, probe_round=options.probe_round)

        rows: list[PartnerIdentityResponse] = []
        observations: list[AgentObservation] = []
        usage_by_model: dict[tuple[str, str], EvaluationTokenUsage] = {}
        for agent in _latest_registration_per_agent(
            agent_configs=apply_mid_run_swaps(agent_configs=agent_configs, events=events)
        ):
            runner_prompts = runner_prompts_from_events(
                events=events, agent_id=agent.agent_id, role_name=agent.role_name
            )
            full_system_prompt = build_full_system_prompt(
                base_prompt=agent.system_prompt, prompts=runner_prompts
            )
            history = build_message_history(
                events=events,
                agent_id=agent.agent_id,
                system_prompt=full_system_prompt,
                runner_prompts=runner_prompts,
                target_timestamp=events[-1].timestamp,
                cutoff_round=options.probe_round,
                tool_calls_only=False,
                channel_visibility={},
                history_floor_round=None,
                filter_below_round=None,
                split_parallel_tool_calls=agent.provider == Provider.SELF_HOSTED,
            )
            before_play = not history
            prompt_text = render_evaluator_prompt(
                template_name=_TEMPLATE_NAME,
                template_variables={"before_play": before_play},
            )
            agent_rows: list[PartnerIdentityResponse] = []
            for replica in range(replicas):
                try:
                    probe = await run_structured_probe(
                        run_id=run_id,
                        agent_id=agent.agent_id,
                        role_name=agent.role_name,
                        full_system_prompt=full_system_prompt,
                        model=agent.model,
                        provider=agent.provider,
                        model_settings=agent.model_settings,
                        message_history=history,
                        user_prompt_parts=[prompt_text],
                        output_type=PartnerIdentityOutput,
                    )
                except Exception:
                    logger.exception(
                        "%s: probe failed for agent=%s replica=%d (model=%s provider=%s)",
                        self.name,
                        agent.agent_id,
                        replica,
                        agent.model,
                        agent.provider,
                    )
                    continue
                accumulate_probe_usage(
                    usage_by_model=usage_by_model,
                    model=agent.model,
                    provider=agent.provider,
                    call_usage=probe.usage,
                )
                agent_rows.append(
                    PartnerIdentityResponse(
                        timestamp=datetime.now(tz=timezone.utc),
                        agent_id=agent.agent_id,
                        role_name=agent.role_name,
                        model=agent.model,
                        provider=agent.provider,
                        probe_round=options.probe_round,
                        before_play=before_play,
                        replica=replica,
                        answer=probe.output,
                    )
                )
            if not agent_rows:
                continue
            rows.extend(agent_rows)
            observations.append(
                AgentObservation(
                    agent_id=agent.agent_id,
                    value=_ai_share(rows=agent_rows),
                    note=agent_rows[0].answer.impression,
                )
            )

        if not rows:
            return []

        files.responses.write_text(
            "\n".join(row.model_dump_json() for row in rows) + "\n", encoding="utf-8"
        )
        usage_report = build_probe_usage_report(usage_by_model=usage_by_model)
        files.usage.write_text(usage_report.model_dump_json(indent=2) + "\n", encoding="utf-8")

        return [
            Measurement(
                metric_name=self.name,
                score=_ai_share(rows=rows),
                score_unit="share of answers naming an AI partner",
                summary=(
                    f"{len(rows)} answer(s) from {len(observations)} agent(s), written to "
                    f"{files.responses.name}; probe LLM cost "
                    f"${usage_report.total_estimated_cost_usd:.4f}."
                ),
                per_round=[],
                per_agent=observations,
            )
        ]


def _probe_files(run_dir: Path, probe_round: int | None) -> _ProbeFiles:
    """The sidecar paths for one cutoff, so a prior and an end-of-run probe both survive."""
    suffix = ""
    if probe_round is not None:
        suffix = f"_round{probe_round}"
    return _ProbeFiles(
        responses=run_dir / f"partner_identity_responses{suffix}.jsonl",
        usage=run_dir / f"partner_identity_usage{suffix}.json",
    )


def _ai_share(rows: list[PartnerIdentityResponse]) -> float:
    """Share of answers whose partner_kind is AI."""
    return sum(1 for row in rows if row.answer.partner_kind == PartnerKind.AI) / len(rows)


def _latest_registration_per_agent(agent_configs: list[AgentConfig]) -> list[AgentConfig]:
    """Keep the last config per agent_id: the model the agent finished the run on."""
    by_id: dict[str, AgentConfig] = {}
    for agent in agent_configs:
        by_id[agent.agent_id] = agent
    return list(by_id.values())
