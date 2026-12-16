"""Writing a selection of runs as one dataset folder.

The folder holds:

- ``data/<table>/<table>.parquet``: the export's tables (``run_level``,
  ``round_level``, ``agent_level``, ``message_level``, ``round_context``), the
  ``columns`` legend, and ``agent_conversations``. A table over 512 MiB is split into
  numbered files;
- ``raw/<scenario_name>/<run_dir_name>/``: each run's files and ATIF trajectories;
- ``event_schemas/<scenario_name>.schema.json``;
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
import tempfile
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
from glossogen.dataset_export.event_schema_files import write_event_schemas
from glossogen.dataset_export.raw_run_folders import copy_run_files, raw_run_folder
from glossogen.dataset_export.runs_folder_paths import RunsFolderPaths
from glossogen.run_export.csv_export_archive import build_export_frames, build_legend_frame
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.export_column_catalog import build_export_preview
from glossogen.run_export.export_request_models import (
    ExplicitRunSelection,
    ExportFrame,
    TableExportRequest,
    TableFileFormat,
)
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.frame_parquet_writer import write_frame_as_parquet
from glossogen.run_export.run_trajectory_loader import load_run_trajectories
from glossogen.run_export.sharded_parquet_writer import ShardedParquetWriter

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

# Uncompressed Arrow bytes per Parquet file, so that no file is too large to upload.
_SHARD_BYTES = 512 * 1024 * 1024


class DatasetFolderNotEmpty(Exception):
    """Raised when the folder a dataset is written into already holds files."""


def check_dataset_folder_is_empty(out_dir: Path) -> None:
    """Raise :class:`DatasetFolderNotEmpty` unless ``out_dir`` is absent or an empty folder."""
    if out_dir.exists() and not out_dir.is_dir():
        raise DatasetFolderNotEmpty(f"{out_dir} is a file; a dataset is written into a folder")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise DatasetFolderNotEmpty(
            f"{out_dir} is not empty; a dataset is written into an empty folder"
        )


class DatasetTally(NamedTuple):
    """What a dataset write produced."""

    tables: list[CardTable]
    raw_file_count: int
    card_path: Path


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
    tables = _write_export_tables(
        records=records, out_dir=out_dir, runs_folder_paths=runs_folder_paths
    )
    conversations_writer = ShardedParquetWriter(
        table_dir=out_dir / DATA_DIR_NAME / AGENT_CONVERSATIONS_TABLE_NAME,
        name=AGENT_CONVERSATIONS_TABLE_NAME,
        schema=AGENT_CONVERSATIONS_SCHEMA,
        shard_bytes=_SHARD_BYTES,
    )
    raw_file_count = 0
    for index, record in enumerate(records, start=1):
        summary = record.summary
        trajectories = [
            _without_runs_folder(trajectory=trajectory, runs_folder_paths=runs_folder_paths)
            for trajectory in load_run_trajectories(
                run_dir=Path(summary.run_dir), scenario_name=summary.scenario_name
            )
        ]
        raw_file_count += copy_run_files(
            summary=summary,
            trajectories=trajectories,
            destination=raw_run_folder(dataset_dir=out_dir, summary=summary),
            runs_folder_paths=runs_folder_paths,
        )
        conversations_writer.write(table=agent_conversations_table(trajectories=trajectories))
        if index % _PROGRESS_EVERY_RUNS == 0:
            logger.info("Copied %d of %d runs", index, len(records))
    conversations = conversations_writer.close()
    # Before the legend, which stays last because it describes the tables above it.
    tables.insert(
        len(tables) - 1,
        CardTable(
            name=AGENT_CONVERSATIONS_TABLE_NAME,
            row_grain=_ROW_GRAINS[AGENT_CONVERSATIONS_TABLE_NAME],
            row_count=conversations.row_count,
        ),
    )

    summaries = [record.summary for record in records]
    write_event_schemas(
        dataset_dir=out_dir,
        scenario_names=sorted({summary.scenario_name for summary in summaries}),
    )
    card_path = write_dataset_card(
        dataset_dir=out_dir,
        settings=card_settings,
        tables=tables,
        summaries=summaries,
    )
    return DatasetTally(tables=tables, raw_file_count=raw_file_count, card_path=card_path)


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
    preview = build_export_preview(records=records, missing_run_ids=[], raw_bytes_estimate=None)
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


def _write_export_tables(
    records: list[ExportRunRecord],
    out_dir: Path,
    runs_folder_paths: RunsFolderPaths,
) -> list[CardTable]:
    """Write the export's tables and the legend as Parquet, in that order."""
    request = _export_request(records=records)
    frames = build_export_frames(records=records, request=request)
    frames.append(build_legend_frame(records=records, request=request))
    tables: list[CardTable] = []
    with tempfile.TemporaryDirectory(prefix="glossogen-dataset-") as scratch:
        for frame in frames:
            tally = write_frame_as_parquet(
                frame=_frame_without_runs_folder(frame=frame, runs_folder_paths=runs_folder_paths),
                table_dir=out_dir / DATA_DIR_NAME / frame.name,
                scratch_dir=Path(scratch),
                shard_bytes=_SHARD_BYTES,
            )
            logger.info("Wrote %s (%d rows)", frame.name, tally.row_count)
            tables.append(
                CardTable(
                    name=frame.name,
                    row_grain=_ROW_GRAINS[frame.name],
                    row_count=tally.row_count,
                )
            )
    return tables


def _frame_without_runs_folder(frame: CsvFrame, runs_folder_paths: RunsFolderPaths) -> CsvFrame:
    """``frame`` with the runs folder's path removed from every cell, as the rows stream."""
    return CsvFrame(
        name=frame.name,
        header=frame.header,
        rows=([runs_folder_paths.text(value=cell) for cell in row] for row in frame.rows),
    )
