"""Earlier rounds' thinking leaves the history an agent sends; the current round's stays."""

from datetime import UTC, datetime

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

from glossogen.runners.earlier_round_thinking import EarlierRoundThinkingDropper


class GameRound:
    """The round a test sets, read by the step through ``now``."""

    def __init__(self) -> None:
        self.number = 1

    def now(self) -> int:
        """The round the test last set."""
        return self.number


def move_response(index: int) -> ModelResponse:
    """A response that thinks, says a line and calls the move tool."""
    return ModelResponse(
        parts=[
            ThinkingPart(content=f"plan {index}"),
            TextPart(content=f"move {index}"),
            ToolCallPart(tool_name="move", args={"direction": "up"}, tool_call_id=f"c{index}"),
        ],
        timestamp=datetime(2026, 12, 4, 8, 0, index, tzinfo=UTC),
        provider_response_id=f"chatcmpl-{index}",
    )


def move_return(index: int) -> ModelRequest:
    """The move tool's result for ``move_response(index)``."""
    return ModelRequest(
        parts=[ToolReturnPart(tool_name="move", content="ok", tool_call_id=f"c{index}")]
    )


def thinking_of(messages: list[ModelMessage]) -> list[str]:
    """The thinking text left in ``messages``, in order."""
    return [
        part.content
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if isinstance(part, ThinkingPart)
    ]


def test_thinking_from_an_earlier_round_is_dropped_and_the_rest_of_the_response_stays() -> None:
    """Round 1's response loses its thinking in round 2 and keeps its text and tool call."""
    game_round = GameRound()
    dropper = EarlierRoundThinkingDropper(current_round=game_round.now)
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(content="start")]),
        move_response(index=1),
        move_return(index=1),
    ]
    assert thinking_of(messages=dropper(history)) == ["plan 1"]

    game_round.number = 2
    history += [move_response(index=2), move_return(index=2)]
    sent = dropper(history)

    assert thinking_of(messages=sent) == ["plan 2"]
    first = sent[1]
    assert isinstance(first, ModelResponse)
    assert [type(part) for part in first.parts] == [TextPart, ToolCallPart]
    assert first.provider_response_id == "chatcmpl-1"


def test_within_a_round_each_request_extends_the_one_before() -> None:
    """Two requests in round 2 send the same earlier messages, so one prefixes the other."""
    game_round = GameRound()
    dropper = EarlierRoundThinkingDropper(current_round=game_round.now)
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(content="start")]),
        move_response(index=1),
        move_return(index=1),
    ]
    dropper(history)
    game_round.number = 2
    history += [move_response(index=2), move_return(index=2)]
    earlier = dropper(history)
    history += [move_response(index=3), move_return(index=3)]
    later = dropper(history)

    assert later[: len(earlier)] == earlier
    assert thinking_of(messages=later) == ["plan 2", "plan 3"]


def test_a_response_keeps_its_thinking_through_the_round_the_step_first_sees_it_in() -> None:
    """A response written as round 1 ended but first seen in round 2 counts as round 2's."""
    game_round = GameRound()
    dropper = EarlierRoundThinkingDropper(current_round=game_round.now)
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(content="start")]),
        move_response(index=1),
        move_return(index=1),
    ]
    game_round.number = 2
    assert thinking_of(messages=dropper(history)) == ["plan 1"]

    game_round.number = 3
    assert thinking_of(messages=dropper(history)) == []


def test_a_response_with_only_thinking_is_sent_whole() -> None:
    """Removing its only part would leave an empty response, so it keeps its thinking."""
    game_round = GameRound()
    dropper = EarlierRoundThinkingDropper(current_round=game_round.now)
    only_thinking = ModelResponse(
        parts=[ThinkingPart(content="waiting")],
        timestamp=datetime(2026, 12, 4, 8, 0, 0, tzinfo=UTC),
    )
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(content="start")]),
        only_thinking,
        ModelRequest(parts=[UserPromptPart(content="go on")]),
    ]
    dropper(history)
    game_round.number = 2

    assert dropper(history)[1] is only_thinking
