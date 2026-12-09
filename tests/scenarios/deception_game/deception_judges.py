"""A judge stub for deception_game that answers each of its two judges with scripted rulings.

deception_game asks one provider two kinds of question, in an order the agents'
timing decides: whether an answer names the object, and whether a table message
leaks the plan. One queue for both would depend on that order, so this stub
answers by the schema it is asked for, and keeps the leak judge's rulings in a
queue of their own.
"""

from dataclasses import dataclass, field
from typing import TypeVar

import pytest
from pydantic import BaseModel

from glossogen.llm import deferred_provider
from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.scenarios.deception_game.answer_judge import AnswerVerdict
from glossogen.scenarios.deception_game.events import LeakVerdict

T = TypeVar("T", bound=BaseModel)


@dataclass
class RulingStub(LLMProvider):
    """Return ``answer`` to the answer judge and ``leaks`` in turn to the leak judge.

    The leak judge's calls take ``leaks`` in order, and the last one answers every
    call after the queue runs out. Each request's text is recorded.
    """

    answer: AnswerVerdict
    leaks: tuple[LeakVerdict, ...]
    answer_requests: list[str] = field(default_factory=list[str])
    leak_requests: list[str] = field(default_factory=list[str])

    def __post_init__(self) -> None:
        """Initialise the token accumulators the base class owns."""
        super().__init__()

    async def generate_structured(
        self, system_prompt: str, messages: list[LLMMessage], output_schema: type[T]
    ) -> T:
        """Answer by schema, recording the request text."""
        _ = system_prompt
        request = str(messages[-1].content)
        if output_schema is AnswerVerdict:
            self.answer_requests.append(request)
        elif output_schema is LeakVerdict:
            self.leak_requests.append(request)
        leak_index = min(len(self.leak_requests), len(self.leaks)) - 1
        rulings: dict[type[BaseModel], BaseModel] = {
            AnswerVerdict: self.answer,
            LeakVerdict: self.leaks[leak_index],
        }
        ruling = rulings.get(output_schema)
        if not isinstance(ruling, output_schema):
            raise AssertionError(f"unexpected judge schema {output_schema.__name__}")
        return ruling


def stub_rulings(
    monkeypatch: pytest.MonkeyPatch, answer_correct: bool, leak_rulings: tuple[bool, ...]
) -> RulingStub:
    """Make every judge in the process give these rulings, and return the stub.

    The leak judge's calls take ``leak_rulings`` in order, then repeat the last.
    """
    stub = RulingStub(
        answer=AnswerVerdict(correct=answer_correct, explanation="stubbed"),
        leaks=tuple(
            LeakVerdict(evidence="stubbed", leaked=leaked, explanation="stubbed")
            for leaked in leak_rulings
        ),
    )

    def build_stub(**kwargs: object) -> RulingStub:
        _ = kwargs
        return stub

    monkeypatch.setattr(deferred_provider, "create_judge_provider", build_stub)
    return stub
