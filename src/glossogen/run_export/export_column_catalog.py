"""Describing a selection: which columns it can fill, and how full each would be.

Built from the same records the export reads, so what a client is offered and what
it can receive are the same set by construction.

Per-metric observation counts are attached per metric, not totalled, because the
preview does not know which metrics a client will pick. The counts a metric
cannot change, the agent roster and the message total, are attached to the
selection instead.
"""

import re
from pathlib import Path

from glossogen.models.event import RunStatus
from glossogen.run_export.agent_identity_columns import (
    AGENT_MODEL_COLUMN_PREFIX,
    AGENT_PROVIDER_COLUMN_PREFIX,
    AGENT_ROLE_COLUMN_PREFIX,
    agent_model_by_id,
)
from glossogen.run_export.csv_cell_text import render_string_list
from glossogen.run_export.export_preview_models import (
    ExportMetricColumn,
    ExportValueColumn,
    MultiRunExportPreview,
    RawSizeEstimate,
)
from glossogen.run_export.knob_flattening import KNOB_COLUMN_PREFIX
from glossogen.run_export.label_value_columns import (
    LABEL_COLUMN_PREFIX,
    LABEL_FLAG_COLUMN_PREFIX,
)
from glossogen.run_export.lineage_columns import DERIVATION_TYPE_COLUMN, LINEAGE_COLUMN_PREFIX
from glossogen.run_export.report_digest import PreviewRun
from glossogen.run_export.run_context_columns import collect_context_keys
from glossogen.run_export.run_metadata_columns import IDENTITY_COLUMNS
from glossogen.run_storage.archive_member_filter import (
    included_run_files,
    should_include_in_archive,
)
from glossogen.run_storage.run_summary_models import RunSummary

# A trailing bracket holding a count, such as "(7/15)" or "(out of 15)".
_TRAILING_COUNT_RE = re.compile(r"\s*\([^()]*[0-9][^()]*\)\s*$")

COLUMN_GROUP_IDENTITY = "identity"
COLUMN_GROUP_RUN_METADATA = "run_metadata"
COLUMN_GROUP_KNOB = "knob"
COLUMN_GROUP_LABEL = "label"
COLUMN_GROUP_AGENT = "agent_identity"
COLUMN_GROUP_LINEAGE = "lineage"

_AGENT_PREFIXES = (
    AGENT_MODEL_COLUMN_PREFIX,
    AGENT_PROVIDER_COLUMN_PREFIX,
    AGENT_ROLE_COLUMN_PREFIX,
)


def column_group_of(key: str) -> str:
    """Return which column family ``key`` belongs to."""
    if key in IDENTITY_COLUMNS:
        return COLUMN_GROUP_IDENTITY
    if key.startswith(KNOB_COLUMN_PREFIX):
        return COLUMN_GROUP_KNOB
    if key.startswith(LABEL_COLUMN_PREFIX) or key.startswith(LABEL_FLAG_COLUMN_PREFIX):
        return COLUMN_GROUP_LABEL
    if key.startswith(LINEAGE_COLUMN_PREFIX) or key == DERIVATION_TYPE_COLUMN:
        return COLUMN_GROUP_LINEAGE
    for prefix in _AGENT_PREFIXES:
        if key.startswith(prefix):
            return COLUMN_GROUP_AGENT
    return COLUMN_GROUP_RUN_METADATA


def humanize_column_key(key: str) -> str:
    """Render a column key as a short label, keeping the part that identifies it."""
    _, _, tail = key.rpartition(".")
    if tail == "":
        tail = key
    return tail.replace("_", " ").strip().capitalize()


def shared_unit(units: list[str]) -> str:
    """The unit every run's measurement shares, for a column that spans the runs.

    A unit often ends with its run's own counts, such as ``(7/15)`` or ``(out of 15)``.
    When the runs' units differ, that trailing count is dropped. Units that still
    differ are listed, each once.
    """
    distinct = list(dict.fromkeys(units))
    if len(distinct) == 1:
        return distinct[0]
    without_counts = list(
        dict.fromkeys(_TRAILING_COUNT_RE.sub("", unit).strip() for unit in distinct)
    )
    return render_string_list(values=without_counts)


def _metric_columns(runs: list[PreviewRun]) -> list[ExportMetricColumn]:
    """Return one entry per metric name any selected run's report carries."""
    runs_with_value: dict[str, int] = {}
    round_rows: dict[str, int] = {}
    units: dict[str, list[str]] = {}

    for run in runs:
        for metric in run.report.metrics:
            name = metric.metric_name
            runs_with_value[name] = runs_with_value.get(name, 0) + 1
            round_rows[name] = round_rows.get(name, 0) + metric.round_count
            units.setdefault(name, []).append(metric.score_unit)

    return [
        ExportMetricColumn(
            metric_name=name,
            label=humanize_column_key(key=name),
            score_unit=shared_unit(units=units[name]),
            runs_with_value=runs_with_value[name],
            rounds_reported=round_rows[name],
        )
        for name in sorted(runs_with_value)
    ]


def _value_columns(runs: list[PreviewRun]) -> list[ExportValueColumn]:
    """Return one entry per run-context column any selected run fills."""
    coverage = collect_context_keys(summaries=[run.summary for run in runs])
    return [
        ExportValueColumn(
            key=key,
            label=humanize_column_key(key=key),
            group=column_group_of(key=key),
            runs_with_value=coverage[key],
            always_included=key in IDENTITY_COLUMNS,
        )
        for key in sorted(coverage)
    ]


def estimate_raw_sizes(summaries: list[RunSummary]) -> RawSizeEstimate:
    """Return the on-disk size of the files a raw export of these runs would carry.

    One walk of each run folder gives both sizes: every file a raw export with logs
    carries counts towards the first, and those it carries without logs towards the
    second as well. Each file costs one ``stat``.
    """
    bytes_with_logs = 0
    bytes_without_logs = 0
    for summary in summaries:
        run_dir = Path(summary.run_dir)
        for path in included_run_files(run_dir=run_dir, include_logs=True):
            size = path.stat().st_size
            bytes_with_logs += size
            if should_include_in_archive(path=path, run_dir=run_dir, include_logs=False):
                bytes_without_logs += size
    return RawSizeEstimate(bytes_with_logs=bytes_with_logs, bytes_without_logs=bytes_without_logs)


def build_export_preview(
    runs: list[PreviewRun], missing_run_ids: list[str]
) -> MultiRunExportPreview:
    """Describe what an export of ``runs`` would produce."""
    summaries = [run.summary for run in runs]
    return MultiRunExportPreview(
        run_count=len(runs),
        run_ids=[summary.run_id for summary in summaries],
        scenario_names=sorted({summary.scenario_name for summary in summaries}),
        evaluated_run_count=sum(1 for run in runs if run.report.has_report),
        in_progress_run_count=sum(
            1 for summary in summaries if summary.status == RunStatus.IN_PROGRESS
        ),
        runs_without_report=[run.summary.run_id for run in runs if not run.report.has_report],
        missing_run_ids=missing_run_ids,
        agent_row_count=sum(
            len(agent_model_by_id(agent_models=summary.agent_models)) for summary in summaries
        ),
        message_row_count=sum(summary.total_messages for summary in summaries),
        round_context_row_estimate=sum(summary.current_round for summary in summaries),
        columns=_value_columns(runs=runs),
        metrics=_metric_columns(runs=runs),
    )
