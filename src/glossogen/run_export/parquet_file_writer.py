"""The settings every Parquet file of the export is written with.

Row groups are kept small, and each file carries a page index, because the Hugging
Face dataset viewer reads a file's first row group to preview it and refuses one that
is too large. Pages are compressed with zstd.
"""

from pathlib import Path
from typing import IO

import pyarrow as pa
import pyarrow.parquet as pq

ROW_GROUP_ROWS = 1000


def open_parquet_writer(where: Path | IO[bytes], schema: pa.Schema) -> pq.ParquetWriter:
    """Open a Parquet writer with the export's settings, to a path or a stream."""
    return pq.ParquetWriter(
        where=where,
        schema=schema,
        compression="zstd",
        write_page_index=True,
    )
