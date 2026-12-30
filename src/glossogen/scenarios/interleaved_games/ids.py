"""Canonical identifiers for the interleaved_games scenario.

The players hold one agent id each for the whole run. Which seat a player takes
inside a game is in :mod:`game_construction`.
"""

from enum import StrEnum


class Game(StrEnum):
    """The games a run can alternate between."""

    VEYRU = "veyru"
    SPOT_THE_INTERSECTION = "spot_the_intersection"
    ARRANGE_THE_BOARD = "arrange_the_board"


GAME_TITLES: dict[Game, str] = {
    Game.VEYRU: "Veyru",
    Game.SPOT_THE_INTERSECTION: "Spot the Intersection",
    Game.ARRANGE_THE_BOARD: "Arrange the Board",
}

TEAM_ID = "solo"
WORLD_DISPLAY_NAME = "Game"

PLAYER_1_ID = "player_1"
PLAYER_2_ID = "player_2"
PLAYER_1_ROLE = "Player 1"
PLAYER_2_ROLE = "Player 2"

# Every game uses these channel ids, so a game's notices reach the shared link.
LINK_CHANNEL_ID = "link"
POSTMORTEM_CHANNEL_ID = "postmortem"
LINK_DISPLAY_NAME = "link"
POSTMORTEM_DISPLAY_NAME = "team discussion"

PLAYER_SYSTEM_TEMPLATE = "player_system.jinja"
ROUND_INJECTION_TEMPLATE = "round_injection.jinja"
POSTMORTEM_INJECTION_TEMPLATE = "postmortem_injection.jinja"
DESCRIPTION_TEMPLATE = "description.jinja"
