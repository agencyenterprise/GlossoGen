"""The two players, their link and their discussion channel, as engine declarations."""

from glossogen.engine.team_declaration import (
    Debrief,
    DebriefPolicy,
    NoDebrief,
    RoleSpec,
    TaskChannel,
    TeamSpec,
)
from glossogen.scenarios.arrange_the_board.ids import (
    LINK_CHANNEL_ID,
    LINK_DISPLAY_NAME,
    PLAYER_ROLE_NAMES,
    PLAYER_SYSTEM_TEMPLATE,
    POSTMORTEM_CHANNEL_ID,
    POSTMORTEM_DISPLAY_NAME,
    TEAM_ID,
    TOOLS_PLAYER,
)


def arrange_team(holds_discussion: bool) -> TeamSpec:
    """Return the pair of players, with a discussion channel when the run holds one."""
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
                tool_names=TOOLS_PLAYER,
                joins_debrief=True,
                starts_as_member=True,
            )
            for player_id, role_name in PLAYER_ROLE_NAMES.items()
        ),
    )
