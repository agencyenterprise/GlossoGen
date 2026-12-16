"""The columns describing a run itself, before knobs or scores.

A curated projection of the run summary, not every field on it. The omissions are
deliberate: the scenario description is prose that repeats identically on every row
of a single-scenario export, and the evaluation content hash addresses a cache and
says nothing about the run.

`run_id` and `scenario_name` are always emitted and cannot be deselected. Every
other frame joins back on `run_id`, and a CSV whose rows cannot be identified is
not worth writing.
"""

from glossogen.run_export.agent_identity_columns import model_changes_text, providers_text
from glossogen.run_export.column_kinds import ColumnKind
from glossogen.run_export.csv_cell_text import render_scalar, render_string_list
from glossogen.run_export.model_weight_class import MODEL_CLASS_COLUMN, model_class_of
from glossogen.run_storage.run_summary_models import RunSummary

RUN_ID_COLUMN = "run_id"
SCENARIO_NAME_COLUMN = "scenario_name"

IDENTITY_COLUMNS: tuple[str, ...] = (RUN_ID_COLUMN, SCENARIO_NAME_COLUMN)

# Each column's type in a Parquet export; the keys are those of ``run_metadata_cells``.
RUN_METADATA_COLUMN_KINDS: dict[str, ColumnKind] = {
    RUN_ID_COLUMN: ColumnKind.STRING,
    SCENARIO_NAME_COLUMN: ColumnKind.STRING,
    "run_dir_name": ColumnKind.STRING,
    "timestamp": ColumnKind.TIMESTAMP,
    "status": ColumnKind.STRING,
    "current_round": ColumnKind.INT64,
    "total_messages": ColumnKind.INT64,
    "total_cost_usd": ColumnKind.FLOAT64,
    "duration_seconds": ColumnKind.FLOAT64,
    "provider": ColumnKind.STRING,
    "model_changes": ColumnKind.STRING,
    MODEL_CLASS_COLUMN: ColumnKind.STRING,
    "models": ColumnKind.STRING,
    "labels": ColumnKind.STRING,
    "has_evaluation": ColumnKind.BOOL,
    "has_note": ColumnKind.BOOL,
    "run_dir": ColumnKind.STRING,
}


def run_metadata_cells(summary: RunSummary) -> dict[str, str]:
    """Return the identity and metadata cells for one run."""
    return {
        RUN_ID_COLUMN: summary.run_id,
        SCENARIO_NAME_COLUMN: summary.scenario_name,
        "run_dir_name": summary.run_id.split("/", 1)[-1],
        "timestamp": summary.timestamp.isoformat(),
        "status": summary.status.value,
        "current_round": render_scalar(value=summary.current_round),
        "total_messages": render_scalar(value=summary.total_messages),
        "total_cost_usd": render_scalar(value=summary.total_cost_usd),
        "duration_seconds": render_scalar(value=summary.duration_seconds),
        "provider": providers_text(
            agent_models=summary.agent_models, default_provider=summary.provider
        ),
        "model_changes": model_changes_text(agent_models=summary.agent_models),
        MODEL_CLASS_COLUMN: model_class_of(agent_models=summary.agent_models),
        "models": render_string_list(values=summary.models),
        "labels": render_string_list(values=summary.labels),
        "has_evaluation": render_scalar(value=summary.has_evaluation),
        "has_note": render_scalar(value=summary.has_note),
        "run_dir": summary.run_dir,
    }
