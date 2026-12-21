"""Spot-the-difference (reconstruction from split data) simulation scenario.

Each round the environment generates a scene of objects on a grid and a
near-identical copy with exactly K planted differences (an attribute changed,
an object moved, an object added, or an object removed). Each team has two
symmetric viewers: the left viewer sees scene A, the right viewer sees scene
B. Neither sees the other scene nor the differences, so a difference is only
discoverable by exchanging descriptions over the link channel.

Two-team mode runs two isolated teams on the identical scene pair each round.
A team is eligible only if it identifies every difference with no incorrect
guesses (the correctness gate); among eligible teams, the one that exchanged
the fewest characters wins, and the winner is announced each round as
in-context reinforcement.

Heavy logic lives in dedicated sibling modules: :mod:`scene_generation`
(seeded scene + difference planting), :mod:`world` (per-team character
accounting and submission locking), :mod:`difference_judge` (the free-text
submission judge), :mod:`mcp_tools` (the ``submit_differences`` tool),
:mod:`team_declaration` (the teams, roles and channels the engine derives the
run from), and :mod:`injection_rendering` (per-round and postmortem prompts).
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
from glossogen.scenarios.spot_the_difference.case_event_conversion import case_started_event
from glossogen.scenarios.spot_the_difference.evaluation.build_communication_rounds import (
    build_communication_rounds,
)
from glossogen.scenarios.spot_the_difference.events import (
    DifferenceSubmissionJudged,
    SpotTheDifferenceCaseStarted,
)
from glossogen.scenarios.spot_the_difference.ids import (
    LINK_A_CHANNEL_ID,
    LINK_B_CHANNEL_ID,
    LINK_CHANNEL_ID,
    POSTMORTEM_A_CHANNEL_ID,
    POSTMORTEM_B_CHANNEL_ID,
    POSTMORTEM_CHANNEL_ID,
    TEAM_A_ID,
    TEAM_B_ID,
    TEAM_SOLO_ID,
    VIEWER_LEFT_A_ID,
    VIEWER_LEFT_A_ROLE,
    VIEWER_LEFT_B_ID,
    VIEWER_LEFT_B_ROLE,
    VIEWER_LEFT_ID,
    VIEWER_LEFT_ROLE,
    VIEWER_RIGHT_A_ID,
    VIEWER_RIGHT_A_ROLE,
    VIEWER_RIGHT_B_ID,
    VIEWER_RIGHT_B_ROLE,
    VIEWER_RIGHT_ID,
    VIEWER_RIGHT_ROLE,
)
from glossogen.scenarios.spot_the_difference.injection_rendering import (
    render_postmortem_injection,
    render_round_injection,
)
from glossogen.scenarios.spot_the_difference.knobs import SpotTheDifferenceKnobs
from glossogen.scenarios.spot_the_difference.run_detail_extension import (
    SpotTheDifferenceRunDetailExtension,
)
from glossogen.scenarios.spot_the_difference.scene_generation import get_cases
from glossogen.scenarios.spot_the_difference.team_declaration import spot_teams
from glossogen.scenarios.spot_the_difference.team_routing import (
    AGENT_ID_TO_TEAM_ID,
    team_id_for_agent,
)
from glossogen.scenarios.spot_the_difference.tools import build_tools
from glossogen.scenarios.spot_the_difference.world import SpotTheDifferenceWorld
from glossogen.scenarios.spot_the_difference.world_state import DiffOutcome
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"

_POSTMORTEM_CHANNELS = frozenset(
    {POSTMORTEM_CHANNEL_ID, POSTMORTEM_A_CHANNEL_ID, POSTMORTEM_B_CHANNEL_ID}
)
_LINK_CHANNELS = frozenset({LINK_CHANNEL_ID, LINK_A_CHANNEL_ID, LINK_B_CHANNEL_ID})

_VIEWER_ROLE_NAMES = frozenset(
    {
        VIEWER_LEFT_ROLE,
        VIEWER_RIGHT_ROLE,
        VIEWER_LEFT_A_ROLE,
        VIEWER_RIGHT_A_ROLE,
        VIEWER_LEFT_B_ROLE,
        VIEWER_RIGHT_B_ROLE,
    }
)


@scenario(name="spot_the_difference")
class SpotTheDifferenceScenario(SimulationScenario):
    """Two-viewer-per-team spot-the-difference reconstruction scenario."""

    @classmethod
    def event_types(cls) -> tuple[type[EventBase], ...]:
        """Return the event classes this scenario logs, all defined in its ``events`` module."""
        return (
            SpotTheDifferenceCaseStarted,
            DifferenceSubmissionJudged,
        )

    postmortem_channel_ids: ClassVar[frozenset[str]] = frozenset(
        {POSTMORTEM_CHANNEL_ID, POSTMORTEM_A_CHANNEL_ID, POSTMORTEM_B_CHANNEL_ID}
    )

    @classmethod
    def get_agent_roles(cls, knobs: dict[str, Any] | None) -> list[AgentRole]:
        """Return the role list: 2 for single-team, 4 for two-team."""
        two_teams = cls.resolve_bool_knob(knobs=knobs, field_name="two_teams")
        if two_teams:
            return [
                AgentRole(agent_id=VIEWER_LEFT_A_ID, role_name=VIEWER_LEFT_A_ROLE),
                AgentRole(agent_id=VIEWER_RIGHT_A_ID, role_name=VIEWER_RIGHT_A_ROLE),
                AgentRole(agent_id=VIEWER_LEFT_B_ID, role_name=VIEWER_LEFT_B_ROLE),
                AgentRole(agent_id=VIEWER_RIGHT_B_ID, role_name=VIEWER_RIGHT_B_ROLE),
            ]
        return [
            AgentRole(agent_id=VIEWER_LEFT_ID, role_name=VIEWER_LEFT_ROLE),
            AgentRole(agent_id=VIEWER_RIGHT_ID, role_name=VIEWER_RIGHT_ROLE),
        ]

    @classmethod
    def run_detail_extension(cls) -> ScenarioRunDetailExtension:
        """The case ground truth and judge verdicts the run page shows."""
        return SpotTheDifferenceRunDetailExtension()

    @classmethod
    def knobs_model(cls) -> type[SpotTheDifferenceKnobs]:
        """Return the knobs model class for this scenario."""
        return SpotTheDifferenceKnobs

    def get_knobs(self) -> SpotTheDifferenceKnobs:
        """Return this scenario's validated knobs instance."""
        return self._knobs

    def __init__(self, knobs: SpotTheDifferenceKnobs) -> None:
        self._knobs = knobs
        self._renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])
        self._postmortem_initially_active: bool = (
            knobs.postmortem_enabled and not knobs.postmortem_disabled_at_start
        )
        self._cases = get_cases(
            seed=knobs.seed,
            round_count=knobs.round_count,
            grid_size=knobs.grid_size,
            round_time_budget_seconds=knobs.round_time_budget_seconds,
            object_count_values=knobs.object_count_values,
            object_count_weights=knobs.object_count_weights,
            difference_count_values=knobs.difference_count_values,
            difference_count_weights=knobs.difference_count_weights,
            difference_kinds=knobs.difference_kinds,
            easy_round_numbers=knobs.easy_round_numbers,
        )
        self._noise_rng = random.Random(knobs.seed)
        self._team_specs = spot_teams(knobs=knobs)
        self._agent_display_names = team_structure.agent_display_names(
            teams=self._team_specs, world_name="Game Host"
        )
        self._channel_display_names = team_structure.channel_display_names(teams=self._team_specs)
        self._world = SpotTheDifferenceWorld(
            cases=self._cases,
            team_specs=self._team_specs,
            postmortem_channel_ids=type(self).postmortem_channel_ids,
            postmortem_globally_disabled=knobs.postmortem_disabled_at_start,
            two_teams=knobs.two_teams,
            shared_link=knobs.shared_link,
            all_must_submit=knobs.all_must_submit,
            score_characters=knobs.score_characters,
        )

    def scenario_description(self) -> str:
        """Return a markdown description reflecting the active knobs."""
        return self._renderer.render(
            template_name="description.jinja",
            template_variables={
                "round_count": self._knobs.round_count,
                "two_teams": self._knobs.two_teams,
                "score_characters": self._knobs.score_characters,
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
                "two_teams": self._knobs.two_teams,
                "shared_link": self._knobs.shared_link,
                "all_must_submit": self._knobs.all_must_submit,
                "score_characters": self._knobs.score_characters,
                "round_time_budget_seconds": self._knobs.round_time_budget_seconds,
                "grid_size": self._knobs.grid_size,
                "difference_kinds": self._knobs.difference_kinds,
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
        """Return each team's link, then its debrief when this run holds one.

        Under ``shared_link`` both teams name the same link, which the engine
        merges into one channel carrying every viewer.
        """
        return team_structure.channels(teams=self._team_specs)

    def _previous_outcome(self, team_id: str) -> DiffOutcome | None:
        """Return the most recent round outcome for ``team_id``, or None on round 1."""
        return self._world.previous_outcome(team_id=team_id)

    def get_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the per-round injection for one agent, or None."""
        if agent_id not in AGENT_ID_TO_TEAM_ID:
            return None
        team_id = team_id_for_agent(agent_id=agent_id)
        return render_round_injection(
            round_number=round_number,
            agent_id=agent_id,
            case=self._cases[round_number - 1],
            previous_outcome=self._previous_outcome(team_id=team_id),
            two_teams=self._knobs.two_teams,
            score_characters=self._knobs.score_characters,
            renderer=self._renderer,
        )

    def get_postmortem_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the postmortem injection when postmortem is enabled, None otherwise."""
        if not self._knobs.postmortem_enabled:
            return None
        if self._world.is_postmortem_disabled:
            return None
        if agent_id not in AGENT_ID_TO_TEAM_ID:
            return None
        team_id = team_id_for_agent(agent_id=agent_id)
        return render_postmortem_injection(
            round_number=round_number,
            previous_outcome=self._previous_outcome(team_id=team_id),
            score_characters=self._knobs.score_characters,
            renderer=self._renderer,
        )

    def restore_state_from_events(self, events: list[Any]) -> None:
        """Seed the world's per-round outcomes from source events on resume."""
        self._world.restore_outcomes_from_events(events=events)

    def judge_round_result(self, round_number: int, trigger: str) -> list[RoundResult]:
        """Return per-team success verdicts (the correctness gate) from world state."""
        _ = round_number, trigger
        results: list[RoundResult] = []
        for team_id in self._world.team_ids:
            outcome = self._world.previous_outcome(team_id=team_id)
            if outcome is None:
                continue
            if team_id == TEAM_SOLO_ID:
                result_team_id: str | None = None
            else:
                result_team_id = team_id
            results.append(
                RoundResult(
                    success=outcome.eligible,
                    team_id=result_team_id,
                    reason=_outcome_reason(outcome=outcome),
                )
            )
        return results

    def can_resume_after_deadlock(self, agent_id: str) -> bool:
        return self._world.can_submit(
            team_id=team_id_for_agent(agent_id=agent_id), agent_id=agent_id
        )

    def get_early_round_end_trigger(self) -> str | None:
        """End the round once every team has submitted (or exhausted its budget when one is set)."""
        if self._world.current_case is None:
            return None
        if self._world.all_teams_done():
            return "all_teams_done"
        return None

    async def on_round_ended(self, round_number: int, trigger: str) -> None:
        """Score this round and reveal each team's result on its link channel."""
        _ = trigger
        self._world.mark_round_outcome(round_number=round_number)
        await self._world.emit_round_terminal_notification()

    async def on_round_advanced(self, round_number: int) -> None:
        """Finalize the previous outcome, load the next case, log case-started."""
        self._world.finalize_round_sync(round_number=round_number)
        await self._emit_case_started_event(round_number=round_number)

    async def _emit_case_started_event(self, round_number: int) -> None:
        """Log a SpotTheDifferenceCaseStarted event carrying the full ground-truth case."""
        case = self._world.current_case
        assert case is not None, "finalize_round_sync must populate current_case"
        await self.runtime.event_logger.log(
            event=case_started_event(round_number=round_number, case=case)
        )

    def validate_outgoing_message(self, agent_id: str, channel_id: str) -> str | None:
        """Block postmortem messages outside the discussion phase, link messages during it."""
        _ = agent_id
        if channel_id in _POSTMORTEM_CHANNELS:
            if self._world.is_postmortem_disabled:
                return "The discussion channel has been closed for the remainder of the simulation."
            if not self._world.in_postmortem:
                return (
                    "The discussion channel is only available during the post-round "
                    "discussion phase. Wait for the discussion phase to begin."
                )
        if channel_id in _LINK_CHANNELS and self._world.in_postmortem:
            return (
                "The link channel is closed during the post-round discussion phase. "
                "Use the discussion channel instead."
            )
        return None

    def transform_outgoing_message(self, agent_id: str, channel_id: str, text: str) -> str:
        """Apply per-character drop noise to messages on the link channels."""
        _ = agent_id
        if channel_id not in _LINK_CHANNELS:
            return text
        return apply_character_noise(
            text=text,
            noise_level=self._knobs.channel_noise_level,
            mode=self._knobs.noise_replacement_mode,
            rng=self._noise_rng,
        )

    def get_primary_channels(self) -> list[PrimaryChannel]:
        """Return the link channel(s) evaluators score.

        Isolated two-team mode scores each team's own link channel separately
        (``perplexity_team_a`` / ``_team_b``); ``shared_link`` collapses to the
        single shared channel, so the char/language metrics pool both teams into
        one measurement (base names). Solo mode uses the lone link channel.
        """
        if self._knobs.two_teams and self._knobs.shared_link:
            return [
                PrimaryChannel(
                    channel_id=LINK_CHANNEL_ID, team_id=None, includes_direct_channels=False
                )
            ]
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
        """Join link-channel messages with the round's planted-difference ground truth."""
        return build_communication_rounds(events=events)

    def get_protocol_probe_config(self) -> ProtocolProbeConfig | None:
        """Opt into the protocol-probe metric family with one symmetric viewer role group.

        None without ``score_characters``: the probe asks for the most efficient opening message.
        """
        if not self._knobs.score_characters:
            return None
        scenario_root = Path(__file__).resolve().parent
        return ProtocolProbeConfig(
            questions_path=scenario_root / "protocol_probe_questions.json",
            prompts_dir=scenario_root / "prompts" / "probe",
            role_groups={"viewer": _VIEWER_ROLE_NAMES},
            role_templates={"viewer": "viewer_probe.jinja"},
        )

    def get_protocol_explanation_config(self) -> ProtocolExplanationConfig | None:
        """Tailor the protocol-explanation metric with the viewer describe template.

        None without ``score_characters``: the debrief tells the agent it saved characters.
        """
        if not self._knobs.score_characters:
            return None
        scenario_root = Path(__file__).resolve().parent
        return ProtocolExplanationConfig(
            prompts_dir=scenario_root / "prompts" / "describe",
            role_groups={"viewer": _VIEWER_ROLE_NAMES},
            role_templates={"viewer": "viewer_describe.jinja"},
            template_variables={},
        )

    def get_world(self) -> ScenarioWorld:
        """Return the spot_the_difference world."""
        return self._world

    def get_tools(self) -> list[ScenarioTool]:
        """Return the submit_differences tool."""
        return build_tools(
            world=self._world,
            judge_provider=self.round_judge,
            get_runtime=lambda: self._runtime,
        )


def _outcome_reason(outcome: DiffOutcome) -> str:
    """Human-readable round-result reason for a RoundResult."""
    base = f"found {outcome.found_count}/{outcome.total_differences}"
    if outcome.false_positive_count > 0:
        base = f"{base}, {outcome.false_positive_count} incorrect"
    base = f"{base}, {outcome.characters_used} chars"
    if outcome.members_required > 1 and outcome.members_submitted < outcome.members_required:
        return (
            f"only {outcome.members_submitted}/{outcome.members_required} members submitted "
            f"({base})"
        )
    if not outcome.submitted:
        return f"did not submit ({base})"
    if outcome.competitive and outcome.won:
        return f"won — {base}"
    if outcome.eligible:
        return f"all found — {base}"
    if not outcome.agreed:
        return f"members disagreed — {base}"
    if (
        outcome.budget_exceeded
        and outcome.found_count == outcome.total_differences
        and outcome.false_positive_count == 0
    ):
        return f"over budget — {base}"
    return f"incomplete — {base}"
