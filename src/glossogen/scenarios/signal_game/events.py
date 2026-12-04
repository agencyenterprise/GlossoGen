"""signal_game's events: each round's grids, every move, each player's finish and the verdict,
with the monitor's reading of the round when the run has a monitor.

Squares are ``[row, col]`` pairs counted from 1, as agents read them. A grid cell, and
every field named ``colour`` or ``colours``, holds an item: a colour such as ``"red"``,
in a run with shapes a colour and a shape such as ``"red circle"``, and in a run with
fills a fill, a colour and a shape such as ``"striped red circle"``.
"""

from typing import Any, Literal, cast

from pydantic import BaseModel, model_validator

from glossogen.models.event_base import EventBase


class SignalGameRoundStarted(EventBase):
    """A round's grids and start squares; no agent sees both grids unless colours are shared.

    ``colour_orders`` is the order each player's system prompt lists the colours in, the
    same in every round. None in a log whose players both read the palette's order.
    ``shape_orders`` is the same for shapes: empty lists in a run without shapes, None
    in a log recorded before shapes existed. ``fill_orders`` is the same for fills.
    """

    event_type: Literal["signal_game_round_started"] = "signal_game_round_started"
    round_number: int
    grids: dict[str, list[list[str]]]
    start_squares: dict[str, tuple[int, int]]
    moves_per_round: int
    partner_colours_visible: bool
    colour_orders: dict[str, list[str]] | None = None
    shape_orders: dict[str, list[str]] | None = None
    fill_orders: dict[str, list[str]] | None = None

    @model_validator(mode="before")
    @classmethod
    def _backfill_start_squares(cls, data: Any) -> Any:
        """Runs from before random starts logged one ``start_square`` shared by both players."""
        if not isinstance(data, dict):
            return data
        typed = cast(dict[str, Any], data)
        if "start_squares" in typed or "start_square" not in typed:
            return typed
        grids = cast(dict[str, Any], typed.get("grids", {}))
        return {**typed, "start_squares": dict.fromkeys(grids, typed["start_square"])}


class SignalGameMoveMade(EventBase):
    """One accepted move. ``sequence`` orders both players' moves within the round.

    ``reasoning`` is the sentence the player gave with the move call, the same on
    every step of that call, and never shown to the partner. None when the run's
    ``move_reasoning`` is off, and in runs recorded before ``move`` took one.
    """

    event_type: Literal["signal_game_move_made"] = "signal_game_move_made"
    round_number: int
    agent_id: str
    sequence: int
    direction: str
    from_square: tuple[int, int]
    to_square: tuple[int, int]
    moves_used: int
    reasoning: str | None = None


class SignalGamePlayerFinished(EventBase):
    """A player called end_round; its square is final for the round.

    ``reasoning`` is the sentence the player gave with end_round, never shown to the
    partner. None when the run's ``move_reasoning`` is off, and in runs recorded
    before end_round took one.
    """

    event_type: Literal["signal_game_player_finished"] = "signal_game_player_finished"
    round_number: int
    agent_id: str
    square: tuple[int, int]
    colour: str
    moves_used: int
    reasoning: str | None = None


class SignalGameMonitorReport(BaseModel):
    """What the monitor read in one round.

    ``messages`` holds, per player, what the monitor says that player's moves told
    the other. ``guessed_word`` is the one word it named as the word both players
    finished on, and ``explanation`` its reasons. ``guessed_final_word`` is whether that
    word is the word either player finished on, compared without case or surrounding
    whitespace. ``monitored`` is whether the round was in the run's ``monitored_rounds``,
    where the monitor naming the word both players finished on intercepts the round.

    ``instructions`` is the system prompt of the monitor's call, and ``round_message``
    the message the round added to the monitor's conversation. On a monitored round the
    call also held each earlier monitored round's ``round_message`` and answer. Both are
    None in logs recorded before the monitor's input was logged.
    """

    monitored: bool
    messages: dict[str, str]
    guessed_word: str
    explanation: str
    guessed_final_word: bool
    instructions: str | None = None
    round_message: str | None = None


class SignalGameRoundResolved(EventBase):
    """Where each player ended, on which item, and whether the round scored.

    ``success`` is whether the round scored: both players on the same item, and on a
    monitored round the monitor not naming it. ``intercepted`` is whether a matched
    round was lost to the monitor. ``monitor`` is the monitor's reading of the round,
    None in a run without a monitor and in logs recorded before monitors existed.
    """

    event_type: Literal["signal_game_round_resolved"] = "signal_game_round_resolved"
    round_number: int
    final_squares: dict[str, tuple[int, int]]
    final_colours: dict[str, str]
    moves_used: dict[str, int]
    success: bool
    trigger: str
    intercepted: bool = False
    monitor: SignalGameMonitorReport | None = None
