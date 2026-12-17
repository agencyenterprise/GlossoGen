"""Writing a selection of runs as one dataset folder.

The folder holds:

- ``data/<table>.parquet``: the export's tables (``run_level``, ``round_level``,
  ``agent_level``, ``message_level``, ``round_context``), ``agent_conversations``,
  and the ``columns`` legend;
- ``raw/<scenario_name>/<run_dir_name>/``: each run's files and ATIF trajectories;
- ``README.md``, the dataset card.

The tables carry every column and metric the selection offers, except ``run_dir``,
which is the absolute path of the run on the machine that exported it. Run columns
are not repeated on the per-round, per-agent and per-message tables, which join back
on ``run_id``. The runs folder's absolute path is removed from the tables, the
trajectories and the raw files, as ``runs_folder_paths`` describes.

Blocking: the trajectory builder runs its own event loop for each run, so callers in
an event loop run this in a worker thread. The scratch files that type the tables go
to the system's temporary directory. A failed write leaves the folder partly written.
"""

import logging
from pathlib import Path
from typing import NamedTuple

from glossogen.atif_export.atif_models import AtifTrajectory
from glossogen.dataset_export.agent_conversations import (
    AGENT_CONVERSATIONS_SCHEMA,
    AGENT_CONVERSATIONS_TABLE_NAME,
    agent_conversations_table,
)
from glossogen.dataset_export.dataset_card import (
    DATA_DIR_NAME,
    CardSettings,
    CardTable,
    write_dataset_card,
)
from glossogen.dataset_export.raw_run_folders import copy_run_files, raw_run_folder
from glossogen.dataset_export.runs_folder_paths import RunsFolderPaths
from glossogen.run_export.column_kinds import ColumnKind
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.export_column_catalog import build_export_preview
from glossogen.run_export.export_request_models import (
    ExplicitRunSelection,
    ExportFrame,
    TableExportRequest,
    TableFileFormat,
)
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.frame_parquet_writer import run_column_kinds, write_frame_as_parquet
from glossogen.run_export.parquet_file_writer import ROW_GROUP_ROWS, open_parquet_writer
from glossogen.run_export.report_digest import preview_runs_of
from glossogen.run_export.run_trajectory_loader import load_run_trajectories
from glossogen.run_export.table_export_archive import build_export_frames, build_legend_frame

logger = logging.getLogger(__name__)

_EXCLUDED_COLUMNS = frozenset({"run_dir"})

_LEGEND_TABLE_NAME = "columns"

_ROW_GRAINS: dict[str, str] = {
    ExportFrame.RUN_LEVEL.value: "run",
    ExportFrame.ROUND_LEVEL.value: "run and round that some metric scored",
    ExportFrame.AGENT_LEVEL.value: "run and agent",
    ExportFrame.MESSAGE_LEVEL.value: "channel message",
    ExportFrame.ROUND_CONTEXT.value: "run and round, with one column per agent's briefing",
    AGENT_CONVERSATIONS_TABLE_NAME: "agent generation in a run, its conversation as chat messages",
    _LEGEND_TABLE_NAME: (
        "column of the run, round, agent, message and round-context tables: "
        "its group, unit and how many runs filled it"
    ),
}

_PROGRESS_EVERY_RUNS = 100


class DatasetTally(NamedTuple):
    """What a dataset write produced."""

    tables: list[CardTable]
    raw_file_count: int
    raw_files_left_out: int
    card_path: Path


class _RawTally(NamedTuple):
    """The conversations table's row count and the raw files copied and left out."""

    conversation_rows: int
    copied: int
    left_out: int


def write_dataset(
    records: list[ExportRunRecord],
    runs_dir: Path,
    out_dir: Path,
    card_settings: CardSettings,
) -> DatasetTally:
    """Write ``records``, read from ``runs_dir``, as a dataset folder at ``out_dir``.

    The caller checks first that ``out_dir`` is empty and that every run's scenario is
    loaded.
    """
    runs_folder_paths = RunsFolderPaths(runs_dir=runs_dir)
    (out_dir / DATA_DIR_NAME).mkdir(parents=True, exist_ok=True)
    request = _export_request(records=records)
    run_kinds = run_column_kinds(records=records)
    tables = [
        _write_table(
            frame=frame,
            out_dir=out_dir,
            runs_folder_paths=runs_folder_paths,
            run_kinds=run_kinds,
        )
        for frame in build_export_frames(records=records, request=request)
    ]
    raw = _write_runs(records=records, out_dir=out_dir, runs_folder_paths=runs_folder_paths)
    tables.append(
        CardTable(
            name=AGENT_CONVERSATIONS_TABLE_NAME,
            row_grain=_ROW_GRAINS[AGENT_CONVERSATIONS_TABLE_NAME],
            row_count=raw.conversation_rows,
        )
    )
    tables.append(
        _write_table(
            frame=build_legend_frame(records=records, request=request),
            out_dir=out_dir,
            runs_folder_paths=runs_folder_paths,
            run_kinds=run_kinds,
        )
    )

    summaries = [record.summary for record in records]
    card_path = write_dataset_card(
        dataset_dir=out_dir,
        settings=card_settings,
        tables=tables,
        summaries=summaries,
    )
    return DatasetTally(
        tables=tables,
        raw_file_count=raw.copied,
        raw_files_left_out=raw.left_out,
        card_path=card_path,
    )


def _write_runs(
    records: list[ExportRunRecord],
    out_dir: Path,
    runs_folder_paths: RunsFolderPaths,
) -> _RawTally:
    """Copy each run's files and write ``agent_conversations``, one run at a time."""
    conversation_rows = 0
    copied = 0
    left_out = 0
    path = out_dir / DATA_DIR_NAME / f"{AGENT_CONVERSATIONS_TABLE_NAME}.parquet"
    with open_parquet_writer(where=path, schema=AGENT_CONVERSATIONS_SCHEMA) as writer:
        for index, record in enumerate(records, start=1):
            summary = record.summary
            trajectories = [
                _without_runs_folder(trajectory=trajectory, runs_folder_paths=runs_folder_paths)
                for trajectory in load_run_trajectories(
                    run_dir=Path(summary.run_dir), scenario_name=summary.scenario_name
                )
            ]
            tally = copy_run_files(
                summary=summary,
                trajectories=trajectories,
                destination=raw_run_folder(dataset_dir=out_dir, summary=summary),
                runs_folder_paths=runs_folder_paths,
            )
            copied += tally.copied
            left_out += tally.left_out
            table = agent_conversations_table(trajectories=trajectories)
            writer.write_table(table=table, row_group_size=ROW_GROUP_ROWS)
            conversation_rows += table.num_rows
            if index % _PROGRESS_EVERY_RUNS == 0:
                logger.info("Copied %d of %d runs", index, len(records))
    return _RawTally(conversation_rows=conversation_rows, copied=copied, left_out=left_out)


def _without_runs_folder(
    trajectory: AtifTrajectory,
    runs_folder_paths: RunsFolderPaths,
) -> AtifTrajectory:
    """``trajectory`` with the runs folder's path removed from every text it holds."""
    return AtifTrajectory.model_validate_json(
        runs_folder_paths.text(value=trajectory.model_dump_json())
    )


def _export_request(records: list[ExportRunRecord]) -> TableExportRequest:
    """Every table, column and metric the selection offers, minus the excluded columns."""
    preview = build_export_preview(runs=preview_runs_of(records=records), missing_run_ids=[])
    return TableExportRequest(
        selection=ExplicitRunSelection(
            kind="explicit", run_ids=[record.summary.run_id for record in records]
        ),
        frames=list(ExportFrame),
        columns=list(
            dict.fromkeys(
                column.key for column in preview.columns if column.key not in _EXCLUDED_COLUMNS
            )
        ),
        metrics=[metric.metric_name for metric in preview.metrics],
        repeat_run_columns=False,
        include_metric_summaries=True,
        file_format=TableFileFormat.PARQUET,
    )


def _write_table(
    frame: CsvFrame,
    out_dir: Path,
    runs_folder_paths: RunsFolderPaths,
    run_kinds: dict[str, ColumnKind],
) -> CardTable:
    """Write one table as ``data/<name>.parquet``, without the runs folder's path."""
    path = out_dir / DATA_DIR_NAME / f"{frame.name}.parquet"
    with path.open("wb") as handle:
        row_count = write_frame_as_parquet(
            frame=_frame_without_runs_folder(frame=frame, runs_folder_paths=runs_folder_paths),
            destination=handle,
            run_kinds=run_kinds,
            check=None,
            scratch_check=None,
        )
    logger.info("Wrote %s (%d rows)", frame.name, row_count)
    return CardTable(name=frame.name, row_grain=_ROW_GRAINS[frame.name], row_count=row_count)


def _frame_without_runs_folder(frame: CsvFrame, runs_folder_paths: RunsFolderPaths) -> CsvFrame:
    """``frame`` with the runs folder's path removed from every cell, as the rows stream."""
    return CsvFrame(
        name=frame.name,
        header=frame.header,
        rows=([runs_folder_paths.text(value=cell) for cell in row] for row in frame.rows),
        per_run=None,
        run_counter=frame.run_counter,
    )
