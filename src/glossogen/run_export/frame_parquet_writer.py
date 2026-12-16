"""Writing one of the export's tables as typed Parquet files.

A table's rows arrive as a stream of text cells, and its column types are known only
once every row has been read. The rows are therefore streamed once into a scratch
file, one JSON array per row, while each column's kind is tracked. That file is then
read back in batches, each cell converted to its column's type, and written as
Parquet. Neither pass holds the table in memory.

The scratch file keeps text verbatim. An empty cell is written as a null.
"""

from pathlib import Path

import orjson
import pyarrow as pa

from glossogen.run_export.agent_identity_columns import (
    AGENT_MODEL_COLUMN_PREFIX,
    AGENT_PROVIDER_COLUMN_PREFIX,
    AGENT_ROLE_COLUMN_PREFIX,
)
from glossogen.run_export.column_kinds import (
    ColumnKind,
    ColumnKindTracker,
    arrow_type,
    typed_cell,
)
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.metric_column_projection import (
    METRIC_COLUMN_PREFIX,
    METRIC_NOTE_COLUMN_PREFIX,
    METRIC_ROUNDS_COLUMN_PREFIX,
    METRIC_SUMMARY_COLUMN_PREFIX,
    METRIC_UNIT_COLUMN_PREFIX,
)
from glossogen.run_export.round_context_frame import (
    INJECTION_COLUMN_PREFIX,
    POSTMORTEM_INJECTION_COLUMN_PREFIX,
)
from glossogen.run_export.run_metadata_columns import IDENTITY_COLUMNS
from glossogen.run_export.sharded_parquet_writer import ParquetTableTally, ShardedParquetWriter

_TEXT_COLUMNS = frozenset(
    {
        *IDENTITY_COLUMNS,
        "run_dir_name",
        "agent_id",
        "channel_id",
        "team_id",
        "message_id",
        "sender_agent_id",
        "sender_display_name",
        "text",
        "delivered_text",
    }
)

_TEXT_COLUMN_PREFIXES = (
    AGENT_MODEL_COLUMN_PREFIX,
    AGENT_PROVIDER_COLUMN_PREFIX,
    AGENT_ROLE_COLUMN_PREFIX,
    METRIC_NOTE_COLUMN_PREFIX,
    METRIC_SUMMARY_COLUMN_PREFIX,
    METRIC_UNIT_COLUMN_PREFIX,
    INJECTION_COLUMN_PREFIX,
    POSTMORTEM_INJECTION_COLUMN_PREFIX,
)

# A batch is written once it holds this many rows or this many bytes of scratch
# lines, whichever comes first. The byte bound keeps a table of long briefings from
# holding thousands of them at once.
_BATCH_ROWS = 5000
_BATCH_BYTES = 64 * 1024 * 1024


def is_text_column(column: str) -> bool:
    """Whether ``column`` holds identifiers or free text, so is text whatever its cells hold."""
    return column in _TEXT_COLUMNS or column.startswith(_TEXT_COLUMN_PREFIXES)


def empty_column_kind(column: str) -> ColumnKind:
    """The kind of ``column`` when no row filled it: a number for scores and round counts."""
    if column.startswith(METRIC_COLUMN_PREFIX):
        return ColumnKind.FLOAT64
    if column.startswith(METRIC_ROUNDS_COLUMN_PREFIX):
        return ColumnKind.INT64
    return ColumnKind.STRING


def write_frame_as_parquet(
    frame: CsvFrame,
    table_dir: Path,
    scratch_dir: Path,
    canary: str | None,
    shard_bytes: int | None,
) -> ParquetTableTally:
    """Write ``frame`` as Parquet files named after it under ``table_dir``.

    ``canary``, when given, goes into each file's schema metadata. ``shard_bytes``
    splits the table into several files; ``None`` writes one.
    """
    scratch_path = scratch_dir / f"{frame.name}.jsonl"
    kinds = _stream_to_scratch_file(frame=frame, scratch_path=scratch_path)
    schema = pa.schema([(column, arrow_type(kind=kind)) for column, kind in kinds.items()])
    writer = ShardedParquetWriter(
        table_dir=table_dir,
        name=frame.name,
        schema=schema,
        canary=canary,
        shard_bytes=shard_bytes,
    )
    column_kinds = list(kinds.values())
    batch: list[list[str]] = []
    batch_bytes = 0
    with scratch_path.open("rb") as handle:
        for line in handle:
            batch.append(orjson.loads(line))
            batch_bytes += len(line)
            if len(batch) >= _BATCH_ROWS or batch_bytes >= _BATCH_BYTES:
                writer.write(table=_typed_table(rows=batch, kinds=column_kinds, schema=schema))
                batch = []
                batch_bytes = 0
    if batch:
        writer.write(table=_typed_table(rows=batch, kinds=column_kinds, schema=schema))
    scratch_path.unlink()
    return writer.close()


def _stream_to_scratch_file(frame: CsvFrame, scratch_path: Path) -> dict[str, ColumnKind]:
    """Write the frame's rows to ``scratch_path`` and return each column's kind."""
    text_columns = frozenset(column for column in frame.header if is_text_column(column=column))
    tracker = ColumnKindTracker(
        header=frame.header,
        text_columns=text_columns,
        empty_column_kinds={column: empty_column_kind(column=column) for column in frame.header},
    )
    with scratch_path.open("wb") as handle:
        for row in frame.rows:
            tracker.observe(row=row)
            handle.write(orjson.dumps(row) + b"\n")
    return tracker.kinds()


def _typed_table(rows: list[list[str]], kinds: list[ColumnKind], schema: pa.Schema) -> pa.Table:
    """One batch of rows as an Arrow table, each cell converted to its column's type."""
    columns = [
        [typed_cell(cell=row[index], kind=kind) for row in rows] for index, kind in enumerate(kinds)
    ]
    table: pa.Table = pa.Table.from_arrays(
        [pa.array(values, type=field.type) for values, field in zip(columns, schema, strict=True)],
        schema=schema,
    )
    return table
