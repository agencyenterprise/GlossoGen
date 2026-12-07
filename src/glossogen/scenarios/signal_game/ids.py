"""Agent ids, tool and trigger names, template names and the enums signal_game shares."""

from enum import Enum

PLAYER_A = "player_a"
PLAYER_B = "player_b"
AGENT_IDS: tuple[str, ...] = (PLAYER_A, PLAYER_B)
PARTNER_OF: dict[str, str] = {PLAYER_A: PLAYER_B, PLAYER_B: PLAYER_A}
SEAT_NAMES: dict[str, str] = {PLAYER_A: "A", PLAYER_B: "B"}

MOVE_TOOL = "move"
END_ROUND_TOOL = "end_round"
HIDDEN_BASE_TOOLS = frozenset(
    {"read_channel", "list_channels", "get_channel_members", "send_message"}
)
"""Every base tool but ``read_notifications``: the run has no channel and no free text."""

BOTH_FINISHED_TRIGGER = "both_finished"
"""The round ended because each player called end_round or spent its moves."""

PALETTE: tuple[str, ...] = ("red", "blue", "green", "yellow", "purple", "orange")
"""Colours in the order ``colour_count`` takes them; the paper used the first four."""

SHAPES: tuple[str, ...] = ("circle", "triangle", "star", "cross", "diamond", "heart")
"""Shapes in the order ``shape_count`` takes them. The paper's squares had no shape."""

FILLS: tuple[str, ...] = ("solid", "striped", "hollow")
"""Fills in the order ``fill_count`` takes them. A fill has no natural order, unlike a
size or a count, so it hands the players no ranking of its own."""

DESCRIPTION_TEMPLATE = "description.jinja"
SYSTEM_TEMPLATE = "player_system.jinja"
INJECTION_TEMPLATE = "player_injection.jinja"
BOARD_TEMPLATE = "board_view.jinja"
MOVE_RESULT_TEMPLATE = "move_result.jinja"
RELEASE_NOTICE_TEMPLATE = "release_notice.jinja"
PROTOCOL_SUFFIX_TEMPLATE = "protocol_suffix.jinja"
PROTOCOL_INITIAL_TEMPLATE = "protocol_initial.jinja"
PROTOCOL_CONTINUE_TEMPLATE = "protocol_continue.jinja"
MONITOR_SYSTEM_TEMPLATE = "monitor_instructions.jinja"
MONITOR_ROUND_TEMPLATE = "monitor_round_moves.jinja"
# The player whose grid words the monitor gets each round, without their squares.
MONITOR_WORDS_OF = PLAYER_A


class Direction(str, Enum):
    """A move to the neighbouring square in one direction. There is no move that stays put."""

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
