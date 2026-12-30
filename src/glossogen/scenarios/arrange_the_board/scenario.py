"""Two players each hold the other's orders and move the objects on their own board.

The game shares spot_the_intersection's board: the same shapes, colors, grid and
cell names. A pair needs those three facts in both games, to say what is on a
board in one and what to do to it in the other. Scoring is deterministic.
"""

from pathlib import Path
from typing import Any, ClassVar

from glossogen.engine import team_structure
from glossogen.engine.team_declaration import RoleSpec
from glossogen.models.agent_config import AgentConfig, AgentRole
from glossogen.models.channel import Channel, ChannelTemplateEntry
from glossogen.models.event import SimulationEvent
from glossogen.models.event_base import EventBase
from glossogen.scenario_contract.communication_round_view import CommunicationRoundView
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.registration import scenario
from glossogen.scenario_contract.scenario_base import PrimaryChannel, RoundResult
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenarios.arrange_the_board.board_orders import draw_round, render_order_line
from glossogen.scenarios.arrange_the_board.communication_rounds import build_communication_rounds
from glossogen.scenarios.arrange_the_board.events import (
    ArrangeTheBoardRoundStarted,
    BoardObjectMoved,
    PlayerBoardRecord,
)
from glossogen.scenarios.arrange_the_board.ids import (
    ALL_MOVES_MADE_TRIGGER,
    DESCRIPTION_TEMPLATE,
    LINK_CHANNEL_ID,
    PARTNER_OF,
    PLAYER_INJECTION_TEMPLATE,
    PLAYER_ROLE_NAMES,
    POSTMORTEM_CHANNEL_ID,
    POSTMORTEM_INJECTION_TEMPLATE,
)
from glossogen.scenarios.arrange_the_board.knobs import ArrangeTheBoardKnobs
from glossogen.scenarios.arrange_the_board.team_declaration import arrange_team
from glossogen.scenarios.arrange_the_board.tools import build_tools
from glossogen.scenarios.arrange_the_board.world import ArrangeOutcome, ArrangeTheBoardWorld
from glossogen.scenarios.spot_the_intersection.board_model import column_letter
from glossogen.scenarios.spot_the_intersection.board_rendering import render_board_line
from glossogen.template_renderer import TemplateRenderer

PROMPTS_DIR = Path(__file__).parent / "prompts"
_WORLD_DISPLAY_NAME = "Game"


@scenario(name="arrange_the_board")
class ArrangeTheBoardScenario(SimulationScenario):
    """Two players pass each other orders and rearrange their boards, in few characters."""

    postmortem_channel_ids: ClassVar[frozenset[str]] = frozenset({POSTMORTEM_CHANNEL_ID})

    @classmethod
    def event_types(cls) -> tuple[type[EventBase], ...]:
        """Return the event classes this scenario logs, all defined in its ``events`` module."""
        return (ArrangeTheBoardRoundStarted, BoardObjectMoved)

    @classmethod
    def knobs_model(cls) -> type[ArrangeTheBoardKnobs]:
        """Return the knobs model class for this scenario."""
        return ArrangeTheBoardKnobs

    @classmethod
    def get_agent_roles(cls, knobs: dict[str, Any] | None) -> list[AgentRole]:
        """Return the two players, whatever the knobs."""
        _ = knobs
        return [
            AgentRole(agent_id=player_id, role_name=role_name)
            for player_id, role_name in PLAYER_ROLE_NAMES.items()
        ]

    def __init__(self, knobs: ArrangeTheBoardKnobs) -> None:
        self._knobs = knobs
        self._renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])
        self._holds_discussion = knobs.postmortem_enabled and not knobs.postmortem_disabled_at_start
        self._teams = (arrange_team(holds_discussion=self._holds_discussion),)
        self._agent_display_names = team_structure.agent_display_names(
            teams=self._teams, world_name=_WORLD_DISPLAY_NAME
        )
        self._channel_display_names = team_structure.channel_display_names(teams=self._teams)
        self._rounds = [
            draw_round(
                seed=knobs.seed,
                round_number=round_number,
                grid_size=knobs.grid_size,
                object_count=knobs.object_count,
                order_count=knobs.order_count,
            )
            for round_number in range(1, knobs.round_count + 1)
        ]
        self._world = ArrangeTheBoardWorld(
            team_specs=self._teams,
            order_count=knobs.order_count,
            postmortem_channel_ids=type(self).postmortem_channel_ids,
            postmortem_globally_disabled=knobs.postmortem_disabled_at_start,
        )

    def get_knobs(self) -> ArrangeTheBoardKnobs:
        """Return this scenario's validated knobs instance."""
        return self._knobs

    def scenario_description(self) -> str:
        """Return a description reflecting the active knobs."""
        return self._renderer.render(
            template_name=DESCRIPTION_TEMPLATE,
            template_variables={
                "round_count": self._knobs.round_count,
                "grid_size": self._knobs.grid_size,
                "object_count": self._knobs.object_count,
                "order_count": self._knobs.order_count,
            },
        )

    def _render_system_prompt(self, role: RoleSpec, channels: list[ChannelTemplateEntry]) -> str:
        """Render one player's rules."""
        return self._renderer.render(
            template_name=role.system_template,
            template_variables={
                "partner_name": PLAYER_ROLE_NAMES[PARTNER_OF[role.agent_id]],
                "grid_size": self._knobs.grid_size,
                "first_column": column_letter(column=0),
                "last_column": column_letter(column=self._knobs.grid_size - 1),
                "order_count": self._knobs.order_count,
                "holds_discussion": self._holds_discussion,
                "channels": channels,
            },
        )

    def get_agents(self, default_model: str, default_provider: str) -> list[AgentConfig]:
        """Return the two players, wired to the channels they share."""
        return team_structure.build_agent_configs(
            teams=self._teams,
            render_system_prompt=self._render_system_prompt,
            default_model=default_model,
            default_provider=default_provider,
            compaction=self._knobs.compaction,
        )

    def get_channels(self) -> list[Channel]:
        """Return the link, then the discussion channel when the run holds one."""
        return team_structure.channels(teams=self._teams)

    def get_primary_channels(self) -> list[PrimaryChannel]:
        """Return the link."""
        return [
            PrimaryChannel(channel_id=LINK_CHANNEL_ID, team_id=None, includes_direct_channels=False)
        ]

    def get_world(self) -> ArrangeTheBoardWorld:
        """Return the world that holds the boards."""
        return self._world

    def get_tools(self) -> list[ScenarioTool]:
        """Return the ``move_object`` tool."""
        return build_tools(
            world=self._world, grid_size=self._knobs.grid_size, runtime_of=lambda: self.runtime
        )

    def get_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the player's own board, its partner's orders and the last result."""
        boards = self._rounds[round_number - 1]
        return self._renderer.render(
            template_name=PLAYER_INJECTION_TEMPLATE,
            template_variables={
                "round_number": round_number,
                "outcome": self._world.outcome_of(round_number=round_number - 1),
                "board_lines": [render_board_line(obj=held) for held in boards[agent_id].objects],
                "order_lines": [
                    render_order_line(order=order) for order in boards[PARTNER_OF[agent_id]].orders
                ],
            },
        )

    def get_postmortem_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the discussion briefing while the run holds discussions."""
        _ = agent_id
        if not self._knobs.postmortem_enabled or self._world.is_postmortem_disabled:
            return None
        return self._renderer.render(
            template_name=POSTMORTEM_INJECTION_TEMPLATE,
            template_variables={
                "round_number": round_number,
                "outcome": self._world.outcome_of(round_number=round_number),
            },
        )

    async def on_round_advanced(self, round_number: int) -> None:
        """Lay out the round's boards and record them with their orders."""
        boards = self._rounds[round_number - 1]
        self._world.load_round(boards=boards)
        await self.runtime.event_logger.log(
            event=ArrangeTheBoardRoundStarted(
                round_number=round_number,
                grid_size=self._knobs.grid_size,
                boards=[
                    PlayerBoardRecord(
                        player_id=player_id,
                        board=[render_board_line(obj=held) for held in board.objects],
                        orders=[render_order_line(order=order) for order in board.orders],
                    )
                    for player_id, board in boards.items()
                ],
            )
        )

    async def on_round_ended(self, round_number: int, trigger: str) -> None:
        """Score the round and tell the pair its result."""
        _ = trigger
        outcome = self._world.settle_round(round_number=round_number)
        await self._world.announce(text=f"ROUND RESULT. {_result_sentence(outcome=outcome)}")

    def judge_round_result(self, round_number: int, trigger: str) -> list[RoundResult]:
        """Return the pair's verdict: both boards ended as ordered."""
        _ = trigger
        outcome = self._world.settle_round(round_number=round_number)
        return [
            RoundResult(
                success=outcome.success,
                team_id=None,
                reason=(
                    f"{outcome.moves_correct}/{outcome.moves_required} moves as ordered, "
                    f"{outcome.moves_made} made, {outcome.characters_used} chars"
                ),
            )
        ]

    def get_early_round_end_trigger(self) -> str | None:
        """End the round once both players have made every move."""
        if self._world.all_moves_made():
            return ALL_MOVES_MADE_TRIGGER
        return None

    def can_resume_after_deadlock(self, agent_id: str) -> bool:
        """Whether the player still has a move to make."""
        return self._world.moves_made(player_id=agent_id) < self._knobs.order_count

    def validate_outgoing_message(self, agent_id: str, channel_id: str) -> str | None:
        """Keep the discussion channel to its phase, and the link out of it."""
        _ = agent_id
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
                "The link is closed during the post-round discussion phase. "
                "Use the discussion channel instead."
            )
        return None

    def restore_state_from_events(self, events: list[Any]) -> None:
        """Refuse: the boards and results are not rebuilt from a log."""
        _ = events
        raise NotImplementedError("arrange_the_board runs cannot be resumed or forked")

    def build_communication_rounds(
        self, events: list[SimulationEvent]
    ) -> list[CommunicationRoundView]:
        """Join link messages with each round's boards and orders."""
        return build_communication_rounds(events=events)


def _result_sentence(outcome: ArrangeOutcome) -> str:
    """The end-of-round result the pair reads on the link."""
    characters = f"using {outcome.characters_used} characters"
    if outcome.success:
        return f"Correct: both boards ended as ordered, {characters}."
    if outcome.moves_made < outcome.moves_required:
        return (
            f"Your team did not finish: only {outcome.moves_made} of {outcome.moves_required} "
            f"moves were made, {characters}."
        )
    return (
        f"Incorrect: {outcome.moves_correct} of {outcome.moves_required} moves were as ordered, "
        f"{characters}."
    )
