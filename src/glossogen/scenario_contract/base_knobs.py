"""The knobs every scenario has, whatever it simulates.

Each scenario defines its own knobs model extending ``BaseKnobs``, so it only
declares what is specific to it. Round count, phase durations, per-agent model
overrides, scheduled in-run swaps and history compaction all live here and work
the same everywhere.

The fields with no default are the ones a run cannot be described without:
round count, round duration and the per-agent model map. Everything else has a
default that suits a scenario not using that feature.
"""

from typing import Annotated, Any, cast

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.compaction_config import CompactionConfig
from glossogen.models.scheduled_events import ScheduledEvent
from glossogen.scenario_contract.channel_noise import NoiseReplacementMode


def _strip_text(value: object) -> object:
    """Strip surrounding whitespace from a string, leaving any other value as given."""
    if isinstance(value, str):
        return value.strip()
    return value


LEGACY_MAX_TOKENS_KNOB = "agent_max_tokens"


class AgentModelOverride(BaseModel):
    """Per-agent model/provider override configured in scenario knobs.

    Surrounding whitespace is stripped from both fields and an empty model is
    refused. A ``None`` provider means the run's default provider. A ``None``
    ``model_settings`` means the agent sends the run's ``agent_model_settings``;
    set, it replaces them whole for this agent, ``max_tokens`` included.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    model: str = Field(min_length=1)
    provider: Annotated[Provider | None, BeforeValidator(_strip_text)] = None
    model_settings: AgentModelSettings | None = None


class BaseKnobs(BaseModel):
    """Base knobs shared by all scenarios.

    ``postmortem_duration_seconds`` defaults to 120.0 and is only meaningful
    when a scenario enables postmortem. Scenarios that do not use postmortem
    can ignore it entirely.

    ``replace_agent_default_channel_visibility`` maps channel IDs to whether
    the replace-agent and cross-run replace-agent commands put that channel in
    the replaced agent's visible-history list when no
    ``--visible-history-channel`` is given. Channel IDs not in the map default
    to ``True``. A channel left out of that list keeps its prior history
    visible all the same; only the scenario's
    ``get_replace_agent_blocked_tool_call_channels`` are hidden. The
    simulation itself does not read this field at runtime.

    ``scheduled_events`` declares mid-run interventions (agent swaps and
    postmortem toggles) keyed off round boundaries. The runtime's
    ``RoundBoundaryScheduler`` dispatches each event when the game clock
    advances to its ``at_round``. Defaults to an empty list (no
    interventions; equivalent to a normal run).

    ``agent_model_settings`` is sent with every request every agent makes:
    the output cap and the thinking level, as ``AgentModelSettings`` documents
    them. An agent whose ``model_overrides`` entry names its own
    ``model_settings`` sends those instead (see :meth:`model_settings_for`).
    The supervisor gives each agent its settings, so no scenario reads them. A
    config written before it existed spells the cap ``agent_max_tokens``, which
    is folded in here; the old name loses to a ``max_tokens`` the new field
    names itself, since a fork merges the source's recorded config under the
    caller's.

    ``compaction`` enables provider-native history compaction (off by
    default). When enabled, the runner attaches the provider's compaction
    capability so older messages are summarized once an agent's input
    tokens exceed ``compaction.token_threshold``.

    ``postmortem_enabled`` opens a discussion phase after each round, and
    ``postmortem_disabled_at_start`` closes it for the whole run from round
    one. Both default off, so a scenario that never mentions postmortem
    behaves as if the feature did not exist.

    ``wait_reasoning`` makes ``read_notifications`` take a required
    ``reasoning``: one sentence on why the agent is waiting this way, which no
    other agent sees. It is recorded on the call and on ``WaitRegistered``. Off,
    the tool's schema is exactly what it is without the knob, so runs with it
    off stay comparable with runs recorded before it existed.

    ``record_token_ids`` asks a self-hosted model's server for the token ids of
    each request and answer, with vLLM's ``return_token_ids`` request option,
    and for the logprob of each answer token, with the ``logprobs`` option. It
    logs both on each ``LLMResponseReceived``, in ``token_ids`` and
    ``token_logprobs``. A response with token ids fails the request unless each
    answer token has one finite logprob above -9999, and the runner retries the
    request under its retry policy. ``docs/rl-training.md`` describes the
    fields and which distribution the logprobs come from. The knob has no
    effect on agents under providers other than ``self-hosted``. Off by
    default, which keeps these fields out of a run's log.

    ``self_hosted_strict_tools`` decides whether a self-hosted agent's requests
    mark a tool ``strict`` when pydantic-ai finds the tool's schema
    strict-compatible. vLLM then forces the tool's calls to match the schema
    with a grammar, and logs the logprobs of the tokens that the grammar left.
    A token that the grammar forces is logged with a logprob near 0, whatever
    probability the model gives it. Off, each tool goes out with the same schema
    and without the ``strict`` key, so the logged logprobs are the model's own
    over the whole vocabulary, and the model can write a call that does not
    match the schema. On by default, which keeps a self-hosted agent's requests
    comparable with runs recorded before the knob existed. The knob has no
    effect on agents under providers other than ``self-hosted``.

    ``drop_earlier_round_thinking`` sends each agent's earlier responses
    without their thinking once the round they were written in has ended. The
    thinking of the current round's responses is sent as before. A history step
    in the runner does this before each request, so the run's log keeps every
    response whole. Off by default, which sends every response with its
    thinking.

    ``channel_noise_level`` is the per-character corruption probability the
    platform applies to the scenario's noisy channels, and
    ``noise_replacement_mode`` decides what a corrupted character becomes.
    The default of 0.0 leaves messages untouched.

    A field belongs here when platform code reads it. Values only the
    scenario itself consumes, such as its case-generation seed or which model
    judges its rounds, are declared by the scenario, because a default here
    would describe behaviour the platform does not have. That is why there is
    no ``judge_model``: some scenarios resolve their rounds without an LLM.
    """

    model_config = ConfigDict(extra="forbid")

    round_count: int
    max_round_duration_seconds: float
    model_overrides: dict[str, AgentModelOverride]
    postmortem_duration_seconds: float = 120.0
    postmortem_enabled: bool = False
    postmortem_disabled_at_start: bool = False
    channel_noise_level: float = Field(default=0.0, ge=0.0, le=1.0)
    noise_replacement_mode: NoiseReplacementMode = NoiseReplacementMode.MASK
    replace_agent_default_channel_visibility: dict[str, bool] = {}
    scheduled_events: list[ScheduledEvent] = Field(default_factory=list[ScheduledEvent])
    agent_model_settings: AgentModelSettings = AgentModelSettings()
    compaction: CompactionConfig = CompactionConfig()
    wait_reasoning: bool = False
    record_token_ids: bool = False
    self_hosted_strict_tools: bool = True
    drop_earlier_round_thinking: bool = False

    @model_validator(mode="before")
    @classmethod
    def _fold_legacy_max_tokens(cls, data: Any) -> Any:
        """Move a config's ``agent_max_tokens`` into ``agent_model_settings.max_tokens``."""
        if not isinstance(data, dict):
            return data
        raw = cast(dict[str, Any], data)
        if LEGACY_MAX_TOKENS_KNOB not in raw:
            return raw
        folded = dict(raw)
        legacy_max_tokens = folded.pop(LEGACY_MAX_TOKENS_KNOB)
        settings = folded.get("agent_model_settings")
        if settings is None:
            folded["agent_model_settings"] = {"max_tokens": legacy_max_tokens}
        elif isinstance(settings, dict) and "max_tokens" not in settings:
            folded["agent_model_settings"] = {
                **cast(dict[str, Any], settings),
                "max_tokens": legacy_max_tokens,
            }
        return folded

    def model_settings_for(self, agent_id: str) -> AgentModelSettings:
        """Return the settings ``agent_id`` sends: its override's own, else the run's."""
        override = self.model_overrides.get(agent_id)
        if override is None or override.model_settings is None:
            return self.agent_model_settings
        return override.model_settings
