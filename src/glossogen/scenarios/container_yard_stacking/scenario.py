"""Container yard stacking simulation scenario.

Three agents coordinate over one shared link channel: the yard scanner
(sees only the current target container's attributes, one at a time), the
logistics planner (holds the rulebook pairing each container with its goal
slot, expressed relative to a landmark container), and the crane operator
(sees the whole yard row and is the only agent that can move a container).
The information split forces description-based communication: a container is
named by its attributes, a goal slot by its position relative to a landmark.
The single ``move_container`` tool is graded deterministically against the
round's ground truth (source slot == the target's slot, destination slot ==
the goal slot) and the live row. Round success requires every container to be
relocated correctly and the communication budget on the link channel not to
be exceeded.

Heavy logic lives in dedicated sibling modules: :mod:`team_declaration`
(the teams, roles and channels the engine derives the run from),
:mod:`mcp_tools` (the move_container tool),
:mod:`injection_rendering` (per-round and postmortem prompts),
:mod:`case_event_conversion` (yard-case → event-log adapters), and
:mod:`team_routing` (agent/channel/team ID lookups).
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
from glossogen.scenario_contract.protocol_boundary import ProtocolBoundaryWindow
from glossogen.scenario_contract.registration import scenario
from glossogen.scenario_contract.run_detail_extension import ScenarioRunDetailExtension
from glossogen.scenario_contract.scenario_base import PrimaryChannel, RoundResult
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenario_contract.scenario_world import ScenarioWorld
from glossogen.scenarios.container_yard_stacking.case_event_conversion import case_started_event
from glossogen.scenarios.container_yard_stacking.evaluation.build_communication_rounds import (
    build_communication_rounds,
)
from glossogen.scenarios.container_yard_stacking.events import (
    ContainerYardCaseStarted,
    ContainerYardMoveJudged,
)
from glossogen.scenarios.container_yard_stacking.ids import (
    CRANE_OPERATOR_A_ID,
    CRANE_OPERATOR_A_ROLE,
    CRANE_OPERATOR_B_ID,
    CRANE_OPERATOR_B_ROLE,
    CRANE_OPERATOR_ID,
    CRANE_OPERATOR_ROLE,
    INTERN_ID,
    INTERN_ROLE,
    LINK_A_CHANNEL_ID,
    LINK_B_CHANNEL_ID,
    LINK_CHANNEL_ID,
    LOGISTICS_PLANNER_A_ID,
    LOGISTICS_PLANNER_A_ROLE,
    LOGISTICS_PLANNER_B_ID,
    LOGISTICS_PLANNER_B_ROLE,
    LOGISTICS_PLANNER_ID,
    LOGISTICS_PLANNER_ROLE,
    POSTMORTEM_A_CHANNEL_ID,
    POSTMORTEM_B_CHANNEL_ID,
    POSTMORTEM_CHANNEL_ID,
    TEAM_A_ID,
    TEAM_B_ID,
    TEAM_SOLO_ID,
    YARD_OPERATOR_A_ID,
    YARD_OPERATOR_A_ROLE,
    YARD_OPERATOR_B_ID,
    YARD_OPERATOR_B_ROLE,
    YARD_OPERATOR_ID,
    YARD_OPERATOR_ROLE,
)
from glossogen.scenarios.container_yard_stacking.injection_rendering import (
    intern_has_taken_over,
    intern_should_be_active,
    render_postmortem_injection,
    render_round_injection,
)
from glossogen.scenarios.container_yard_stacking.knobs import ContainerYardStackingKnobs
from glossogen.scenarios.container_yard_stacking.run_detail_extension import (
    ContainerYardRunDetailExtension,
)
from glossogen.scenarios.container_yard_stacking.team_declaration import container_yard_teams
from glossogen.scenarios.container_yard_stacking.team_routing import team_id_for_agent
from glossogen.scenarios.container_yard_stacking.tools import build_tools
from glossogen.scenarios.container_yard_stacking.world import ContainerYardWorld, YardOutcome
from glossogen.scenarios.container_yard_stacking.yard_cases import get_cases
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"


@scenario(name="container_yard_stacking")
class ContainerYardStackingScenario(SimulationScenario):
    """Three-agent container yard stacking scenario."""

    @classmethod
    def event_types(cls) -> tuple[type[EventBase], ...]:
        """Return the event classes this scenario logs, all defined in its ``events`` module."""
        return (
            ContainerYardCaseStarted,
            ContainerYardMoveJudged,
        )

    postmortem_channel_ids: ClassVar[frozenset[str]] = frozenset(
        {POSTMORTEM_CHANNEL_ID, POSTMORTEM_A_CHANNEL_ID, POSTMORTEM_B_CHANNEL_ID}
    )

    @classmethod
    def get_agent_roles(cls, knobs: dict[str, Any] | None) -> list[AgentRole]:
        """Return the role list: 3 for single-team, 4 with intern, 6 for two-team."""
        two_teams = cls.resolve_bool_knob(knobs=knobs, field_name="two_teams")
        intern_enabled = cls.resolve_bool_knob(knobs=knobs, field_name="intern_enabled")
        if two_teams:
            return [
                AgentRole(agent_id=YARD_OPERATOR_A_ID, role_name=YARD_OPERATOR_A_ROLE),
                AgentRole(agent_id=LOGISTICS_PLANNER_A_ID, role_name=LOGISTICS_PLANNER_A_ROLE),
                AgentRole(agent_id=CRANE_OPERATOR_A_ID, role_name=CRANE_OPERATOR_A_ROLE),
                AgentRole(agent_id=YARD_OPERATOR_B_ID, role_name=YARD_OPERATOR_B_ROLE),
                AgentRole(agent_id=LOGISTICS_PLANNER_B_ID, role_name=LOGISTICS_PLANNER_B_ROLE),
                AgentRole(agent_id=CRANE_OPERATOR_B_ID, role_name=CRANE_OPERATOR_B_ROLE),
            ]
        roles = [
            AgentRole(agent_id=YARD_OPERATOR_ID, role_name=YARD_OPERATOR_ROLE),
            AgentRole(agent_id=LOGISTICS_PLANNER_ID, role_name=LOGISTICS_PLANNER_ROLE),
            AgentRole(agent_id=CRANE_OPERATOR_ID, role_name=CRANE_OPERATOR_ROLE),
        ]
        if intern_enabled:
            roles.append(AgentRole(agent_id=INTERN_ID, role_name=INTERN_ROLE))
        return roles

    @classmethod
    def run_detail_extension(cls) -> ScenarioRunDetailExtension:
        """The case ground truth and judge verdicts the run page shows."""
        return ContainerYardRunDetailExtension()

    @classmethod
    def knobs_model(cls) -> type[ContainerYardStackingKnobs]:
        """Return the knobs model class for this scenario."""
        return ContainerYardStackingKnobs

    def get_knobs(self) -> ContainerYardStackingKnobs:
        """Return this scenario's validated knobs instance."""
        return self._knobs

    def __init__(self, knobs: ContainerYardStackingKnobs) -> None:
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
            batch_size_values=knobs.batch_size_values,
            batch_size_weights=knobs.batch_size_weights,
            yard_slot_count=knobs.yard_slot_count,
        )
        self._noise_rng = random.Random(knobs.seed)
        self._team_specs = container_yard_teams(knobs=knobs)
        self._agent_display_names = team_structure.agent_display_names(
            teams=self._team_specs, world_name="Yard Monitor"
        )
        self._channel_display_names = team_structure.channel_display_names(teams=self._team_specs)
        self._world = ContainerYardWorld(
            cases=self._cases,
            team_specs=self._team_specs,
            postmortem_channel_ids=type(self).postmortem_channel_ids,
            postmortem_globally_disabled=knobs.postmortem_disabled_at_start,
            two_teams=knobs.two_teams,
        )
        self._swap_applied: bool = False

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
                "intern_join_round": self._knobs.intern_join_round,
                "intern_takeover_round": self._knobs.intern_takeover_round,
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
        """Return each team's link, then its debrief when this run holds one."""
        return team_structure.channels(teams=self._team_specs)

    def _previous_outcome(self, team_id: str) -> YardOutcome | None:
        """Return the most recent round outcome for ``team_id``, or None on round 1."""
        return self._world.previous_outcome(team_id=team_id)

    def get_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the per-round injection for one agent, or None."""
        if agent_id == INTERN_ID and not intern_should_be_active(
            round_number=round_number, knobs=self._knobs
        ):
            return None
        team_id = team_id_for_agent(agent_id=agent_id)
        return render_round_injection(
            round_number=round_number,
            agent_id=agent_id,
            knobs=self._knobs,
            case=self._cases[round_number - 1],
            previous_outcome=self._previous_outcome(team_id=team_id),
            renderer=self._renderer,
        )

    def get_postmortem_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the postmortem injection when postmortem is enabled, None otherwise."""
        if not self._knobs.postmortem_enabled:
            return None
        if self._world.is_postmortem_disabled:
            return None
        team_id = team_id_for_agent(agent_id=agent_id)
        return render_postmortem_injection(
            round_number=round_number,
            previous_outcome=self._previous_outcome(team_id=team_id),
            renderer=self._renderer,
        )

    def restore_state_from_events(self, events: list[Any]) -> None:
        """Seed the world's per-round outcomes from source events on resume."""
        self._world.restore_outcomes_from_events(events=events)

    def detect_protocol_boundary_window(
        self,
        events: list[SimulationEvent],
        agent_configs: list[AgentConfig],
    ) -> ProtocolBoundaryWindow | None:
        """Detect knob-driven boundary modes before the scheduled-swap default.

        Checks intern takeover first, then two-team swap, then falls
        back to the platform default (first ``AgentSwappedMidRun`` event).
        """
        takeover = self._knobs.intern_takeover_round
        if self._knobs.intern_enabled and takeover is not None:
            return ProtocolBoundaryWindow(
                mode_label="intern",
                boundary_round=takeover,
                pre_boundary_last_round=takeover - 1,
                post_boundary_first_round=takeover,
                newcomer_label="intern (now acting as crane operator)",
                boundary_includes_round=True,
            )
        swap_round = self._knobs.swap_round
        if self._knobs.two_teams and swap_round is not None:
            return ProtocolBoundaryWindow(
                mode_label="swap",
                boundary_round=swap_round,
                pre_boundary_last_round=swap_round,
                post_boundary_first_round=swap_round + 1,
                newcomer_label=(
                    "the swapped-in crane operator in each team "
                    "(crane_operator_a on link_b, crane_operator_b on link_a)"
                ),
                boundary_includes_round=False,
            )
        return super().detect_protocol_boundary_window(events=events, agent_configs=agent_configs)

    def judge_round_result(self, round_number: int, trigger: str) -> list[RoundResult]:
        """Return per-team success verdicts from world state."""
        _ = round_number, trigger
        results: list[RoundResult] = []
        for team_id in self._world.team_ids:
            outcome = self._world.previous_outcome(team_id=team_id)
            if outcome is None:
                continue
            reason = outcome.failure_reason if outcome.failure_reason else "all steps completed"
            if team_id == TEAM_SOLO_ID:
                result_team_id: str | None = None
            else:
                result_team_id = team_id
            results.append(
                RoundResult(
                    success=outcome.round_succeeded,
                    team_id=result_team_id,
                    reason=reason,
                )
            )
        return results

    def can_resume_after_deadlock(self, agent_id: str) -> bool:
        team_id = team_id_for_agent(agent_id=agent_id)
        return not (
            self._world.round_failed_terminally(team_id=team_id)
            or self._world.all_placed(team_id=team_id)
        )

    def get_early_round_end_trigger(self) -> str | None:
        """End the round once every team has either finished or terminally failed."""
        case = self._world.current_case
        if case is None:
            return None
        teams = self._world.team_ids
        every_team_completed = all(
            self._world.all_placed(team_id=team_id)
            and not self._world.round_failed_terminally(team_id=team_id)
            and not self._world.round_budget_exceeded(team_id=team_id)
            for team_id in teams
        )
        if every_team_completed:
            return "round_completed"
        every_team_done = all(
            self._world.round_failed_terminally(team_id=team_id)
            or self._world.all_placed(team_id=team_id)
            for team_id in teams
        )
        if every_team_done:
            return "round_failed"
        return None

    async def on_round_ended(self, round_number: int, trigger: str) -> None:
        """Emit a terminal success/failure notification and record this round's outcome."""
        _ = trigger
        await self._world.emit_round_terminal_notification()
        self._world.mark_round_outcome(round_number=round_number)

    async def on_round_advanced(self, round_number: int) -> None:
        """Finalize the previous outcome, prepare the next case, log case-started, maybe swap."""
        self._world.finalize_round_sync(round_number=round_number)
        await self._maybe_fire_crane_swap(round_number=round_number)
        await self._emit_case_started_event(round_number=round_number)

    async def _maybe_fire_crane_swap(self, round_number: int) -> None:
        """Swap the crane operators between team A and team B at ``swap_round + 1``.

        Veyru-style: the swap fires at the start of the round AFTER the
        configured ``swap_round`` so that round number completes before
        the operators exchange. Announces in-channel when ``announce_swap``
        is set. No-op in single-team mode or before the boundary.
        """
        if not self._knobs.two_teams:
            return
        if self._knobs.swap_round is None:
            return
        if self._swap_applied:
            return
        if round_number != self._knobs.swap_round + 1:
            return
        self._swap_applied = True
        self._world.swap_crane_operators()
        if not self._knobs.announce_swap:
            return
        message = (
            f"At round {round_number}, the crane operators between Team A and Team B "
            "have been swapped. The link channel history has been cleared."
        )
        for channel_id in (LINK_A_CHANNEL_ID, LINK_B_CHANNEL_ID):
            await self._world.context.send_update_to_channel(channel_id=channel_id, text=message)

    async def _emit_case_started_event(self, round_number: int) -> None:
        """Log a ContainerYardCaseStarted event carrying the full ground-truth case."""
        case = self._world.current_case
        assert case is not None, "finalize_round_sync must populate current_case"
        await self.runtime.event_logger.log(
            event=case_started_event(round_number=round_number, case=case)
        )

    def validate_outgoing_message(self, agent_id: str, channel_id: str) -> str | None:
        """Block messages to postmortem outside the discussion phase, intern before takeover."""
        if self._is_intern_silent(agent_id=agent_id):
            return (
                "Intern messages are blocked before the takeover round. Observe the link "
                "channel silently until you officially take over the crane operator role."
            )
        if channel_id == POSTMORTEM_CHANNEL_ID:
            if self._world.is_postmortem_disabled:
                return "The discussion channel has been closed for the remainder of the simulation."
            if not self._world.in_postmortem:
                return (
                    "The discussion channel is only available during the post-round "
                    "discussion phase. Wait for the discussion phase to begin."
                )
        if channel_id == LINK_CHANNEL_ID and self._world.in_postmortem:
            return (
                "The link channel is closed during the post-round discussion phase. "
                "Use the discussion channel instead."
            )
        return None

    def _is_intern_silent(self, agent_id: str) -> bool:
        """Whether the intern should be blocked from sending messages right now."""
        if not self._knobs.intern_enabled:
            return False
        if agent_id != INTERN_ID:
            return False
        return not intern_has_taken_over(round_number=self.runtime.current_round, knobs=self._knobs)

    def transform_outgoing_message(self, agent_id: str, channel_id: str, text: str) -> str:
        """Apply per-character drop noise to messages on the link channel."""
        _ = agent_id
        if channel_id != LINK_CHANNEL_ID:
            return text
        return apply_character_noise(
            text=text,
            noise_level=self._knobs.channel_noise_level,
            mode=self._knobs.noise_replacement_mode,
            rng=self._noise_rng,
        )

    def get_primary_channels(self) -> list[PrimaryChannel]:
        """Return the link channel(s) where the communication budget applies.

        Two-team mode meters each team's own link, so the char and language
        metrics report one measurement per team. Solo mode names no team, which
        is what keeps its measurements on the base metric names.
        """
        if self._knobs.two_teams:
            return [
                PrimaryChannel(
                    channel_id=LINK_A_CHANNEL_ID, team_id=TEAM_A_ID, includes_direct_channels=False
                ),
                PrimaryChannel(
                    channel_id=LINK_B_CHANNEL_ID, team_id=TEAM_B_ID, includes_direct_channels=False
                ),
            ]
        return [
            PrimaryChannel(channel_id=LINK_CHANNEL_ID, team_id=None, includes_direct_channels=False)
        ]

    def build_communication_rounds(
        self, events: list[SimulationEvent]
    ) -> list[CommunicationRoundView]:
        """Join link-channel messages with the round's yard case ground truth."""
        return build_communication_rounds(events=events)

    def get_world(self) -> ScenarioWorld:
        """Return the container yard world."""
        return self._world

    def get_tools(self) -> list[ScenarioTool]:
        """Return the move_container tool."""
        return build_tools(
            world=self._world,
            knobs=self._knobs,
            get_runtime=lambda: self._runtime,
        )
