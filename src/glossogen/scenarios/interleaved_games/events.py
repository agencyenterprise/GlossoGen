"""The scenario's own event: which game a round plays.

The games log their own events too, under the run's round numbers and player ids.
"""

from typing import Literal

from glossogen.models.event_base import EventBase
from glossogen.scenarios.interleaved_games.ids import Game


class InterleavedRoundStarted(EventBase):
    """A round began: the game it plays, and that game's own count of its rounds."""

    event_type: Literal["interleaved_round_started"] = "interleaved_round_started"
    game: Game
    game_round_number: int
