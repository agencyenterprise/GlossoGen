"""Writing one table as numbered Parquet files under a directory.

A table is split into several files once it grows past a size, so that no file is too
large to upload or to download in one piece. Row groups are kept small, and each file
carries a page index, because the Hugging Face dataset viewer reads a file's first row
group to preview it and refuses one that is too large.

Every file's schema metadata carries the dataset's canary string.
"""

from pathlib import Path
from typing import NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq

# Uncompressed Arrow bytes per file, before Parquet compresses them.
_SHARD_BYTES = 512 * 1024 * 1024
_ROW_GROUP_ROWS = 1000
CANARY_METADATA_KEY = "canary"


class ParquetTableTally(NamedTuple):
    """What one table's write produced."""

    row_count: int
    files: list[Path]


class ShardedParquetWriter:
    """Appends tables to ``<table_dir>/<name>-NNNNN.parquet``, opening a new file past a size."""

    def __init__(self, table_dir: Path, name: str, schema: pa.Schema, canary: str) -> None:
        self._table_dir = table_dir
        self._name = name
        self._schema = schema.with_metadata({CANARY_METADATA_KEY: canary})
        self._writer: pq.ParquetWriter | None = None
        self._shard_bytes = 0
        self._row_count = 0
        self._files: list[Path] = []

    def write(self, table: pa.Table) -> None:
        """Append ``table``, which must have this writer's columns, to the current file."""
        if table.num_rows == 0:
            return
        writer = self._writer
        if writer is None or self._shard_bytes >= _SHARD_BYTES:
            writer = self._open_next_file()
        writer.write_table(  # pyright: ignore[reportUnknownMemberType]
            table=table.cast(self._schema), row_group_size=_ROW_GROUP_ROWS
        )
        self._shard_bytes += table.nbytes
        self._row_count += table.num_rows

    def close(self) -> ParquetTableTally:
        """Close the open file and return what was written.

        A table with no rows still gets one empty file, so the dataset card's
        configuration names a path that exists and the table's columns are on record.
        """
        writer = self._writer
        if writer is None:
            writer = self._open_next_file()
        writer.close()
        self._writer = None
        return ParquetTableTally(row_count=self._row_count, files=self._files)

    def _open_next_file(self) -> pq.ParquetWriter:
        """Close the current file, if any, and open and return the next numbered one."""
        if self._writer is not None:
            self._writer.close()
        self._table_dir.mkdir(parents=True, exist_ok=True)
        path = self._table_dir / f"{self._name}-{len(self._files):05d}.parquet"
        writer = pq.ParquetWriter(
            where=path,
            schema=self._schema,
            compression="zstd",
            write_page_index=True,
        )
        self._writer = writer
        self._files.append(path)
        self._shard_bytes = 0
        return writer
