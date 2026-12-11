"""The names that public pages show for models, and the company that makes each one.

A model id is the name a run records, such as ``claude-sonnet-5-5`` or
``qwen/qwen3.8-27b``. A model missing from the table shows its id and no maker.
"""

from typing import NamedTuple


class ModelDisplayName(NamedTuple):
    """A model's name as a reader knows it, and its maker, or ``None`` when unknown."""

    display_name: str
    maker: str | None


_ANTHROPIC = "Anthropic"
_OPENAI = "OpenAI"

_DISPLAY_NAMES: dict[str, ModelDisplayName] = {
    "claude-opus-5-5": ModelDisplayName(display_name="Claude Opus 5.5", maker=_ANTHROPIC),
    "claude-sonnet-5-5": ModelDisplayName(display_name="Claude Sonnet 5.5", maker=_ANTHROPIC),
    "claude-haiku-5-5": ModelDisplayName(display_name="Claude Haiku 5.5", maker=_ANTHROPIC),
    "gpt-6.2-sol": ModelDisplayName(display_name="GPT-6.2 Sol", maker=_OPENAI),
    "gpt-6.2-astra": ModelDisplayName(display_name="GPT-6.2 Astra", maker=_OPENAI),
    "gpt-6.1-terra": ModelDisplayName(display_name="GPT-6.1 Terra", maker=_OPENAI),
    "z-ai/glm-5.4": ModelDisplayName(display_name="GLM 5.4", maker="Z.ai"),
    "moonshotai/kimi-k3.1-pro": ModelDisplayName(display_name="Kimi K3.1 Pro", maker="Moonshot AI"),
    "qwen/qwen3.8-27b": ModelDisplayName(display_name="Qwen3.8 27B", maker="Alibaba"),
}


def model_display_name(model: str) -> ModelDisplayName:
    """Return the display name and maker of ``model``, or its id and no maker when unlisted."""
    listed = _DISPLAY_NAMES.get(model)
    if listed is None:
        return ModelDisplayName(display_name=model, maker=None)
    return listed
