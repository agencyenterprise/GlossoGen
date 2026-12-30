"""One game's own scenario, run inside this one.

A game's scenario counts only its own rounds and knows only its own agent ids.
``EmbeddedGame`` holds the scenario with both mappings, and ``GameRuntime`` is the
runtime handle the scenario is bound to: the events it logs through the handle are
recorded under the run's round numbers and player ids.
"""

import functools
from collections.abc import Callable, Mapping

from pydantic import BaseModel

from glossogen.engine.round_world import RoundWorld
from glossogen.models.canvas import CanvasDrawing
from glossogen.models.event import SimulationEvent
from glossogen.models.mcp_responses import DrawingSendResult, SendMessageResult
from glossogen.models.unread_channel_messages import UnreadChannelMessages
from glossogen.scenario_contract.parked_wait import ParkedWait
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.scenario_base import ScenarioRuntimeHandle
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenarios.interleaved_games.game_schedule import GameSchedule
from glossogen.scenarios.interleaved_games.ids import GAME_TITLES, Game

_AGENT_ID_FIELD = "agent_id"


class EmbeddedGame:
    """A game's scenario and world, and the seat each player holds in it."""

    def __init__(
        self,
        game: Game,
        schedule: GameSchedule,
        scenario: SimulationScenario,
        seat_by_player_id: Mapping[str, str],
    ) -> None:
        self.game = game
        self.schedule = schedule
        self.scenario = scenario
        self.world = _metered_world(scenario=scenario)
        self._seat_by_player_id = dict(seat_by_player_id)
        self._player_id_by_seat = {seat: player for player, seat in seat_by_player_id.items()}

    def seat_of(self, player_id: str) -> str:
        """The agent id ``player_id`` holds inside this game."""
        return self._seat_by_player_id[player_id]

    def rules_for(self, player_id: str) -> str:
        """The system prompt this game's scenario gives the player's seat."""
        seat = self.seat_of(player_id=player_id)
        # The model and provider do not reach the prompt.
        configs = self.scenario.get_agents(default_model="unused", default_provider="anthropic")
        return next(config.system_prompt for config in configs if config.agent_id == seat)

    def tool_names_for(self, player_id: str) -> tuple[str, ...]:
        """The names of this game's own tools that the player's seat is offered."""
        seat = self.seat_of(player_id=player_id)
        own_tools = {tool.name for tool in self.scenario.get_tools()}
        configs = self.scenario.get_agents(default_model="unused", default_provider="anthropic")
        return tuple(
            name
            for config in configs
            if config.agent_id == seat
            for name in config.tool_names
            if name in own_tools
        )

    def under_run_ids(self, event: SimulationEvent) -> SimulationEvent:
        """Return a copy of an event this game logged, with the run's round and player id."""
        update: dict[str, object] = {
            "round_number": self.schedule.run_round_number(
                game=self.game, game_round_number=event.round_number
            )
        }
        if _AGENT_ID_FIELD in type(event).model_fields:
            seat = getattr(event, _AGENT_ID_FIELD)
            update[_AGENT_ID_FIELD] = self._player_id_by_seat[seat]
        return event.model_copy(update=update)


class GameEventLog:
    """The run's event log, as one game's scenario writes to it."""

    def __init__(self, embedded: EmbeddedGame, runtime: ScenarioRuntimeHandle) -> None:
        self._embedded = embedded
        self._runtime = runtime

    async def log(self, event: SimulationEvent) -> None:
        """Log ``event`` under the run's round number and player id."""
        await self._runtime.event_logger.log(event=self._embedded.under_run_ids(event=event))


class GameRuntime:
    """The runtime handle one game's scenario is bound to.

    It logs events and reports the game's own round number. Messages, waits and
    channels belong to the run, so the rest of the handle refuses.
    """

    def __init__(self, embedded: EmbeddedGame, runtime: ScenarioRuntimeHandle) -> None:
        self._schedule = embedded.schedule
        self._runtime = runtime
        self._event_log = GameEventLog(embedded=embedded, runtime=runtime)

    @property
    def event_logger(self) -> GameEventLog:
        """The log that records this game's events under the run's ids."""
        return self._event_log

    @property
    def current_round(self) -> int:
        """The current round, by the game's own count."""
        return self._schedule.scheduled_round(
            round_number=self._runtime.current_round
        ).game_round_number

    async def publish_message(
        self, agent_id: str, channel_id: str, text: str, force: bool
    ) -> SendMessageResult:
        """Refused: players send through the run's own ``send_message``."""
        _ = agent_id, channel_id, text, force
        raise _belongs_to_the_run(action="publish_message")

    async def publish_drawing(
        self, agent_id: str, channel_id: str, drawing: CanvasDrawing, force: bool
    ) -> DrawingSendResult:
        """Refused: every game is played in text."""
        _ = agent_id, channel_id, drawing, force
        raise _belongs_to_the_run(action="publish_drawing")

    async def direct_channel_for(self, agent_id: str, recipient_agent_ids: list[str]) -> str:
        """Refused: the run has no direct channels."""
        _ = agent_id, recipient_agent_ids
        raise _belongs_to_the_run(action="direct_channel_for")

    def drain_unread_channel_messages(self, agent_id: str) -> list[UnreadChannelMessages]:
        """Refused: the run delivers messages."""
        _ = agent_id
        raise _belongs_to_the_run(action="drain_unread_channel_messages")

    def parked_waits(self) -> dict[str, ParkedWait]:
        """Refused: the run holds the waits."""
        raise _belongs_to_the_run(action="parked_waits")

    def running_agent_ids(self) -> frozenset[str]:
        """Refused: the run holds the agents."""
        raise _belongs_to_the_run(action="running_agent_ids")

    def release_wait(self, agent_id: str, detail: str) -> bool:
        """Refused: the run holds the waits."""
        _ = agent_id, detail
        raise _belongs_to_the_run(action="release_wait")


def _metered_world(scenario: SimulationScenario) -> RoundWorld:
    """The game's world, which must count what the team sends."""
    world = scenario.get_world()
    if not isinstance(world, RoundWorld):
        raise TypeError(f"{type(scenario).__name__} has no RoundWorld, so it cannot be embedded")
    return world


def _belongs_to_the_run(action: str) -> NotImplementedError:
    """The error for a runtime call that an embedded game may not make."""
    return NotImplementedError(f"an embedded game cannot call {action}: it belongs to the run")


def player_tools(
    embedded: EmbeddedGame, runtime_of: Callable[[], ScenarioRuntimeHandle]
) -> list[ScenarioTool]:
    """Return the game's tools, called by player id and refused in the other game's rounds."""
    return [
        _player_tool(embedded=embedded, tool=tool, runtime_of=runtime_of)
        for tool in embedded.scenario.get_tools()
    ]


def _player_tool(
    embedded: EmbeddedGame, tool: ScenarioTool, runtime_of: Callable[[], ScenarioRuntimeHandle]
) -> ScenarioTool:
    """Wrap one tool. ``functools.wraps`` keeps the signature its schema is built from."""

    @functools.wraps(tool.executor)
    async def executor(agent_id: str, **arguments: object) -> str | BaseModel:
        playing = embedded.schedule.scheduled_round(round_number=runtime_of().current_round).game
        if playing != embedded.game:
            raise ValueError(
                f"{tool.name} belongs to {GAME_TITLES[embedded.game]}, and this is a "
                f"{GAME_TITLES[playing]} round."
            )
        return await tool.executor(agent_id=embedded.seat_of(player_id=agent_id), **arguments)

    return ScenarioTool(name=tool.name, description=tool.description, executor=executor)
