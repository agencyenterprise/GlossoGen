"""A history step that drops the thinking an agent wrote in rounds before the current one.

The runner adds it to an agent's history steps when the run's
``drop_earlier_round_thinking`` knob is on. Each response is assigned the round
the game was in when the step first saw it, and that round never changes. Before
each model request, every response assigned to an earlier round goes out without
its thinking parts. The other parts and their order stay as they are. The set of
responses that lose their thinking changes only when the round does, so within a
round each request's history extends the one before it.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import NamedTuple

from pydantic_ai.messages import ModelMessage, ModelResponse

from glossogen.run_replay.transferred_history import parts_without_thinking


class _ResponseKey(NamedTuple):
    """Identifies one response across the history lists of successive requests."""

    timestamp: datetime
    provider_response_id: str | None


class EarlierRoundThinkingDropper:
    """Removes thinking from the responses of rounds before the current one.

    ``current_round`` returns the round the game is in. A response with nothing
    but thinking keeps it, so the history still alternates between requests and
    responses.
    """

    def __init__(self, current_round: Callable[[], int]) -> None:
        self._current_round = current_round
        self._round_by_response: dict[_ResponseKey, int] = {}

    def __call__(self, messages: list[ModelMessage]) -> list[ModelMessage]:
        """Return ``messages`` with earlier rounds' thinking removed."""
        round_now = self._current_round()
        kept: list[ModelMessage] = []
        for message in messages:
            if not isinstance(message, ModelResponse):
                kept.append(message)
                continue
            key = _ResponseKey(
                timestamp=message.timestamp,
                provider_response_id=message.provider_response_id,
            )
            response_round = self._round_by_response.setdefault(key, round_now)
            kept.append(
                _response_for_round(
                    response=message, response_round=response_round, round_now=round_now
                )
            )
        return kept


def _response_for_round(
    response: ModelResponse, response_round: int, round_now: int
) -> ModelResponse:
    """``response`` without its thinking when it belongs to an earlier round."""
    if response_round >= round_now:
        return response
    parts = parts_without_thinking(response=response)
    if not parts or len(parts) == len(response.parts):
        return response
    return replace(response, parts=parts)
