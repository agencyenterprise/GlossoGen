"""The world of an interleaved run: it hands everything to the game being played.

Each game keeps its own world, with its own round state and character count. A
world whose game is not being played hears nothing, so its state waits for its
next round.
"""

from collections.abc import Mapping

from glossogen.scenario_contract.scenario_world import MessageEvent, ScenarioWorld, WorldContext
from glossogen.scenarios.interleaved_games.embedded_game import EmbeddedGame
from glossogen.scenarios.interleaved_games.ids import Game


class InterleavedGamesWorld(ScenarioWorld):
    """Routes messages and the discussion phase to the world of the game in play."""

    def __init__(
        self,
        games: Mapping[Game, EmbeddedGame],
        first_game: Game,
        postmortem_channel_ids: frozenset[str],
        postmortem_globally_disabled: bool,
    ) -> None:
        super().__init__(
            postmortem_channel_ids=postmortem_channel_ids,
            postmortem_globally_disabled=postmortem_globally_disabled,
        )
        self._games = games
        self._playing = games[first_game]

    @property
    def playing(self) -> EmbeddedGame:
        """The game of the round in play, or of the last round during its discussion."""
        return self._playing

    def play(self, game: Game) -> None:
        """Make ``game`` the one that hears messages."""
        self._playing = self._games[game]

    def bind_context(self, context: WorldContext) -> None:
        """Attach the context to every game's world, so each can post its notices."""
        super().bind_context(context=context)
        for embedded in self._games.values():
            embedded.world.bind_context(context=context)

    def enter_postmortem(self) -> None:
        """Open the discussion phase, in which the game's tools refuse to act."""
        super().enter_postmortem()
        self._playing.world.enter_postmortem()

    def exit_postmortem(self) -> None:
        """Close the discussion phase."""
        super().exit_postmortem()
        self._playing.world.exit_postmortem()

    def on_message(self, agent_id: str, channel_id: str, text: str, token_count: int) -> None:
        """Let the game in play meter the message."""
        self._playing.world.on_message(
            agent_id=self._playing.seat_of(player_id=agent_id),
            channel_id=channel_id,
            text=text,
            token_count=token_count,
        )

    async def on_message_async(self, event: MessageEvent, context: WorldContext) -> None:
        """Let the game in play post its budget notices."""
        await self._playing.world.on_message_async(
            event=event._replace(agent_id=self._playing.seat_of(player_id=event.agent_id)),
            context=context,
        )
