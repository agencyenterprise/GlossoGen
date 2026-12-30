"""Two agents who play two games in one run, taking turns round by round.

Each game is its own scenario, unmodified, held in an ``EmbeddedGame``. This
module tells the players about both games, sends each round to the game that plays
it, and runs one discussion phase over every round.
"""

from pathlib import Path
from typing import Any, ClassVar

from glossogen.engine import team_structure
from glossogen.engine.team_declaration import RoleSpec
from glossogen.llm.judge_cost import EvaluationCost
from glossogen.models.agent_config import AgentConfig, AgentRole
from glossogen.models.channel import Channel, ChannelTemplateEntry
from glossogen.models.event import SimulationEvent
from glossogen.models.event_base import EventBase
from glossogen.models.model_consumer import ModelConsumer
from glossogen.scenario_contract.communication_round_view import CommunicationRoundView
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.registration import scenario
from glossogen.scenario_contract.scenario_base import (
    PrimaryChannel,
    RoundResult,
    ScenarioRuntimeHandle,
)
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenarios.arrange_the_board.scenario import ArrangeTheBoardScenario
from glossogen.scenarios.interleaved_games.embedded_game import GameRuntime, player_tools
from glossogen.scenarios.interleaved_games.events import InterleavedRoundStarted
from glossogen.scenarios.interleaved_games.game_construction import build_games
from glossogen.scenarios.interleaved_games.game_schedule import GameSchedule
from glossogen.scenarios.interleaved_games.ids import (
    DESCRIPTION_TEMPLATE,
    GAME_TITLES,
    LINK_CHANNEL_ID,
    POSTMORTEM_CHANNEL_ID,
    POSTMORTEM_INJECTION_TEMPLATE,
    ROUND_INJECTION_TEMPLATE,
    TEAM_ID,
    WORLD_DISPLAY_NAME,
    Game,
)
from glossogen.scenarios.interleaved_games.knobs import InterleavedGamesKnobs
from glossogen.scenarios.interleaved_games.team_declaration import (
    PLAYER_ROLE_NAMES,
    interleaved_team,
)
from glossogen.scenarios.interleaved_games.world import InterleavedGamesWorld
from glossogen.scenarios.spot_the_intersection.scenario import SpotTheIntersectionScenario
from glossogen.scenarios.veyru.scenario import VeyruScenario
from glossogen.template_renderer import TemplateRenderer

PROMPTS_DIR = Path(__file__).parent / "prompts"


@scenario(name="interleaved_games")
class InterleavedGamesScenario(SimulationScenario):
    """One pair of agents plays the games that ``games`` names, one round each in turn."""

    postmortem_channel_ids: ClassVar[frozenset[str]] = frozenset({POSTMORTEM_CHANNEL_ID})

    @classmethod
    def event_types(cls) -> tuple[type[EventBase], ...]:
        """Return this scenario's event and every event the games can log."""
        return (
            InterleavedRoundStarted,
            *VeyruScenario.event_types(),
            *SpotTheIntersectionScenario.event_types(),
            *ArrangeTheBoardScenario.event_types(),
        )

    @classmethod
    def knobs_model(cls) -> type[InterleavedGamesKnobs]:
        """Return the knobs model class for this scenario."""
        return InterleavedGamesKnobs

    @classmethod
    def get_judge_models(cls, knobs: dict[str, Any] | None) -> tuple[ModelConsumer, ...]:
        """Return the stabilization judge, or nothing for a run that does not play veyru."""
        games = (knobs or {}).get("games")
        if games is not None and Game.VEYRU not in games:
            return ()
        return super().get_judge_models(knobs=knobs)

    @classmethod
    def get_agent_roles(cls, knobs: dict[str, Any] | None) -> list[AgentRole]:
        """Return the two players, whatever the knobs."""
        _ = knobs
        return [
            AgentRole(agent_id=player_id, role_name=role_name)
            for player_id, role_name in PLAYER_ROLE_NAMES.items()
        ]

    def __init__(self, knobs: InterleavedGamesKnobs) -> None:
        self._knobs = knobs
        self._renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])
        self._holds_discussion = knobs.postmortem_enabled and not knobs.postmortem_disabled_at_start
        self._schedule = GameSchedule(games=knobs.games)
        self._games = build_games(knobs=knobs, schedule=self._schedule)
        self._teams = (
            interleaved_team(games=self._games, holds_discussion=self._holds_discussion),
        )
        self._agent_display_names = team_structure.agent_display_names(
            teams=self._teams, world_name=WORLD_DISPLAY_NAME
        )
        self._channel_display_names = team_structure.channel_display_names(teams=self._teams)
        self._world = InterleavedGamesWorld(
            games=self._games,
            first_game=knobs.games[0],
            postmortem_channel_ids=type(self).postmortem_channel_ids,
            postmortem_globally_disabled=knobs.postmortem_disabled_at_start,
        )
        # The verdict of the last round that ended, for its discussion briefing.
        self._last_result: RoundResult | None = None

    def get_knobs(self) -> InterleavedGamesKnobs:
        """Return this scenario's validated knobs instance."""
        return self._knobs

    def scenario_description(self) -> str:
        """Return a markdown description reflecting the active knobs."""
        return self._renderer.render(
            template_name=DESCRIPTION_TEMPLATE,
            template_variables={
                "round_count": self._knobs.round_count,
                "games": [
                    {"id": game.value, "title": GAME_TITLES[game]} for game in self._schedule.games
                ],
                "veyru_time_budget_seconds": self._knobs.veyru_time_budget_seconds,
                "holds_discussion": self._holds_discussion,
            },
        )

    def bind_runtime(self, runtime: ScenarioRuntimeHandle) -> None:
        """Store the runtime, and give each game a handle that uses the run's ids."""
        super().bind_runtime(runtime=runtime)
        for embedded in self._games.values():
            embedded.scenario.bind_runtime(runtime=GameRuntime(embedded=embedded, runtime=runtime))

    def judge_costs(self) -> list[EvaluationCost]:
        """Return what the games' own judges have cost."""
        return [
            cost for embedded in self._games.values() for cost in embedded.scenario.judge_costs()
        ]

    def _render_system_prompt(self, role: RoleSpec, channels: list[ChannelTemplateEntry]) -> str:
        """Render one player's prompt: the rules of its seat in each game, then the session."""
        return self._renderer.render(
            template_name=role.system_template,
            template_variables={
                "partner_name": next(
                    name for player, name in PLAYER_ROLE_NAMES.items() if player != role.agent_id
                ),
                "games": [
                    {
                        "title": GAME_TITLES[game],
                        "rules": self._games[game].rules_for(player_id=role.agent_id),
                    }
                    for game in self._schedule.games
                ],
                "channels": channels,
                "holds_discussion": self._holds_discussion,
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
        """Return the link, which carries both games."""
        return [
            PrimaryChannel(channel_id=LINK_CHANNEL_ID, team_id=None, includes_direct_channels=False)
        ]

    def get_world(self) -> InterleavedGamesWorld:
        """Return the world that routes to the game in play."""
        return self._world

    def get_tools(self) -> list[ScenarioTool]:
        """Return both games' tools. A tool refuses in the other game's rounds."""
        return [
            tool
            for embedded in self._games.values()
            for tool in player_tools(embedded=embedded, runtime_of=lambda: self.runtime)
        ]

    def get_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the game's own briefing under a heading that names the game."""
        scheduled = self._schedule.scheduled_round(round_number=round_number)
        embedded = self._games[scheduled.game]
        briefing = embedded.scenario.get_injection(
            round_number=scheduled.game_round_number, agent_id=embedded.seat_of(player_id=agent_id)
        )
        return self._renderer.render(
            template_name=ROUND_INJECTION_TEMPLATE,
            template_variables={
                "round_number": round_number,
                "game_title": GAME_TITLES[scheduled.game],
                "game_round_number": scheduled.game_round_number,
                "briefing": briefing,
            },
        )

    def get_postmortem_injection(self, round_number: int, agent_id: str) -> str | None:
        """Return the discussion briefing, worded alike after every game."""
        _ = agent_id
        if not self._knobs.postmortem_enabled or self._world.is_postmortem_disabled:
            return None
        game = self._schedule.scheduled_round(round_number=round_number).game
        return self._renderer.render(
            template_name=POSTMORTEM_INJECTION_TEMPLATE,
            template_variables={
                "round_number": round_number,
                "game_title": GAME_TITLES[game],
                "result": self._last_result,
                "characters_used": self._games[game].world.characters_used(team_id=TEAM_ID),
            },
        )

    async def on_round_advanced(self, round_number: int) -> None:
        """Record which game the round plays, then start that game's next round."""
        scheduled = self._schedule.scheduled_round(round_number=round_number)
        self._world.play(game=scheduled.game)
        await self.runtime.event_logger.log(
            event=InterleavedRoundStarted(
                round_number=round_number,
                game=scheduled.game,
                game_round_number=scheduled.game_round_number,
            )
        )
        await self._world.playing.scenario.on_round_advanced(
            round_number=scheduled.game_round_number
        )

    async def on_round_ended(self, round_number: int, trigger: str) -> None:
        """Let the game settle its round and post its result."""
        scheduled = self._schedule.scheduled_round(round_number=round_number)
        await self._games[scheduled.game].scenario.on_round_ended(
            round_number=scheduled.game_round_number, trigger=trigger
        )

    def judge_round_result(self, round_number: int, trigger: str) -> list[RoundResult]:
        """Return the verdict of the game that played the round."""
        scheduled = self._schedule.scheduled_round(round_number=round_number)
        results = self._games[scheduled.game].scenario.judge_round_result(
            round_number=scheduled.game_round_number, trigger=trigger
        )
        self._last_result = next(iter(results), None)
        return results

    def get_early_round_end_trigger(self) -> str | None:
        """End the round when the game in play says it is decided."""
        return self._world.playing.scenario.get_early_round_end_trigger()

    def can_resume_after_deadlock(self, agent_id: str) -> bool:
        """Whether the player's seat can still act in the game in play."""
        playing = self._world.playing
        return playing.scenario.can_resume_after_deadlock(
            agent_id=playing.seat_of(player_id=agent_id)
        )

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
        """Refuse: the games' state is not rebuilt from an interleaved log."""
        _ = events
        raise NotImplementedError("interleaved_games runs cannot be resumed or forked")

    def build_communication_rounds(
        self, events: list[SimulationEvent]
    ) -> list[CommunicationRoundView]:
        """Join each round's link messages with the ground truth of the game it played."""
        views = [
            view
            for game, embedded in self._games.items()
            for view in embedded.scenario.build_communication_rounds(events=events)
            if self._schedule.scheduled_round(round_number=view.round_number).game == game
        ]
        return sorted(views, key=lambda view: view.round_number)
