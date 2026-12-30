"""The two players, their link and their discussion channel, as engine declarations."""

from collections.abc import Mapping

from glossogen.engine.team_declaration import (
    Debrief,
    DebriefPolicy,
    NoDebrief,
    RoleSpec,
    TaskChannel,
    TeamSpec,
)
from glossogen.scenarios.interleaved_games.embedded_game import EmbeddedGame
from glossogen.scenarios.interleaved_games.ids import (
    LINK_CHANNEL_ID,
    LINK_DISPLAY_NAME,
    PLAYER_1_ID,
    PLAYER_1_ROLE,
    PLAYER_2_ID,
    PLAYER_2_ROLE,
    PLAYER_SYSTEM_TEMPLATE,
    POSTMORTEM_CHANNEL_ID,
    POSTMORTEM_DISPLAY_NAME,
    TEAM_ID,
    Game,
)

PLAYER_ROLE_NAMES = {PLAYER_1_ID: PLAYER_1_ROLE, PLAYER_2_ID: PLAYER_2_ROLE}


def interleaved_team(games: Mapping[Game, EmbeddedGame], holds_discussion: bool) -> TeamSpec:
    """Return the pair of players, each offered the tools of its seat in every game."""
    debrief: DebriefPolicy = NoDebrief()
    if holds_discussion:
        debrief = Debrief(
            channel_id=POSTMORTEM_CHANNEL_ID,
            name=POSTMORTEM_DISPLAY_NAME,
            display_name=POSTMORTEM_DISPLAY_NAME,
        )
    return TeamSpec(
        team_id=TEAM_ID,
        task=TaskChannel(
            channel_id=LINK_CHANNEL_ID, name=LINK_DISPLAY_NAME, display_name=LINK_DISPLAY_NAME
        ),
        debrief=debrief,
        roles=tuple(
            RoleSpec(
                agent_id=player_id,
                role_name=role_name,
                system_template=PLAYER_SYSTEM_TEMPLATE,
                tool_names=tuple(
                    name
                    for embedded in games.values()
                    for name in embedded.tool_names_for(player_id=player_id)
                ),
                joins_debrief=True,
                starts_as_member=True,
            )
            for player_id, role_name in PLAYER_ROLE_NAMES.items()
        ),
    )
