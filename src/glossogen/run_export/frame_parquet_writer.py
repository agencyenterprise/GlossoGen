"""Writing one of the export's tables as typed Parquet.

A table's rows arrive as a stream of text cells. The fixed columns of the run, round,
agent and message tables declare their type. Every other column's type is known only
once every row has been read. The rows are therefore streamed once into a scratch
file, one JSON array per row, while each column's kind is tracked. That file is then
read back in batches, each cell converted to its column's type, and written as
Parquet. Neither pass holds the table in memory.

A declared column starts at its declared kind, a metric score at float and a metric's
round count at integer; the cells can still widen it. Briefings, metric notes and the
per-agent identity columns are always text. A run column, such as a knob, label or
lineage column, starts at the kind :func:`run_column_kinds` read from every selected
run, so it has one type in every table of an export, including a table where no row
fills it. Any other column takes the narrowest kind its cells allow, and a column with
no value at all is text.

The scratch file is an anonymous temporary file that keeps text verbatim. An empty
cell is written as a null, except in a message's text columns, where it is an empty
message.
"""

import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import datetime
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
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.lineage_columns import DERIVATION_TYPE_COLUMN
from glossogen.run_export.message_level_frame import MESSAGE_COLUMN_KINDS, MESSAGE_TEXT_COLUMNS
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
from glossogen.run_export.run_context_columns import run_context_cells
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

# Columns whose empty cell is an empty string rather than a null.
_EMPTY_TEXT_COLUMNS = frozenset(MESSAGE_TEXT_COLUMNS)

# A batch is written once it holds this many rows or this many bytes of scratch
# lines, whichever comes first. The byte bound keeps a table of long briefings from
# holding thousands of them at once.
_BATCH_ROWS = 5000
_BATCH_BYTES = 64 * 1024 * 1024

# How often the scratch pass reports its size, in rows.
_SCRATCH_CHECK_EVERY_ROWS = 500


class DuplicateColumnError(ValueError):
    """Raised when a table names a column more than once, which Parquet cannot hold."""


def run_column_kinds(records: Iterable[ExportRunRecord]) -> dict[str, ColumnKind]:
    """Each run column's kind, read from every run's cells, for every table to share.

    A column no run fills is left out, so each table types it as text.
    """
    kinds: dict[str, ColumnKind | None] = {}
    for record in records:
        for column, cell in run_context_cells(summary=record.summary).items():
            if column not in kinds:
                kinds[column] = _starting_kind(column=column, run_kinds={})
            current = kinds[column]
            if cell == "" or current == ColumnKind.STRING:
                continue
            kinds[column] = merged_kind(current=current, cell_kind=kind_of_cell(cell=cell))
    return {column: kind for column, kind in kinds.items() if kind is not None}


def write_frame_as_parquet(
    frame: CsvFrame,
    destination: IO[bytes],
    run_kinds: Mapping[str, ColumnKind],
    check: Callable[[], None] | None,
    scratch_check: Callable[[int], None] | None,
) -> int:
    """Write ``frame`` as one Parquet file into ``destination`` and return its row count.

    ``run_kinds`` is :func:`run_column_kinds` over the export's runs. ``scratch_check``
    is called with the scratch file's size every few hundred rows of the first pass, and
    ``check`` after each batch of the second. Each raises to stop the write: the
    scratch check past the scratch ceiling, the other when the export job is
    cancelled. ``None`` writes without that check.
    """
    _check_unique_columns(frame=frame)
    with tempfile.TemporaryFile() as scratch:
        kinds = _stream_to_scratch_file(
            frame=frame, scratch=scratch, run_kinds=run_kinds, scratch_check=scratch_check
        )
        keeps_empty = [column in _EMPTY_TEXT_COLUMNS for column in frame.header]
        scratch.seek(0)
        schema = pa.schema(
            [
                (column, arrow_type(kind=kind))
                for column, kind in zip(frame.header, kinds, strict=True)
            ]
        )
        row_count = 0
        with open_parquet_writer(where=destination, schema=schema) as writer:
            for batch in _typed_batches(
                scratch=scratch, kinds=kinds, keeps_empty=keeps_empty, schema=schema
            ):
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


def _starting_kind(column: str, run_kinds: Mapping[str, ColumnKind]) -> ColumnKind | None:
    """The kind ``column`` has before any cell is read; ``None`` when its cells decide."""
    declared = _DECLARED_KINDS.get(column)
    if declared is not None:
        return declared
    if column.startswith(_TEXT_COLUMN_PREFIXES):
        return ColumnKind.STRING
    run_kind = run_kinds.get(column)
    if run_kind is not None:
        return run_kind
    if column.startswith(METRIC_COLUMN_PREFIX):
        return ColumnKind.FLOAT64
    if column.startswith(METRIC_ROUNDS_COLUMN_PREFIX):
        return ColumnKind.INT64
    return None


def _stream_to_scratch_file(
    frame: CsvFrame,
    scratch: IO[bytes],
    run_kinds: Mapping[str, ColumnKind],
    scratch_check: Callable[[int], None] | None,
) -> list[ColumnKind]:
    """Write the frame's rows to ``scratch`` and return each column's kind, in order."""
    kinds = [_starting_kind(column=column, run_kinds=run_kinds) for column in frame.header]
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
    keeps_empty: list[bool],
    schema: pa.Schema,
) -> Iterator[pa.Table]:
    """Read the scratch file back as Arrow tables of typed cells."""
    batch: list[list[str]] = []
    batch_bytes = 0
    for line in scratch:
        batch.append(orjson.loads(line))
        batch_bytes += len(line)
        if len(batch) >= _BATCH_ROWS or batch_bytes >= _BATCH_BYTES:
            yield _typed_table(rows=batch, kinds=kinds, keeps_empty=keeps_empty, schema=schema)
            batch = []
            batch_bytes = 0
    if batch:
        yield _typed_table(rows=batch, kinds=kinds, keeps_empty=keeps_empty, schema=schema)


def _typed_table(
    rows: list[list[str]],
    kinds: list[ColumnKind],
    keeps_empty: list[bool],
    schema: pa.Schema,
) -> pa.Table:
    """One batch of rows as an Arrow table, each cell converted to its column's type.

    A column marked in ``keeps_empty`` is text whose cells are written as they are.
    """
    columns: list[list[bool | int | float | datetime | str | None]] = []
    for index, kind in enumerate(kinds):
        if keeps_empty[index]:
            columns.append([row[index] for row in rows])
        else:
            columns.append([typed_cell(cell=row[index], kind=kind) for row in rows])
    table: pa.Table = pa.Table.from_arrays(
        [pa.array(values, type=field.type) for values, field in zip(columns, schema, strict=True)],
        schema=schema,
    )
    return table
