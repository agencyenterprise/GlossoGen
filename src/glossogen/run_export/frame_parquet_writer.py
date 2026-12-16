"""Writing one of the export's tables as typed Parquet.

A table's rows arrive as a stream of text cells. The fixed columns of the run, round,
agent and message tables declare their type. Every other column's type is known only
once every row has been read. The rows are therefore streamed once into a scratch
file, one JSON array per row, while each column's kind is tracked. That file is then
read back in batches, each cell converted to its column's type, and written as
Parquet. Neither pass holds the table in memory.

A declared column starts at its declared kind, a metric score at float and a metric's
round count at integer; the cells can still widen it. Briefings, metric notes and the
per-agent identity columns are always text. Any other column takes the narrowest kind
its cells allow, and a column with no value at all is text.

The scratch file keeps text verbatim. An empty cell is written as a null.
"""

import logging
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, NamedTuple

import orjson
import pyarrow as pa

from glossogen.run_export.agent_identity_columns import (
    AGENT_MODEL_COLUMN_PREFIX,
    AGENT_PROVIDER_COLUMN_PREFIX,
    AGENT_ROLE_COLUMN_PREFIX,
)
from glossogen.run_export.agent_level_frame import AGENT_COLUMN_KINDS
from glossogen.run_export.column_kinds import (
    ColumnKind,
    arrow_type,
    kind_of_cell,
    merged_kind,
    typed_cell,
)
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.lineage_columns import DERIVATION_TYPE_COLUMN
from glossogen.run_export.message_level_frame import MESSAGE_COLUMN_KINDS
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
from glossogen.run_export.round_level_frame import ROUND_NUMBER_COLUMN
from glossogen.run_export.run_metadata_columns import RUN_METADATA_COLUMN_KINDS
from glossogen.run_export.sharded_parquet_writer import (
    ROW_GROUP_ROWS,
    ParquetTableTally,
    ShardedParquetWriter,
    open_parquet_writer,
)

logger = logging.getLogger(__name__)

_DECLARED_KINDS: dict[str, ColumnKind] = {
    **RUN_METADATA_COLUMN_KINDS,
    DERIVATION_TYPE_COLUMN: ColumnKind.STRING,
    ROUND_NUMBER_COLUMN: ColumnKind.INT64,
    **AGENT_COLUMN_KINDS,
    **MESSAGE_COLUMN_KINDS,
}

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


class DuplicateColumnError(ValueError):
    """Raised when a table names a column more than once, which Parquet cannot hold."""


class _TypedFrame(NamedTuple):
    """A table's Parquet schema and its rows as typed Arrow batches."""

    schema: pa.Schema
    batches: Iterator[pa.Table]


def write_frame_as_parquet(
    frame: CsvFrame,
    table_dir: Path,
    scratch_dir: Path,
    shard_bytes: int | None,
) -> ParquetTableTally:
    """Write ``frame`` as Parquet files named after it under ``table_dir``.

    ``shard_bytes`` splits the table into several files; ``None`` writes one. A failed
    write deletes the files it started.
    """
    with _typed_frame(frame=frame, scratch_dir=scratch_dir) as typed:
        writer = ShardedParquetWriter(
            table_dir=table_dir,
            name=frame.name,
            schema=typed.schema,
            shard_bytes=shard_bytes,
        )
        try:
            for batch in typed.batches:
                writer.write(table=batch)
            return writer.close()
        except BaseException:
            logger.exception("Writing %s as Parquet failed; deleting its files", frame.name)
            writer.discard()
            raise


def write_frame_to_stream(
    frame: CsvFrame,
    sink: IO[bytes],
    scratch_dir: Path,
    check: Callable[[], None],
) -> int:
    """Write ``frame`` as one Parquet file into ``sink`` and return its row count.

    ``check`` is called after each batch, and is expected to raise if the delivery
    has grown too large.
    """
    row_count = 0
    with (
        _typed_frame(frame=frame, scratch_dir=scratch_dir) as typed,
        open_parquet_writer(where=sink, schema=typed.schema) as writer,
    ):
        for batch in typed.batches:
            writer.write_table(table=batch, row_group_size=ROW_GROUP_ROWS)
            row_count += batch.num_rows
            check()
    return row_count


@contextmanager
def _typed_frame(frame: CsvFrame, scratch_dir: Path) -> Generator[_TypedFrame]:
    """Read ``frame`` once to type its columns, then yield its rows as typed batches."""
    _check_unique_columns(frame=frame)
    scratch_path = scratch_dir / f"{frame.name}.jsonl"
    try:
        kinds = _stream_to_scratch_file(frame=frame, scratch_path=scratch_path)
        schema = pa.schema(
            [
                (column, arrow_type(kind=kind))
                for column, kind in zip(frame.header, kinds, strict=True)
            ]
        )
        yield _TypedFrame(
            schema=schema,
            batches=_typed_batches(scratch_path=scratch_path, kinds=kinds, schema=schema),
        )
    finally:
        scratch_path.unlink(missing_ok=True)


def _check_unique_columns(frame: CsvFrame) -> None:
    """Raise :class:`DuplicateColumnError` if ``frame`` names a column twice."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for column in frame.header:
        if column in seen:
            duplicates.append(column)
        seen.add(column)
    if duplicates:
        raise DuplicateColumnError(
            f"The {frame.name} table names these columns more than once: "
            f"{', '.join(duplicates)}. A Parquet file needs unique column names."
        )


def _starting_kind(column: str) -> ColumnKind | None:
    """The kind ``column`` has before any cell is read; ``None`` when its cells decide."""
    declared = _DECLARED_KINDS.get(column)
    if declared is not None:
        return declared
    if column.startswith(_TEXT_COLUMN_PREFIXES):
        return ColumnKind.STRING
    if column.startswith(METRIC_COLUMN_PREFIX):
        return ColumnKind.FLOAT64
    if column.startswith(METRIC_ROUNDS_COLUMN_PREFIX):
        return ColumnKind.INT64
    return None


def _stream_to_scratch_file(frame: CsvFrame, scratch_path: Path) -> list[ColumnKind]:
    """Write the frame's rows to ``scratch_path`` and return each column's kind, in order."""
    kinds = [_starting_kind(column=column) for column in frame.header]
    with scratch_path.open("wb") as handle:
        for row in frame.rows:
            for index, cell in enumerate(row):
                if cell == "" or kinds[index] == ColumnKind.STRING:
                    continue
                kinds[index] = merged_kind(current=kinds[index], cell_kind=kind_of_cell(cell=cell))
            handle.write(orjson.dumps(row) + b"\n")
    return [_kind_or_text(kind=kind) for kind in kinds]


def _kind_or_text(kind: ColumnKind | None) -> ColumnKind:
    """A column's final kind: text when nothing gave it one."""
    if kind is None:
        return ColumnKind.STRING
    return kind


def _typed_batches(
    scratch_path: Path,
    kinds: list[ColumnKind],
    schema: pa.Schema,
) -> Iterator[pa.Table]:
    """Read the scratch file back as Arrow tables of typed cells."""
    batch: list[list[str]] = []
    batch_bytes = 0
    with scratch_path.open("rb") as handle:
        for line in handle:
            batch.append(orjson.loads(line))
            batch_bytes += len(line)
            if len(batch) >= _BATCH_ROWS or batch_bytes >= _BATCH_BYTES:
                yield _typed_table(rows=batch, kinds=kinds, schema=schema)
                batch = []
                batch_bytes = 0
    if batch:
        yield _typed_table(rows=batch, kinds=kinds, schema=schema)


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
