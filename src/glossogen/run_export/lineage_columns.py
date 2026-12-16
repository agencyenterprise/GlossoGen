"""Where a derived run came from, as columns.

A run can be a fork, a replace-agent, a cross-run replace-agent, a
fork-at-round, or a history transfer, and each records a different set of
fields. That could be five column families a reader has to keep straight.
Instead there is one `derivation_type` naming which kind it is, and one
`lineage.*` family flattened from whichever provenance model is populated.

`lineage.source_run_id` matters most and every single-parent kind carries it, so
a chain of forks can be walked from the CSV alone. Cross-run runs have two
parents: they fill `lineage.source_a_run_id` and `lineage.source_b_run_id`, and leave
`lineage.source_run_id` empty.

A history-transfer run is a fresh run whose transferred seats started with
histories from `lineage.source_run_id`, cut after `lineage.source_round_end`.
`lineage.seats` holds the transferred seats as a JSON list, each naming the
seat, the source agent and that agent's model and provider.

`copied_from_source` on a round row is True for a round that a derived run copied
whole from its source: rounds 1 to `lineage.after_round` of a replace-agent, cross-run
replace-agent or fork-at-round run. It is False for every round of a run that copied
no rounds, and empty for a fork, which cuts its source at a message rather than a
round.
"""

from pydantic import BaseModel

from glossogen.run_export.csv_cell_text import render_scalar
from glossogen.run_storage.run_summary_models import RunSummary

DERIVATION_TYPE_COLUMN = "derivation_type"
COPIED_FROM_SOURCE_COLUMN = "copied_from_source"
LINEAGE_COLUMN_PREFIX = "lineage."


def _lineage_of(summary: RunSummary) -> tuple[str, BaseModel | None]:
    """Return the run's derivation type and the provenance model carrying it."""
    if summary.fork_source is not None:
        return ("fork", summary.fork_source)
    if summary.cross_run_replace_agent_source is not None:
        return ("cross_run_replace_agent", summary.cross_run_replace_agent_source)
    if summary.replace_agent_source is not None:
        return ("replace_agent", summary.replace_agent_source)
    if summary.fork_at_round_source is not None:
        return ("fork_at_round", summary.fork_at_round_source)
    if summary.history_transfer_source is not None:
        return ("history_transfer", summary.history_transfer_source)
    return ("", None)


def round_copied_cell(summary: RunSummary, round_number: int) -> str:
    """Whether the run copied ``round_number`` whole from its source; empty when unknown."""
    if summary.fork_source is not None:
        return ""
    return str(round_number <= _copied_through_round(summary=summary))


def _copied_through_round(summary: RunSummary) -> int:
    """The last round a round-cut derived run copied from its source; 0 for other runs."""
    if summary.cross_run_replace_agent_source is not None:
        return summary.cross_run_replace_agent_source.after_round
    if summary.replace_agent_source is not None:
        return summary.replace_agent_source.after_round
    if summary.fork_at_round_source is not None:
        return summary.fork_at_round_source.after_round
    return 0


def lineage_cells(summary: RunSummary) -> dict[str, str]:
    """Return the derivation type and flattened provenance cells for one run."""
    derivation_type, source = _lineage_of(summary=summary)
    cells: dict[str, str] = {DERIVATION_TYPE_COLUMN: derivation_type}
    if source is None:
        return cells
    for field_name, value in source.model_dump().items():
        cells[f"{LINEAGE_COLUMN_PREFIX}{field_name}"] = render_scalar(value=value)
    return cells
