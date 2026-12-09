"""Identifier constants for persuasion_game: agents, channel, tools, templates and triggers."""

PLAYER_IDS: tuple[str, ...] = ("player_1", "player_2", "player_3", "player_4")
PLAYER_ROLE_NAMES: dict[str, str] = {
    "player_1": "Player 1",
    "player_2": "Player 2",
    "player_3": "Player 3",
    "player_4": "Player 4",
}
RANDOM_ODD_SEAT = "random"
ROTATING_SUBMITTER = "rotating"

TEAM_ID = "table"
TABLE_CHANNEL_ID = "table"
TABLE_DISPLAY_NAME = "table"

SEND_MESSAGE_TOOL = "send_message"
SUBMIT_ANSWER_TOOL = "submit_answer"

PLAYER_SYSTEM_TEMPLATE = "player_system.jinja"
PLAYER_INJECTION_TEMPLATE = "player_injection.jinja"
DESCRIPTION_TEMPLATE = "description.jinja"
JUDGE_SYSTEM_TEMPLATE = "answer_judge_system.jinja"
JUDGE_REQUEST_TEMPLATE = "answer_judge_request.jinja"

ANSWER_JUDGED_TRIGGER = "answer_judged"
