"""Writing one frame as CSV bytes into an open binary stream.

The bytes come from :func:`~glossogen.run_export.csv_row_encoding.encode_csv_rows`,
which says how cells are encoded. A frame built one run at a time is encoded run by
run where it was built, in worker processes for a large selection; any other frame
is encoded here a few hundred rows at a time.

The bytes go straight to the destination, so the destination can be anything with a
`write`: a file, a `BytesIO`, or an open zip entry.
"""

from collections.abc import Callable
from itertools import batched
from typing import IO

from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.csv_row_encoding import encode_csv_rows
from glossogen.run_export.parallel_run_rows import csv_by_run

# The check runs every few hundred rows rather than on every row, which is soon
# enough for a cancelled export to stop.
_CHECK_EVERY_ROWS = 500


def write_frame(
    frame: CsvFrame,
    destination: IO[bytes],
    check: Callable[[], None] | None,
) -> int:
    """Write ``frame`` as CSV and return its row count.

    Rows are consumed a run or a few hundred rows at a time, so a frame with
    hundreds of thousands of rows never accumulates in memory.

    ``check`` is called after each run or every few hundred rows, and once at the
    end, and raises to stop the write, as when the export job is cancelled.
    """
    destination.write(encode_csv_rows(rows=[list(frame.header)]))
    row_count = 0
    if frame.per_run is not None:
        for run in csv_by_run(per_run=frame.per_run):
            destination.write(run.text)
            row_count += run.row_count
            if check is not None:
                check()
    else:
        for batch in batched(frame.rows, _CHECK_EVERY_ROWS):
            destination.write(encode_csv_rows(rows=batch))
            row_count += len(batch)
            if check is not None:
                check()
    if check is not None:
        check()
    return row_count
