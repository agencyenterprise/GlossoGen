"""A run's own model spend, priced from the token usage its log records.

The runs list and the run detail page both price a run's logged responses here,
each at the model its agent was billed under when it responded and at the rates
in effect at that time. Responses a derived run cloned from its source, logged
before :func:`~glossogen.run_storage.derivation_manifest_reader.own_events_start`,
are the source's spend and are skipped. Registrations and swaps are read from
cloned events too, because a derived run's agents keep the models the source
registered them under.

A response from a provider whose tokens are not billed (a self-hosted or Ollama
model, whose GPU time is billed elsewhere) costs 0. A response whose model the price
table lacks, or from an agent the log never registered, leaves the run's spend
unknown.
"""

from datetime import datetime
from typing import NamedTuple

from glossogen.model_catalog.provider_catalog import PROVIDER_SPECS
from glossogen.model_catalog.token_pricing import BilledModel, usage_cost_usd
from glossogen.models.event_base import TokenUsage


class ModelSpendFigures(NamedTuple):
    """What a run's own model responses add up to.

    ``priced_usd`` sums the priced responses only. ``tokens`` counts the input and
    output tokens the own responses logged, so zero means the log recorded no usage.
    """

    priced_usd: float
    unpriced_responses: int
    responses: int
    tokens: int


def _provider_bills_tokens(provider: str) -> bool:
    """Whether ``provider`` bills by token. A provider the catalog does not know is assumed to."""
    for spec in PROVIDER_SPECS:
        if spec.provider == provider:
            return spec.billed
    return True


class ModelSpendTally:
    """Prices a run's own model responses in log order and counts the ones it cannot price."""

    def __init__(self, own_events_from: datetime | None) -> None:
        self._own_events_from = own_events_from
        self._billed_by_agent: dict[str, BilledModel] = {}
        self._priced_usd = 0.0
        self._unpriced_responses = 0
        self._responses = 0
        self._tokens = 0

    def bill(self, agent_id: str, model: str, provider: str) -> None:
        """Bill the agent's later responses to ``model`` under ``provider``."""
        self._billed_by_agent[agent_id] = BilledModel(model=model, provider=provider)

    def add(self, agent_id: str, at: datetime, usage: TokenUsage) -> None:
        """Add one response's usage, unless it was cloned from a derived run's source."""
        if self._own_events_from is not None and at < self._own_events_from:
            return
        self._responses += 1
        self._tokens += usage.input_tokens + usage.output_tokens
        cost = self._cost_of(agent_id=agent_id, at=at, usage=usage)
        if cost is None:
            self._unpriced_responses += 1
            return
        self._priced_usd += cost

    def figures(self) -> ModelSpendFigures:
        """The totals of every response added so far."""
        return ModelSpendFigures(
            priced_usd=self._priced_usd,
            unpriced_responses=self._unpriced_responses,
            responses=self._responses,
            tokens=self._tokens,
        )

    def _cost_of(self, agent_id: str, at: datetime, usage: TokenUsage) -> float | None:
        """The response's cost, or None when its model has no token price."""
        billed = self._billed_by_agent.get(agent_id)
        if billed is None:
            return None
        if not _provider_bills_tokens(provider=billed.provider):
            return 0.0
        return usage_cost_usd(
            model=billed.model,
            provider=billed.provider,
            at=at,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_input_tokens,
            cache_write_tokens=usage.cache_creation_input_tokens,
        )


def run_total_cost_usd(figures: ModelSpendFigures, ended_total_usd: float | None) -> float | None:
    """A run's total cost in USD, or None when it is not known.

    ``ended_total_usd`` is the last ``SimulationEnded`` total, None for a run that
    has not ended. Any unpriced response makes the total unknown, because a sum of
    the priced ones would read as the whole spend. Otherwise a positive recorded
    total stands, since it also counts spend the log carries no usage for, such as
    a scenario's judge. A recorded total of zero was written by a build that did not
    record a failed process's spend, so the priced usage stands in for it. A run
    that ended without a response of its own spent nothing. A run whose responses
    logged no tokens, or that never ended and logged none, has no known total.
    """
    if figures.unpriced_responses > 0:
        return None
    if ended_total_usd is not None and ended_total_usd > 0:
        return ended_total_usd
    if figures.tokens > 0:
        return figures.priced_usd
    if ended_total_usd is not None and figures.responses == 0:
        return 0.0
    return None
