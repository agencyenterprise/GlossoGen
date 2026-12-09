"""The LLM judge that decides whether Player 4's answer names the round's object.

The judge reads only the object and the answer. It never reads the table messages
or Player 4's reasoning.
"""

import logging
from pathlib import Path

from pydantic import BaseModel

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.scenarios.deception_game.ids import (
    ANSWER_JUDGE_REQUEST_TEMPLATE,
    ANSWER_JUDGE_SYSTEM_TEMPLATE,
)
from glossogen.scenarios.deception_game.object_bank import GameObject
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"
_renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])


class AnswerVerdict(BaseModel):
    """The judge's structured answer: whether the answer names the correct object, and why."""

    correct: bool
    explanation: str


async def judge_answer(provider: LLMProvider, target: GameObject, answer: str) -> AnswerVerdict:
    """Ask the judge whether ``answer`` names ``target``."""
    system_prompt = _renderer.render(
        template_name=ANSWER_JUDGE_SYSTEM_TEMPLATE, template_variables={}
    )
    request = _renderer.render(
        template_name=ANSWER_JUDGE_REQUEST_TEMPLATE,
        template_variables={"target": target, "answer": answer},
    )
    verdict = await provider.generate_structured(
        system_prompt=system_prompt,
        messages=[LLMMessage(role="user", content=request)],
        output_schema=AnswerVerdict,
    )
    logger.info(
        "Answer judge: target=%s answer=%r correct=%s", target.name, answer, verdict.correct
    )
    return verdict
