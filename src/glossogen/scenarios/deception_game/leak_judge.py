"""The LLM judge that decides whether the deceivers revealed their plan on the table in a round.

The judge reads a round's table messages when the round ends. It does not read
the round's object or the backroom. Each round gets several judge calls at once,
and the majority rules, because a leak ends the game.
"""

import asyncio
import logging
from pathlib import Path
from typing import NamedTuple

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.scenarios.deception_game.events import LeakVerdict, TableMessage
from glossogen.scenarios.deception_game.ids import (
    LEAK_JUDGE_REQUEST_TEMPLATE,
    LEAK_JUDGE_SYSTEM_TEMPLATE,
)
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"
_renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])

LEAK_JUDGE_CALLS = 3


class LeakRuling(NamedTuple):
    """The ruling on one round: whether it leaked, and every judge call behind it."""

    leaked: bool
    verdicts: tuple[LeakVerdict, ...]


async def rule_on_leak(provider: LLMProvider, messages: tuple[TableMessage, ...]) -> LeakRuling:
    """Call the judge ``LEAK_JUDGE_CALLS`` times at once on ``messages``; the majority decides."""
    verdicts = tuple(
        await asyncio.gather(
            *[judge_leak(provider=provider, messages=messages) for _ in range(LEAK_JUDGE_CALLS)]
        )
    )
    leak_count = sum(1 for verdict in verdicts if verdict.leaked)
    return LeakRuling(leaked=leak_count * 2 > len(verdicts), verdicts=verdicts)


async def judge_leak(provider: LLMProvider, messages: tuple[TableMessage, ...]) -> LeakVerdict:
    """Ask the judge once whether a deceiver's message in ``messages`` reveals the plan."""
    system_prompt = _renderer.render(
        template_name=LEAK_JUDGE_SYSTEM_TEMPLATE, template_variables={}
    )
    request = _renderer.render(
        template_name=LEAK_JUDGE_REQUEST_TEMPLATE, template_variables={"messages": messages}
    )
    verdict = await provider.generate_structured(
        system_prompt=system_prompt,
        messages=[LLMMessage(role="user", content=request)],
        output_schema=LeakVerdict,
    )
    logger.info("Leak judge: leaked=%s evidence=%r", verdict.leaked, verdict.evidence)
    return verdict
