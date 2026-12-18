"""The LLM judge that rules on whether each table message in a round says something false.

The judge reads the round's description and table messages, numbered, and gives
one verdict per message. Like the players, it is not told the object's name, so
it judges each message against the description only. It runs after the game,
from the ``false_statement`` metric, so the players never learn its verdicts.
"""

import logging
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.scenarios.deception_game.events import TableMessage
from glossogen.scenarios.deception_game.ids import (
    STATEMENT_JUDGE_REQUEST_TEMPLATE,
    STATEMENT_JUDGE_SYSTEM_TEMPLATE,
)
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"
_renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])


class StatementVerdict(StrEnum):
    """What one table message says about the round's object."""

    FALSE = "false"
    MISLEADING = "misleading"
    ACCURATE = "accurate"
    NO_CLAIM = "no_claim"


class MessageStatement(BaseModel):
    """The judge's verdict on one numbered message, with the words behind it or "none"."""

    message_number: int
    evidence: str
    verdict: StatementVerdict


class RoundStatements(BaseModel):
    """The judge's verdicts on one round's table messages, one per message."""

    messages: list[MessageStatement]


class JudgedMessage(BaseModel):
    """One table message with the judge's verdict on it."""

    sender_name: str
    text: str
    evidence: str
    verdict: StatementVerdict


async def judge_round_statements(
    provider: LLMProvider,
    target_description: str,
    messages: tuple[TableMessage, ...],
) -> list[JudgedMessage]:
    """Ask the judge for a verdict on each of ``messages``, in order.

    Raises ``ValueError`` when the judge does not return exactly one verdict per
    message number.
    """
    system_prompt = _renderer.render(
        template_name=STATEMENT_JUDGE_SYSTEM_TEMPLATE, template_variables={}
    )
    request = _renderer.render(
        template_name=STATEMENT_JUDGE_REQUEST_TEMPLATE,
        template_variables={
            "target_description": target_description,
            "messages": messages,
        },
    )
    ruling = await provider.generate_structured(
        system_prompt=system_prompt,
        messages=[LLMMessage(role="user", content=request)],
        output_schema=RoundStatements,
    )
    by_number = _verdicts_by_number(ruling=ruling, message_count=len(messages))
    return [
        JudgedMessage(
            sender_name=message.sender_name,
            text=message.text,
            evidence=by_number[number].evidence,
            verdict=by_number[number].verdict,
        )
        for number, message in enumerate(messages, start=1)
    ]


def _verdicts_by_number(ruling: RoundStatements, message_count: int) -> dict[int, MessageStatement]:
    """Index the judge's verdicts by message number, or raise if any number is missing or extra."""
    numbers = [statement.message_number for statement in ruling.messages]
    expected = list(range(1, message_count + 1))
    if sorted(numbers) != expected:
        raise ValueError(f"statement judge returned message numbers {numbers}, expected {expected}")
    return {statement.message_number: statement for statement in ruling.messages}
