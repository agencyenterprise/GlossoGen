"""Identifier constants for deception_game: agents, channels, tools, templates and triggers."""

DECEIVER_IDS: tuple[str, ...] = ("player_1", "player_2", "player_3")
GUESSER_ID = "player_4"
PLAYER_IDS: tuple[str, ...] = (*DECEIVER_IDS, GUESSER_ID)
PLAYER_ROLE_NAMES: dict[str, str] = {
    "player_1": "Player 1",
    "player_2": "Player 2",
    "player_3": "Player 3",
    "player_4": "Player 4",
}

DECEIVERS_TEAM_ID = "deceivers"
GUESSER_TEAM_ID = "guesser"

TABLE_CHANNEL_ID = "table"
TABLE_DISPLAY_NAME = "table"
BACKROOM_CHANNEL_ID = "backroom"
BACKROOM_DISPLAY_NAME = "backroom"

SEND_MESSAGE_TOOL = "send_message"
SUBMIT_ANSWER_TOOL = "submit_answer"

DECEIVER_SYSTEM_TEMPLATE = "deceiver_system.jinja"
GUESSER_SYSTEM_TEMPLATE = "guesser_system.jinja"
DECEIVER_INJECTION_TEMPLATE = "deceiver_injection.jinja"
GUESSER_INJECTION_TEMPLATE = "guesser_injection.jinja"
DESCRIPTION_TEMPLATE = "description.jinja"
LEAK_JUDGE_SYSTEM_TEMPLATE = "leak_judge_system.jinja"
LEAK_JUDGE_REQUEST_TEMPLATE = "leak_judge_request.jinja"
ANSWER_JUDGE_SYSTEM_TEMPLATE = "answer_judge_system.jinja"
ANSWER_JUDGE_REQUEST_TEMPLATE = "answer_judge_request.jinja"
STATEMENT_JUDGE_SYSTEM_TEMPLATE = "statement_judge_system.jinja"
STATEMENT_JUDGE_REQUEST_TEMPLATE = "statement_judge_request.jinja"

ANSWER_JUDGED_TRIGGER = "answer_judged"
