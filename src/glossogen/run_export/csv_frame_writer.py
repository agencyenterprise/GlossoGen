"""Writing one frame as CSV bytes into an open binary stream.

The bytes come from :func:`~glossogen.run_export.csv_row_encoding.encode_csv_rows`,
which says how cells are encoded. A frame built one run at a time is encoded run by
run where it was built, in worker processes for a large selection; any other frame
is encoded here a few hundred rows at a time.

Writing straight to the destination, rather than through a `TextIOWrapper`, keeps
every write in the caller's sight, and the caller is watching how far the
destination has grown. It also leaves the destination as anything with a `write`:
a file, a `BytesIO`, or an open zip entry.
"""

from collections.abc import Callable
from itertools import batched
from typing import IO

from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.csv_row_encoding import encode_csv_rows
from glossogen.run_export.parallel_run_rows import csv_by_run

# Checking on every row would stat the destination hundreds of thousands of
# times; a few hundred rows of overshoot past the ceiling costs nothing.
_CHECK_EVERY_ROWS = 500


def write_frame(
    frame: CsvFrame,
    destination: IO[bytes],
    check: Callable[[], None] | None,
) -> tuple[int, int]:
    """Write ``frame`` as CSV and return its row count and byte count.

    Rows are consumed a run or a few hundred rows at a time, so a frame with
    hundreds of thousands of rows never accumulates in memory.

    ``check`` is called after each run or every few hundred rows, and once at the
    end, and is expected to raise if the export has grown too large or was
    cancelled. It takes no argument because the caller decides what to measure: the
    byte count returned here is uncompressed, which is not what a zip delivers.
    """
    written = destination.write(encode_csv_rows(rows=[list(frame.header)]))
    row_count = 0
    if frame.per_run is not None:
        for run in csv_by_run(per_run=frame.per_run):
            written += destination.write(run.text)
            row_count += run.row_count
            if check is not None:
                check()
    else:
        for batch in batched(frame.rows, _CHECK_EVERY_ROWS):
            written += destination.write(encode_csv_rows(rows=batch))
            row_count += len(batch)
            if check is not None:
                check()
    if check is not None:
        check()
    return (row_count, written)
