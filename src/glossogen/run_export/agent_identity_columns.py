"""Per-agent model, provider, and role, one column family per attribute.

This is the generic form of the per-role model columns a hand-written exporter
spells out (`field_observer_model`, `engineer_model`, and so on). Keying by
`agent_id` needs no table mapping ids to roles, and it covers a scenario nobody
anticipated.

The roster also lands here for a second reason: on most runs the per-agent CSV
frame is empty, because a metric reports per-agent numbers only when it has them.
Carrying model and provider per agent on the run row means the roster survives
regardless.

An agent can play more than one model in a run: a swap or a replacement changes it
from some round on, and a derived run keeps the source's rounds played by the source's
model. These columns hold the model the agent played last, which is the one that played
the run's latest rounds. ``model_changes`` on the run, ``agent_models_played`` on the
agent table and each message's sender columns say which model played which rounds.
"""

from typing import NamedTuple, Protocol

from glossogen.run_export.csv_cell_text import render_string_list
from glossogen.run_storage.run_summary_models import AgentModelSummary, PlayedModel

AGENT_MODEL_COLUMN_PREFIX = "agent_model."
AGENT_PROVIDER_COLUMN_PREFIX = "agent_provider."
AGENT_ROLE_COLUMN_PREFIX = "agent_role."


def agent_identity_cells(agent_models: list[AgentModelSummary]) -> dict[str, str]:
    """Return the per-agent model, provider, and role cells for one run."""
    cells: dict[str, str] = {}
    for agent in agent_models:
        model_column = f"{AGENT_MODEL_COLUMN_PREFIX}{agent.agent_id}"
        if model_column in cells:
            continue
        cells[model_column] = agent.model
        cells[f"{AGENT_PROVIDER_COLUMN_PREFIX}{agent.agent_id}"] = agent.provider
        cells[f"{AGENT_ROLE_COLUMN_PREFIX}{agent.agent_id}"] = agent.role_name
    return cells


def agent_model_by_id(agent_models: list[AgentModelSummary]) -> dict[str, AgentModelSummary]:
    """Index a run's agents by id, keeping the first entry of each."""
    indexed: dict[str, AgentModelSummary] = {}
    for agent in agent_models:
        if agent.agent_id in indexed:
            continue
        indexed[agent.agent_id] = agent
    return indexed


class RosterAgent(Protocol):
    """What a roster entry carries about an agent, whichever record holds it."""

    @property
    def role_name(self) -> str:
        """The agent's role."""
        ...

    @property
    def model(self) -> str:
        """The model the agent ran on."""
        ...

    @property
    def provider(self) -> str:
        """The provider serving that model."""
        ...


class AgentIdentity(NamedTuple):
    """An agent's role, model and provider, as a row's identity cells hold them."""

    role: str
    model: str
    provider: str


def identity_in_round(agent: AgentModelSummary | None, round_number: int) -> AgentIdentity:
    """Return the agent's role, and the model and provider it played in ``round_number``.

    A round before the first recorded model takes the first one. All three are empty
    when the roster lacks the agent.
    """
    if agent is None:
        return AgentIdentity(role="", model="", provider="")
    playing = _played_in_round(played=agent.played, round_number=round_number)
    if playing is None:
        return roster_identity(agent=agent)
    return AgentIdentity(role=agent.role_name, model=playing.model, provider=playing.provider)


def _played_in_round(played: list[PlayedModel], round_number: int) -> PlayedModel | None:
    """The model playing in ``round_number``: the last one started by then, else the first."""
    if not played:
        return None
    playing = played[0]
    for candidate in played:
        if candidate.from_round <= round_number:
            playing = candidate
    return playing


def models_played_text(agent: AgentModelSummary) -> str:
    """Each model the agent played and its first round, empty when it played one model.

    The models are joined with commas, so a cell listing several agents can join them
    with the usual separator.
    """
    if len(agent.played) < 2:
        return ""
    return ", ".join(f"{played.model} from round {played.from_round}" for played in agent.played)


def model_changes_text(agent_models: list[AgentModelSummary]) -> str:
    """One entry per agent that played more than one model, empty when none did."""
    changes = [
        f"{agent.agent_id}: {models_played_text(agent=agent)}"
        for agent in agent_model_by_id(agent_models=agent_models).values()
        if len(agent.played) > 1
    ]
    return render_string_list(values=changes)


def providers_text(agent_models: list[AgentModelSummary], default_provider: str) -> str:
    """Every provider the run's agents played on, sorted; the run's default when none."""
    providers = sorted(
        {played.provider for agent in agent_models for played in agent.played}
        | {agent.provider for agent in agent_models}
    )
    if not providers:
        return default_provider
    return render_string_list(values=providers)


def roster_identity(agent: RosterAgent | None) -> AgentIdentity:
    """Return an agent's role, model and provider, all empty when the roster lacks it.

    Empty reads as the roster not carrying the agent, which is the case for an id
    only a metric or a message named.
    """
    if agent is None:
        return AgentIdentity(role="", model="", provider="")
    return AgentIdentity(role=agent.role_name, model=agent.model, provider=agent.provider)
