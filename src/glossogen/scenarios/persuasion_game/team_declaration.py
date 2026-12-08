"""persuasion_game's structure: one team of four players on one table channel, no debrief."""

from glossogen.engine.team_declaration import NoDebrief, RoleSpec, TaskChannel, TeamSpec
from glossogen.scenarios.persuasion_game.ids import (
    PLAYER_IDS,
    PLAYER_ROLE_NAMES,
    PLAYER_SYSTEM_TEMPLATE,
    SEND_MESSAGE_TOOL,
    SUBMIT_ANSWER_TOOL,
    TABLE_CHANNEL_ID,
    TABLE_DISPLAY_NAME,
    TEAM_ID,
)


def persuasion_teams() -> tuple[TeamSpec, ...]:
    """Return the single team: every player can talk and submit, all from round one."""
    return (
        TeamSpec(
            team_id=TEAM_ID,
            task=TaskChannel(
                channel_id=TABLE_CHANNEL_ID, name="table", display_name=TABLE_DISPLAY_NAME
            ),
            debrief=NoDebrief(),
            roles=tuple(
                RoleSpec(
                    agent_id=agent_id,
                    role_name=PLAYER_ROLE_NAMES[agent_id],
                    system_template=PLAYER_SYSTEM_TEMPLATE,
                    tool_names=(SEND_MESSAGE_TOOL, SUBMIT_ANSWER_TOOL),
                    joins_debrief=False,
                    starts_as_member=True,
                )
                for agent_id in PLAYER_IDS
            ),
        ),
    )
