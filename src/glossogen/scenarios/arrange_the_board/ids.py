"""Canonical identifiers for the arrange_the_board scenario."""

TEAM_ID = "solo"

PLAYER_1_ID = "player_1"
PLAYER_2_ID = "player_2"
PLAYER_ROLE_NAMES = {PLAYER_1_ID: "Player 1", PLAYER_2_ID: "Player 2"}
PARTNER_OF = {PLAYER_1_ID: PLAYER_2_ID, PLAYER_2_ID: PLAYER_1_ID}

LINK_CHANNEL_ID = "link"
POSTMORTEM_CHANNEL_ID = "postmortem"
LINK_DISPLAY_NAME = "link"
POSTMORTEM_DISPLAY_NAME = "team discussion"

SEND_MESSAGE_TOOL = "send_message"
MOVE_OBJECT_TOOL = "move_object"
TOOLS_PLAYER = (SEND_MESSAGE_TOOL, MOVE_OBJECT_TOOL)

PLAYER_SYSTEM_TEMPLATE = "player_system.jinja"
PLAYER_INJECTION_TEMPLATE = "player_injection.jinja"
POSTMORTEM_INJECTION_TEMPLATE = "postmortem_injection.jinja"
DESCRIPTION_TEMPLATE = "description.jinja"

# The early round-end trigger, once both players have made every move.
ALL_MOVES_MADE_TRIGGER = "all_moves_made"
