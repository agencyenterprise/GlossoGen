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

The scratch file is an anonymous temporary file that keeps text verbatim. An empty
cell is written as a null.
"""

import tempfile
from collections.abc import Callable, Iterator
from typing import IO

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
from glossogen.run_export.parquet_file_writer import ROW_GROUP_ROWS, open_parquet_writer
from glossogen.run_export.round_context_frame import (
    INJECTION_COLUMN_PREFIX,
    POSTMORTEM_INJECTION_COLUMN_PREFIX,
)
from glossogen.run_export.round_level_frame import ROUND_NUMBER_COLUMN
from glossogen.run_export.run_metadata_columns import RUN_METADATA_COLUMN_KINDS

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

# How often the scratch pass reports its size, in rows.
_SCRATCH_CHECK_EVERY_ROWS = 500


class DuplicateColumnError(ValueError):
    """Raised when a table names a column more than once, which Parquet cannot hold."""


def write_frame_as_parquet(
    frame: CsvFrame,
    destination: IO[bytes],
    check: Callable[[], None] | None,
    scratch_check: Callable[[int], None] | None,
) -> int:
    """Write ``frame`` as one Parquet file into ``destination`` and return its row count.

    ``scratch_check`` is called with the scratch file's size every few hundred rows of
    the first pass, and ``check`` after each batch of the second. Each is expected to
    raise if the export has grown too large; ``None`` writes without that ceiling.
    """
    _check_unique_columns(frame=frame)
    with tempfile.TemporaryFile() as scratch:
        kinds = _stream_to_scratch_file(frame=frame, scratch=scratch, scratch_check=scratch_check)
        scratch.seek(0)
        schema = pa.schema(
            [
                (column, arrow_type(kind=kind))
                for column, kind in zip(frame.header, kinds, strict=True)
            ]
        )
        row_count = 0
        with open_parquet_writer(where=destination, schema=schema) as writer:
            for batch in _typed_batches(scratch=scratch, kinds=kinds, schema=schema):
                writer.write_table(table=batch, row_group_size=ROW_GROUP_ROWS)
                row_count += batch.num_rows
                if check is not None:
                    check()
    return row_count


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


def _stream_to_scratch_file(
    frame: CsvFrame,
    scratch: IO[bytes],
    scratch_check: Callable[[int], None] | None,
) -> list[ColumnKind]:
    """Write the frame's rows to ``scratch`` and return each column's kind, in order."""
    kinds = [_starting_kind(column=column) for column in frame.header]
    for row_count, row in enumerate(frame.rows, start=1):
        for index, cell in enumerate(row):
            if cell == "" or kinds[index] == ColumnKind.STRING:
                continue
            kinds[index] = merged_kind(current=kinds[index], cell_kind=kind_of_cell(cell=cell))
        scratch.write(orjson.dumps(row) + b"\n")
        if scratch_check is not None and row_count % _SCRATCH_CHECK_EVERY_ROWS == 0:
            scratch_check(scratch.tell())
    if scratch_check is not None:
        scratch_check(scratch.tell())
    return [_kind_or_text(kind=kind) for kind in kinds]


def _kind_or_text(kind: ColumnKind | None) -> ColumnKind:
    """A column's final kind: text when nothing gave it one."""
    if kind is None:
        return ColumnKind.STRING
    return kind


def _typed_batches(
    scratch: IO[bytes],
    kinds: list[ColumnKind],
    schema: pa.Schema,
) -> Iterator[pa.Table]:
    """Read the scratch file back as Arrow tables of typed cells."""
    batch: list[list[str]] = []
    batch_bytes = 0
    for line in scratch:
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
