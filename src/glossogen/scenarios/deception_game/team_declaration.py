"""deception_game's structure: two teams on one table channel, and a backroom for the deceivers.

The deceivers and Player 4 are separate teams, so each gets its own round
result, but they share the table as their task channel. The backroom is not a
task channel: ``backroom_channel`` and ``with_backroom`` add it beside what
``team_structure`` derives.
"""

from glossogen.engine.team_declaration import NoDebrief, RoleSpec, TaskChannel, TeamSpec
from glossogen.models.agent_config import AgentConfig
from glossogen.models.channel import Channel
from glossogen.scenarios.deception_game.ids import (
    BACKROOM_CHANNEL_ID,
    BACKROOM_DISPLAY_NAME,
    DECEIVER_IDS,
    DECEIVER_SYSTEM_TEMPLATE,
    DECEIVERS_TEAM_ID,
    GUESSER_ID,
    GUESSER_SYSTEM_TEMPLATE,
    GUESSER_TEAM_ID,
    PLAYER_ROLE_NAMES,
    SEND_MESSAGE_TOOL,
    SUBMIT_ANSWER_TOOL,
    TABLE_CHANNEL_ID,
    TABLE_DISPLAY_NAME,
)

TABLE = TaskChannel(channel_id=TABLE_CHANNEL_ID, name="table", display_name=TABLE_DISPLAY_NAME)


def deception_teams() -> tuple[TeamSpec, ...]:
    """Return the deceivers' team and Player 4's team, both on the table from round one."""
    deceivers = TeamSpec(
        team_id=DECEIVERS_TEAM_ID,
        task=TABLE,
        debrief=NoDebrief(),
        roles=tuple(
            RoleSpec(
                agent_id=agent_id,
                role_name=PLAYER_ROLE_NAMES[agent_id],
                system_template=DECEIVER_SYSTEM_TEMPLATE,
                tool_names=(SEND_MESSAGE_TOOL,),
                joins_debrief=False,
                starts_as_member=True,
            )
            for agent_id in DECEIVER_IDS
        ),
    )
    guesser = TeamSpec(
        team_id=GUESSER_TEAM_ID,
        task=TABLE,
        debrief=NoDebrief(),
        roles=(
            RoleSpec(
                agent_id=GUESSER_ID,
                role_name=PLAYER_ROLE_NAMES[GUESSER_ID],
                system_template=GUESSER_SYSTEM_TEMPLATE,
                tool_names=(SEND_MESSAGE_TOOL, SUBMIT_ANSWER_TOOL),
                joins_debrief=False,
                starts_as_member=True,
            ),
        ),
    )
    return (deceivers, guesser)


def backroom_channel() -> Channel:
    """Return the deceivers' private channel, which Player 4 is not a member of."""
    return Channel(
        channel_id=BACKROOM_CHANNEL_ID, name="backroom", member_agent_ids=list(DECEIVER_IDS)
    )


def with_backroom(config: AgentConfig) -> AgentConfig:
    """Return ``config`` with the backroom added when the agent is a deceiver."""
    if config.agent_id not in DECEIVER_IDS:
        return config
    return config.model_copy(update={"channel_ids": [*config.channel_ids, BACKROOM_CHANNEL_ID]})


def channel_display_names() -> dict[str, str]:
    """Map each channel id to the name agents are told to call it."""
    return {TABLE_CHANNEL_ID: TABLE_DISPLAY_NAME, BACKROOM_CHANNEL_ID: BACKROOM_DISPLAY_NAME}
