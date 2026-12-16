"""Writing one table as Parquet files under a directory.

A table that fits in one file is written as ``<name>.parquet``. Given a size, a larger
one is split into ``<name>-NNNNN.parquet`` files, so that no file is too large to
upload in one piece. Row groups are kept small, and each file carries a page index,
because the Hugging Face dataset viewer reads a file's first row group to preview it
and refuses one that is too large.
"""

from pathlib import Path
from typing import IO, NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq

ROW_GROUP_ROWS = 1000


class ParquetTableTally(NamedTuple):
    """What one table's write produced."""

    row_count: int
    files: list[Path]


def open_parquet_writer(where: Path | IO[bytes], schema: pa.Schema) -> pq.ParquetWriter:
    """Open a zstd-compressed Parquet writer with a page index, to a path or a stream."""
    return pq.ParquetWriter(
        where=where,
        schema=schema,
        compression="zstd",
        write_page_index=True,
    )


class ShardedParquetWriter:
    """Appends tables to numbered files under ``table_dir``, opening a new file past a size.

    ``close`` renames a lone file to ``<name>.parquet``.
    """

    def __init__(
        self,
        table_dir: Path,
        name: str,
        schema: pa.Schema,
        shard_bytes: int | None,
    ) -> None:
        """``shard_bytes`` counts uncompressed Arrow bytes per file; ``None`` writes one file."""
        self._table_dir = table_dir
        self._max_shard_bytes = shard_bytes
        self._name = name
        self._schema = schema
        self._writer: pq.ParquetWriter | None = None
        self._shard_bytes = 0
        self._row_count = 0
        self._files: list[Path] = []

    def write(self, table: pa.Table) -> None:
        """Append ``table``, which must have this writer's columns, to the current file."""
        if table.num_rows == 0:
            return
        writer = self._writer
        if writer is None or self._file_is_full():
            writer = self._open_next_file()
        writer.write_table(table=table.cast(self._schema), row_group_size=ROW_GROUP_ROWS)
        self._shard_bytes += table.nbytes
        self._row_count += table.num_rows

    def close(self) -> ParquetTableTally:
        """Close the open file and return what was written.

        A table with no rows still gets one empty file, so a dataset card's
        configuration names a path that exists and the table's columns are on record.
        """
        writer = self._writer
        if writer is None:
            writer = self._open_next_file()
        writer.close()
        self._writer = None
        if len(self._files) == 1:
            self._files = [self._files[0].rename(self._table_dir / f"{self._name}.parquet")]
        return ParquetTableTally(row_count=self._row_count, files=self._files)

    def discard(self) -> None:
        """Close the open file and delete every file this writer started."""
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        for path in self._files:
            path.unlink(missing_ok=True)
        self._files = []

    def _file_is_full(self) -> bool:
        """Whether the open file has reached the size past which a new one starts."""
        if self._max_shard_bytes is None:
            return False
        return self._shard_bytes >= self._max_shard_bytes

    def _open_next_file(self) -> pq.ParquetWriter:
        """Close the current file, if any, and open and return the next numbered one."""
        if self._writer is not None:
            self._writer.close()
        self._table_dir.mkdir(parents=True, exist_ok=True)
        path = self._table_dir / f"{self._name}-{len(self._files):05d}.parquet"
        writer = open_parquet_writer(where=path, schema=self._schema)
        self._writer = writer
        self._files.append(path)
        self._shard_bytes = 0
        return writer
