"""Resolving an export selection against the runs the active group owns.

Both branches end in the same pure resolver, so ordering and de-duplication are
identical however the candidates were found. What differs is only how wide a net
is cast:

* A filter selection asks the listing for exactly what those filters match, so
  the database narrows by scenario before any run directory is read.
* An explicit selection enumerates the group's run rows to know which of the
  requested ids it owns, and builds summaries for those runs alone. That is how it
  answers "is this id mine" without trusting the caller, and it is why the export
  preview reports the ids it could not resolve, instead of the endpoint failing on
  the first one.

A filter selection's run count is known from the run rows before any summary is
built, unless it filters by status or agent. :func:`filter_selection_over_cap`
answers from that count, so a selection over the export cap is refused without
enriching thousands of runs first.

Group scoping is not re-implemented here. Both listing helpers already resolve the
active group from the request's identity, so a run another group owns is never a
candidate.
"""

import logging
from typing import NamedTuple

from fastapi import Request

from glossogen.run_export import export_limits
from glossogen.run_export.export_request_models import ExplicitRunSelection, RunSelection
from glossogen.run_export.run_selection_resolution import ResolvedSelection, resolve_selection
from glossogen.run_storage.run_identity import compose_run_id
from glossogen.server.runs.listing import (
    list_descriptors_matching_filters_for_group,
    list_runs_matching_filters_for_group,
    list_runs_with_ids_for_group,
)

logger = logging.getLogger(__name__)


async def resolve_export_selection(
    request: Request,
    selection: RunSelection,
) -> ResolvedSelection:
    """Return the runs ``selection`` names within the active group."""
    if isinstance(selection, ExplicitRunSelection):
        candidates = await list_runs_with_ids_for_group(request=request, run_ids=selection.run_ids)
        return resolve_selection(candidates=candidates, selection=selection)

    logger.info(
        "Resolving export filter selection (scenarios=%s, labels=%s)",
        selection.scenario,
        selection.labels,
    )
    candidates = await list_runs_matching_filters_for_group(
        request=request,
        scenarios=selection.scenario,
        labels=selection.labels,
        run_id_contains=selection.run_id_contains,
        status=selection.status,
        contains_agent_id=selection.contains_agent_id,
        knob_filters=selection.parsed_knob_conditions(),
    )
    # The listing already applied these filters; the resolver re-applies them on
    # the enriched summaries so both branches share one ordering and one notion of
    # what each filter means. That second pass is what the CLI relies on, since it
    # walks the filesystem and reaches the resolver without a listing in front.
    return resolve_selection(candidates=candidates, selection=selection)


class OverCapSelection(NamedTuple):
    """The runs a filter selection matches when their count is over the export cap.

    ``run_ids`` are sorted, as a resolved selection's are. ``scenario_names`` are the
    sorted, distinct scenarios of those runs.
    """

    run_ids: list[str]
    scenario_names: list[str]


async def filter_selection_over_cap(
    request: Request,
    selection: RunSelection,
) -> OverCapSelection | None:
    """Return the runs a filter selection matches when their count alone is over the cap.

    Returns None for an explicit selection, for a filter selection using ``status``
    or ``contains_agent_id``, whose count needs every candidate's summary, and for
    a selection within the cap. The caller then resolves the selection in full.

    The count includes a run whose event log exists but does not parse, which a
    full resolution would drop. Near the cap, that can refuse a selection whose
    resolved count would fit.
    """
    if isinstance(selection, ExplicitRunSelection):
        return None
    if selection.status is not None or selection.contains_agent_id is not None:
        return None
    descriptors = await list_descriptors_matching_filters_for_group(
        request=request,
        scenarios=selection.scenario,
        labels=selection.labels,
        run_id_contains=selection.run_id_contains,
        knob_filters=selection.parsed_knob_conditions(),
    )
    if len(descriptors) <= export_limits.MAX_EXPORT_RUN_COUNT:
        return None
    return OverCapSelection(
        run_ids=sorted(
            compose_run_id(scenario_name=d.scenario_name, run_dir_name=d.run_dir_name)
            for d in descriptors
        ),
        scenario_names=sorted({d.scenario_name for d in descriptors}),
    )
