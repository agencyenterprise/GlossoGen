"""The per-agent table: one row per run and agent, one column per metric.

Rows come from the run's registered agents, not from the metrics. Per-agent
numbers are opt-in and most metrics report none, so keying on the roster is what
keeps this table useful: it is the roster of who ran under which model, and the
metric columns fill in where a metric had something to say. Keyed on the
observations instead, it was usually a bare header.

An agent that only a metric knows about still gets a row, so an observation is
never dropped for naming an id the roster is missing. Its identity cells are
empty, which reads as the roster not carrying it.

``agent_model`` is the model the agent played last. ``agent_models_played`` lists
every model it played with the round each started, and is empty when it played one.
"""

from collections.abc import Iterator

from glossogen.run_export.agent_identity_columns import (
    agent_model_by_id,
    models_played_text,
    roster_identity,
)
from glossogen.run_export.column_kinds import ColumnKind
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.metric_column_projection import (
    METRIC_COLUMN_PREFIX,
    METRIC_NOTE_COLUMN_PREFIX,
    agents_by_id,
    measurements_by_name,
    observation_note_cell,
    observation_value_cell,
)
from glossogen.run_export.observation_row_keys import agent_row_ids
from glossogen.run_export.run_context_columns import run_context_header, run_context_prefix
from glossogen.run_export.run_counter import RunCounter
from glossogen.scenario_contract.measurement import AgentObservation

AGENT_LEVEL_FRAME_NAME = "agent_level"

# Each column's type in a Parquet export, in emission order.
AGENT_COLUMN_KINDS: dict[str, ColumnKind] = {
    "agent_id": ColumnKind.STRING,
    "agent_role": ColumnKind.STRING,
    "agent_model": ColumnKind.STRING,
    "agent_provider": ColumnKind.STRING,
    "agent_models_played": ColumnKind.STRING,
}

AGENT_COLUMNS: tuple[str, ...] = tuple(AGENT_COLUMN_KINDS)


def agent_level_header(
    columns: list[str],
    metrics: list[str],
    repeat_run_columns: bool,
    include_metric_summaries: bool,
) -> list[str]:
    """Return the frame's column names in emission order."""
    header = run_context_header(columns=columns, repeat_run_columns=repeat_run_columns)
    header.extend(AGENT_COLUMNS)
    header.extend(f"{METRIC_COLUMN_PREFIX}{name}" for name in metrics)
    if include_metric_summaries:
        header.extend(f"{METRIC_NOTE_COLUMN_PREFIX}{name}" for name in metrics)
    return header


def build_agent_level_frame(
    records: list[ExportRunRecord],
    columns: list[str],
    metrics: list[str],
    repeat_run_columns: bool,
    include_metric_summaries: bool,
) -> CsvFrame:
    """Build the one-row-per-agent table for the selected metrics."""
    wanted = list(metrics)

    run_counter = RunCounter()

    def rows() -> Iterator[list[str]]:
        for record in run_counter.counted(runs=records):
            roster = agent_model_by_id(agent_models=record.summary.agent_models)
            observed: dict[str, dict[str, AgentObservation]] = {}
            if record.report is not None:
                measurements = measurements_by_name(measurements=record.report.measurements)
                observed = {
                    name: agents_by_id(measurement=measurements[name])
                    for name in wanted
                    if name in measurements
                }

            agent_ids = agent_row_ids(roster_ids=roster, agents_by_metric=observed.values())
            if not agent_ids:
                continue

            prefix = run_context_prefix(
                record=record, columns=columns, repeat_run_columns=repeat_run_columns
            )

            for agent_id in agent_ids:
                agent = roster.get(agent_id)
                identity = roster_identity(agent=agent)
                models_played = ""
                if agent is not None:
                    models_played = models_played_text(agent=agent)
                row = prefix + [
                    agent_id,
                    identity.role,
                    identity.model,
                    identity.provider,
                    models_played,
                ]
                row.extend(
                    observation_value_cell(observation=observed.get(name, {}).get(agent_id))
                    for name in wanted
                )
                if include_metric_summaries:
                    row.extend(
                        observation_note_cell(observation=observed.get(name, {}).get(agent_id))
                        for name in wanted
                    )
                yield row

    return CsvFrame(
        name=AGENT_LEVEL_FRAME_NAME,
        header=agent_level_header(
            columns=columns,
            metrics=metrics,
            repeat_run_columns=repeat_run_columns,
            include_metric_summaries=include_metric_summaries,
        ),
        rows=rows(),
        per_run=None,
        run_counter=run_counter,
    )
