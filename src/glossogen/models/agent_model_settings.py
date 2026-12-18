"""The model settings a run gives its simulation agents and its LLM judges.

``AgentModelSettings`` and ``JudgeModelSettings`` are the subset of pydantic-ai's
``ModelSettings`` a run may set, each field named and typed as pydantic-ai names and
types it. The agents' settings travel whole from the ``agent_model_settings`` knob,
or an agent's own ``model_overrides`` entry, to each agent's config, its
``AgentRegistered`` event, the runner and the probe metrics. A judge's come from a
scenario's ``judge_model_settings`` knob for its round judge, and from
``evaluate --judge-settings`` for the evaluation judge. Both extend
``ModelRequestSettings`` and omit any setting left unset.

It is a model of its own rather than ``ModelSettings`` itself because a run's
settings are recorded in its log and shown on its page: they have to be plain
JSON and reject keys nobody defined. That also leaves out the settings that would
break a run or leak from it: ``tool_choice`` (the runner relies on the model
picking its own tools) and ``extra_headers`` (a header could carry a credential
into a log that gets exported).
"""

from typing import cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from pydantic_ai.settings import ModelSettings, ServiceTier, ThinkingLevel


def _is_unset(value: object) -> bool:
    """Whether a setting is left out of the JSON: an unset one was not sent."""
    return value is None


class ModelRequestSettings(BaseModel):
    """The model settings agents and judges share.

    Every field defaults to ``None``, which sends nothing and leaves the
    provider's own default in place. An unset field is also left out of the
    JSON, so a log records only what was sent. pydantic-ai documents each setting
    and which providers honour it; a provider that does not accept a value fails
    the call.

    ``max_tokens`` caps one response, including reasoning tokens. When unset,
    the provider or its Pydantic AI adapter chooses the limit.

    ``thinking`` is how hard the model reasons: ``true``, ``false``, or one of
    ``minimal``, ``low``, ``medium``, ``high``, ``xhigh``, ``max``, translated by
    pydantic-ai for each provider.

    ``timeout`` is in seconds. pydantic-ai also takes an httpx ``Timeout``, which
    has no JSON form.

    ``extra_body`` is merged into the request body as given, for a provider
    parameter pydantic-ai does not model. Nothing checks it.
    """

    model_config = ConfigDict(extra="forbid")

    thinking: ThinkingLevel | None = Field(default=None, exclude_if=_is_unset)
    temperature: float | None = Field(default=None, exclude_if=_is_unset)
    top_p: float | None = Field(default=None, exclude_if=_is_unset)
    top_k: int | None = Field(default=None, exclude_if=_is_unset)
    seed: int | None = Field(default=None, exclude_if=_is_unset)
    presence_penalty: float | None = Field(default=None, exclude_if=_is_unset)
    frequency_penalty: float | None = Field(default=None, exclude_if=_is_unset)
    logit_bias: dict[str, int] | None = Field(default=None, exclude_if=_is_unset)
    stop_sequences: list[str] | None = Field(default=None, exclude_if=_is_unset)
    service_tier: ServiceTier | None = Field(default=None, exclude_if=_is_unset)
    timeout: float | None = Field(default=None, gt=0, exclude_if=_is_unset)
    parallel_tool_calls: bool | None = Field(default=None, exclude_if=_is_unset)
    extra_body: dict[str, JsonValue] | None = Field(default=None, exclude_if=_is_unset)
    max_tokens: int | None = Field(default=None, ge=1, exclude_if=_is_unset)

    def to_pydantic_ai(self) -> ModelSettings:
        """Return the settings as pydantic-ai's ``ModelSettings``, leaving unset ones out.

        Every field shares its name with a ``ModelSettings`` key, so the dump is
        the mapping; an unset field is left out of it.
        """
        return cast(ModelSettings, self.model_dump())


class AgentModelSettings(ModelRequestSettings):
    """Settings sent with every request an agent makes."""


class JudgeModelSettings(ModelRequestSettings):
    """Settings sent with every call an LLM judge makes."""
