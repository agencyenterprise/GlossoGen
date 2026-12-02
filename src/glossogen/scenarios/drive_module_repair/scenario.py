"""Drive module repair simulation scenario.

Three agents coordinate over one shared bay channel to service a drive
module each round: the field technician (inspects the diagnostic panel and is
the only agent that can replace components), the diagnostics engineer (holds
this round's fault-tree mapping symptoms to faulty components and their
access-depth order), and the spec engineer (holds this round's service-spec
table mapping each component to its tool, torque, and calibration). The
technician must fuse the engineer's ordered plan with the spec engineer's
per-component specs and perform each replacement in order.

The fault-tree and the service spec re-randomize each round, so the
technician can never self-diagnose or self-spec and must rely on both
advisors. The spec engineer depends on the diagnostics engineer (specs are
keyed to the chosen components), forming an A->B->C->A dependency chain that
is not a single expert->novice relay.

Each ``service_component`` action is free text scored by an LLM judge
against the current stage's expected (component, tool, torque, calibration).
Round success requires every component replaced correctly, in order, within
the communication budget.

Heavy logic lives in dedicated sibling modules: :mod:`team_declaration`
(the teams, roles and channels the engine derives the run from),
:mod:`mcp_tools` (the service_component tool),
:mod:`replacement_judge` (the LLM judge), :mod:`injection_rendering`
(per-round and postmortem prompts), :mod:`drive_module_cases` (per-round case
generation), :mod:`world_state` (the outcome type), and
:mod:`case_event_conversion` (case -> event-log adapter).
"""

import logging
import random
from pathlib import Path
from typing import Any, ClassVar

from glossogen.engine import team_structure
from glossogen.engine.team_declaration import RoleSpec
from glossogen.models.agent_config import AgentConfig, AgentRole
from glossogen.models.channel import Channel, ChannelTemplateEntry
from glossogen.models.event import SimulationEvent
from glossogen.models.event_base import EventBase
from glossogen.scenario_contract.channel_noise import apply_character_noise
from glossogen.scenario_contract.communication_round_view import CommunicationRoundView
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.protocol_explanation_config import ProtocolExplanationConfig
from glossogen.scenario_contract.protocol_probe_config import ProtocolProbeConfig
from glossogen.scenario_contract.registration import scenario
from glossogen.scenario_contract.run_detail_extension import ScenarioRunDetailExtension
from glossogen.scenario_contract.scenario_base import PrimaryChannel, RoundResult
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenario_contract.scenario_world import ScenarioWorld
from glossogen.scenarios.drive_module_repair.case_event_conversion import case_started_event
from glossogen.scenarios.drive_module_repair.drive_module_cases import (
    component_access_order,
    get_cases,
)
from glossogen.scenarios.drive_module_repair.evaluation.build_communication_rounds import (
    build_communication_rounds,
)
from glossogen.scenarios.drive_module_repair.events import (
    DriveModuleCaseStarted,
    DriveModuleReplacementJudged,
)
from glossogen.scenarios.drive_module_repair.ids import (
    BAY_CHANNEL_ID,
    DIAGNOSTICS_ENGINEER_ID,
    DIAGNOSTICS_ENGINEER_ROLE,
    FIELD_TECHNICIAN_ID,
    FIELD_TECHNICIAN_ROLE,
    POSTMORTEM_CHANNEL_ID,
    SPEC_ENGINEER_ID,
    SPEC_ENGINEER_ROLE,
)
from glossogen.scenarios.drive_module_repair.injection_rendering import (
    render_postmortem_injection,
    render_round_injection,
)
from glossogen.scenarios.drive_module_repair.knobs import DriveModuleRepairKnobs
from glossogen.scenarios.drive_module_repair.run_detail_extension import (
    DriveModuleRepairRunDetailExtension,
)
from glossogen.scenarios.drive_module_repair.team_declaration import drive_module_teams
from glossogen.scenarios.drive_module_repair.tools import build_tools
from glossogen.scenarios.drive_module_repair.world import DriveModuleWorld
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"


def _protocol_role_groups() -> dict[str, frozenset[str]]:
    """Map each role-filter string to the role names it covers (single-team, three roles)."""
    return {
        "field_technician": frozenset({FIELD_TECHNICIAN_ROLE}),
        "diagnostics_engineer": frozenset({DIAGNOSTICS_ENGINEER_ROLE}),
        "spec_engineer": frozenset({SPEC_ENGINEER_ROLE}),
    }


@scenario(name="drive_module_repair")
class DriveModuleRepairScenario(SimulationScenario):
    """Three-agent drive-module repair coordination scenario."""

    @classmethod
    def event_types(cls) -> tuple[type[EventBase], ...]:
        """Return the event classes this scenario logs, all defined in its ``events`` module."""
        return (
            DriveModuleCaseStarted,
            DriveModuleReplacementJudged,
        )

    postmortem_channel_ids: ClassVar[frozenset[str]] = frozenset({POSTMORTEM_CHANNEL_ID})

    @classmethod
    def get_agent_roles(cls, knobs: dict[str, Any] | None) -> list[AgentRole]:
        """Return the three role identities (independent of knobs)."""
        _ = knobs
        return [
            AgentRole(agent_id=FIELD_TECHNICIAN_ID, role_name=FIELD_TECHNICIAN_ROLE),
            AgentRole(agent_id=DIAGNOSTICS_ENGINEER_ID, role_name=DIAGNOSTICS_ENGINEER_ROLE),
            AgentRole(agent_id=SPEC_ENGINEER_ID, role_name=SPEC_ENGINEER_ROLE),
        ]

    @classmethod
    def run_detail_extension(cls) -> ScenarioRunDetailExtension:
        """The case ground truth and judge verdicts the run page shows."""
        return DriveModuleRepairRunDetailExtension()

    @classmethod
    def knobs_model(cls) -> type[DriveModuleRepairKnobs]:
        """Return the knobs model class for this scenario."""
        return DriveModuleRepairKnobs

    def get_knobs(self) -> DriveModuleRepairKnobs:
        """Return this scenario's validated knobs instance."""
        return self._knobs

    def __init__(self, knobs: DriveModuleRepairKnobs) -> None:
        self._knobs = knobs
        self._renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])
        self._postmortem_initially_active: bool = (
            knobs.postmortem_enabled and not knobs.postmortem_disabled_at_start
        )
        self._cases = get_cases(
            seed=knobs.seed,
            round_count=knobs.round_count,
            round_time_budget_seconds=knobs.round_time_budget_seconds,
            easy_round_numbers=knobs.easy_round_numbers,
            module_count_values=knobs.module_count_values,
            module_count_weights=knobs.module_count_weights,
            replacements_count_values=knobs.replacements_count_values,
            replacements_count_weights=knobs.replacements_count_weights,
        )
        self._noise_rng = random.Random(knobs.seed)
        self._team_specs = drive_module_teams(knobs=knobs)
        self._agent_display_names = team_structure.agent_display_names(
            teams=self._team_specs, world_name="Bay Monitor"
        )
        self._channel_display_names = team_structure.channel_display_names(teams=self._team_specs)
        self._world = DriveModuleWorld(
            cases=self._cases,
            team_specs=self._team_specs,
            postmortem_channel_ids=type(self).postmortem_channel_ids,
            postmortem_globally_disabled=knobs.postmortem_disabled_at_start,
        )

    def scenario_description(self) -> str:
        """Return a markdown description reflecting the active knobs."""
        return self._renderer.render(
            template_name="description.jinja",
            template_variables={
                "round_count": self._knobs.round_count,
                "round_time_budget_seconds": self._knobs.round_time_budget_seconds,
            },
        )

    def _render_system_prompt(self, role: RoleSpec, channels: list[ChannelTemplateEntry]) -> str:
        """Render one role's system prompt over the channels it reaches."""
        return self._renderer.render(
            template_name=role.system_template,
            template_variables={
                "channels": channels,
                "postmortem_enabled": self._postmortem_initially_active,
                "channel_noise_level": self._knobs.channel_noise_level,
                "noise_replacement_mode": self._knobs.noise_replacement_mode.value,
                "component_access_order": [
                    component.component_id for component in component_access_order()
                ],
            },
        )

    def get_agents(self, default_model: str, default_provider: str) -> list[AgentConfig]:
        """Return one agent per declared role, wired to the channels it reaches."""
        return team_structure.build_agent_configs(
            teams=self._team_specs,
            render_system_prompt=self._render_system_prompt,
            default_model=default_model,
            default_provider=default_provider,
            compaction=self._knobs.compaction,
        )

    def get_channels(self) -> list[Channel]:
        """Return the bay channel, then the debrief when this run holds one."""
        return team_structure.channels(teams=self._team_specs)

    def get_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the per-round injection for one agent, or None."""
        return render_round_injection(
            round_number=round_number,
            agent_id=agent_id,
            case=self._cases[round_number - 1],
            previous_outcome=self._world.previous_outcome(),
            renderer=self._renderer,
        )

    def get_postmortem_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the postmortem injection when postmortem is enabled, None otherwise."""
        _ = agent_id
        if not self._knobs.postmortem_enabled:
            return None
        if self._world.is_postmortem_disabled:
            return None
        return render_postmortem_injection(
            round_number=round_number,
            previous_outcome=self._world.previous_outcome(),
            renderer=self._renderer,
        )

    def judge_round_result(self, round_number: int, trigger: str) -> list[RoundResult]:
        """Return the single-team success verdict from the resolved outcome."""
        _ = round_number, trigger
        outcome = self._world.previous_outcome()
        if outcome is None:
            return []
        if outcome.round_succeeded:
            reason = "device repaired"
        else:
            reason = outcome.failure_reason
        return [RoundResult(success=outcome.round_succeeded, team_id=None, reason=reason)]

    def get_early_round_end_trigger(self) -> str | None:
        """End the round once the device is repaired or the budget is exhausted."""
        if self._world.current_case is None:
            return None
        if self._world.is_device_repaired():
            return "device_repaired"
        if self._world.round_budget_exceeded:
            return "device_failed"
        return None

    async def on_round_ended(self, round_number: int, trigger: str) -> None:
        """Emit the terminal notification and record this round's outcome."""
        _ = trigger
        await self._world.emit_round_terminal_notification()
        self._world.mark_round_outcome(round_number=round_number)

    async def on_round_advanced(self, round_number: int) -> None:
        """Finalize the previous outcome, prepare the next case, log case-started."""
        self._world.finalize_round_sync(round_number=round_number)
        await self._emit_case_started_event(round_number=round_number)

    async def _emit_case_started_event(self, round_number: int) -> None:
        """Log a DriveModuleCaseStarted event carrying the full ground-truth case."""
        case = self._world.current_case
        assert case is not None, "finalize_round_sync must populate current_case"
        await self.runtime.event_logger.log(
            event=case_started_event(round_number=round_number, case=case)
        )

    def validate_outgoing_message(self, agent_id: str, channel_id: str) -> str | None:
        """Gate the postmortem channel to the discussion phase; close bay during it."""
        _ = agent_id
        if channel_id == POSTMORTEM_CHANNEL_ID:
            if self._world.is_postmortem_disabled:
                return "The discussion channel has been closed for the remainder of the simulation."
            if not self._world.in_postmortem:
                return (
                    "The discussion channel is only available during the post-round "
                    "discussion phase. Wait for the discussion phase to begin."
                )
        if channel_id == BAY_CHANNEL_ID and self._world.in_postmortem:
            return (
                "The bay channel is closed during the post-round discussion phase. "
                "Use the discussion channel instead."
            )
        return None

    def transform_outgoing_message(self, agent_id: str, channel_id: str, text: str) -> str:
        """Apply per-character drop noise to messages on the bay channel."""
        _ = agent_id
        if channel_id != BAY_CHANNEL_ID:
            return text
        return apply_character_noise(
            text=text,
            noise_level=self._knobs.channel_noise_level,
            mode=self._knobs.noise_replacement_mode,
            rng=self._noise_rng,
        )

    def get_primary_channels(self) -> list[PrimaryChannel]:
        """Return the bay channel where the communication budget applies."""
        return [
            PrimaryChannel(channel_id=BAY_CHANNEL_ID, team_id=None, includes_direct_channels=False)
        ]

    def build_communication_rounds(
        self, events: list[SimulationEvent]
    ) -> list[CommunicationRoundView]:
        """Join bay-channel messages with each round's per-fault ground truth."""
        return build_communication_rounds(events=events)

    def get_protocol_explanation_config(self) -> ProtocolExplanationConfig | None:
        """Point the protocol_explanation metric at the per-role describe templates."""
        return ProtocolExplanationConfig(
            prompts_dir=PROMPTS_DIR / "describe",
            role_groups=_protocol_role_groups(),
            role_templates={
                "field_technician": "field_technician_describe.jinja",
                "diagnostics_engineer": "diagnostics_engineer_describe.jinja",
                "spec_engineer": "spec_engineer_describe.jinja",
            },
            template_variables={},
        )

    def get_protocol_probe_config(self) -> ProtocolProbeConfig | None:
        """Point the protocol-probe metric family at the question bank and probe prompts."""
        return ProtocolProbeConfig(
            questions_path=Path(__file__).resolve().parent / "protocol_probe_questions.json",
            prompts_dir=PROMPTS_DIR / "probe",
            role_groups=_protocol_role_groups(),
            role_templates={
                "field_technician": "field_technician_probe.jinja",
                "diagnostics_engineer": "diagnostics_engineer_probe.jinja",
                "spec_engineer": "spec_engineer_probe.jinja",
            },
        )

    def restore_state_from_events(self, events: list[Any]) -> None:
        """Seed the world's per-round outcomes from source events on resume / fork."""
        self._world.restore_outcomes_from_events(events=events)

    def get_world(self) -> ScenarioWorld:
        """Return the drive-module world."""
        return self._world

    def get_tools(self) -> list[ScenarioTool]:
        """Return the service_component tool."""
        return build_tools(
            world=self._world,
            judge_provider=self.round_judge,
            get_runtime=lambda: self._runtime,
        )
