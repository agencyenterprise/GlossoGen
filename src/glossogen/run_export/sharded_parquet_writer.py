"""Writing one table as Parquet files under a directory.

A table that fits in one file is written as ``<name>.parquet``. Given a size, a larger
one is split into ``<name>-NNNNN.parquet`` files, so that no file is too large to
upload in one piece. Row groups are kept small, and each file carries a page index,
because the Hugging Face dataset viewer reads a file's first row group to preview it
and refuses one that is too large.

When a canary string is given, every file's schema metadata carries it.
"""

from pathlib import Path
from typing import NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq

_ROW_GROUP_ROWS = 1000
CANARY_METADATA_KEY = "canary"


class ParquetTableTally(NamedTuple):
    """What one table's write produced."""

    row_count: int
    files: list[Path]


class ShardedParquetWriter:
    """Appends tables to numbered files under ``table_dir``, opening a new file past a size.

    ``close`` renames a lone file to ``<name>.parquet``.
    """

    def __init__(
        self,
        table_dir: Path,
        name: str,
        schema: pa.Schema,
        canary: str | None,
        shard_bytes: int | None,
    ) -> None:
        """``shard_bytes`` counts uncompressed Arrow bytes per file; ``None`` writes one file."""
        self._table_dir = table_dir
        self._max_shard_bytes = shard_bytes
        self._name = name
        self._schema = schema
        if canary is not None:
            self._schema = schema.with_metadata(  # pyright: ignore[reportUnknownMemberType]
                {CANARY_METADATA_KEY: canary}
            )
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
        writer.write_table(table=table.cast(self._schema), row_group_size=_ROW_GROUP_ROWS)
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
