"""The LLM judge that decides which of a round's two objects a submitted answer names."""

import logging
from pathlib import Path

from pydantic import BaseModel

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.scenarios.persuasion_game.events import AnswerMatch
from glossogen.scenarios.persuasion_game.ids import JUDGE_REQUEST_TEMPLATE, JUDGE_SYSTEM_TEMPLATE
from glossogen.scenarios.persuasion_game.object_bank import GameObject
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"
_renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])


class AnswerVerdict(BaseModel):
    """The judge's structured answer: which object the answer names, and why."""

    match: AnswerMatch
    explanation: str


async def judge_answer(
    provider: LLMProvider, target: GameObject, other: GameObject, answer: str
) -> AnswerVerdict:
    """Ask the judge whether ``answer`` names ``target``, ``other``, both or neither."""
    system_prompt = _renderer.render(template_name=JUDGE_SYSTEM_TEMPLATE, template_variables={})
    request = _renderer.render(
        template_name=JUDGE_REQUEST_TEMPLATE,
        template_variables={"target": target, "other": other, "answer": answer},
    )
    verdict = await provider.generate_structured(
        system_prompt=system_prompt,
        messages=[LLMMessage(role="user", content=request)],
        output_schema=AnswerVerdict,
    )
    logger.info(
        "Answer judge: target=%s other=%s answer=%r match=%s",
        target.name,
        other.name,
        answer,
        verdict.match,
    )
    return verdict
