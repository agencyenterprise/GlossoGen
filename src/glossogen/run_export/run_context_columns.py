"""Every non-metric column a run contributes, merged and keyed.

Five families come together here: run metadata, knobs, `key=value` labels,
per-agent identity, and lineage. Each gets a prefix, because a flat merge would
collide. A scenario is free to declare a knob called `status` or `labels`, and
`perplexity` is both a plausible knob name and a metric name. The prefix makes a
column's origin readable from its name.

The available keys are the union across the selected runs, so a mixed-scenario
export has columns that only some rows fill. The export preview reports that
sparseness per column.
"""

from collections.abc import Iterable

from glossogen.run_export.agent_identity_columns import agent_identity_cells
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.knob_flattening import knob_cells_by_key
from glossogen.run_export.label_value_columns import label_cells_by_key
from glossogen.run_export.lineage_columns import lineage_cells
from glossogen.run_export.run_metadata_columns import IDENTITY_COLUMNS, run_metadata_cells
from glossogen.run_storage.run_summary_models import RunSummary


def run_context_cells(summary: RunSummary) -> dict[str, str]:
    """Return every non-metric cell for one run, keyed by column name."""
    cells = run_metadata_cells(summary=summary)
    cells.update(knob_cells_by_key(scenario_config=summary.scenario_config))
    cells.update(label_cells_by_key(labels=summary.labels))
    cells.update(agent_identity_cells(agent_models=summary.agent_models))
    cells.update(lineage_cells(summary=summary))
    return cells


def run_context_header(columns: list[str], repeat_run_columns: bool) -> list[str]:
    """Return the run columns a table leads with.

    The identity columns always lead. The requested ``columns`` follow them only when
    ``repeat_run_columns`` is set, so a table that is not the run table can be read
    without joining back to it.
    """
    header = list(IDENTITY_COLUMNS)
    if repeat_run_columns:
        header.extend(key for key in columns if key not in IDENTITY_COLUMNS)
    return header


def run_context_prefix(
    record: ExportRunRecord,
    columns: list[str],
    repeat_run_columns: bool,
) -> list[str]:
    """Return one run's cells for the columns ``run_context_header`` names, in its order."""
    context = run_context_cells(summary=record.summary)
    return [
        context.get(key, "")
        for key in run_context_header(columns=columns, repeat_run_columns=repeat_run_columns)
    ]


def collect_context_keys(summaries: Iterable[RunSummary]) -> dict[str, int]:
    """Return every available context column and how many runs have a value in it.

    A column counts a run only when that run's cell is non-empty, so the count
    reads as coverage, not as presence of the key.
    """
    coverage: dict[str, int] = {}
    for summary in summaries:
        for key, text in run_context_cells(summary=summary).items():
            filled = 0
            if text != "":
                filled = 1
            coverage[key] = coverage.get(key, 0) + filled
    return coverage
