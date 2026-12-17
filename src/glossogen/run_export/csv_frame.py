"""One CSV table, as a header plus a lazy stream of rows.

Rows are an iterator, not a list, because the long frames are large: a
few hundred runs times a few dozen metrics times the rounds each scored reaches
hundreds of thousands of rows. Held as a list they would sit in memory next to
the archive being written; streamed into an open zip entry they never accumulate.
"""

from collections.abc import Callable, Iterator
from typing import NamedTuple

from glossogen.run_export.parallel_run_rows import PerRunRows
from glossogen.run_export.run_counter import RunCounter


class CsvFrame(NamedTuple):
    """A named CSV table: its column names and its rows, in order.

    ``per_run`` is set for a table built one run at a time, so a CSV writer can have
    each run encoded where it was built. ``rows`` is the same table either way.
    ``run_counter`` counts the runs read so far, for a table that reads them one by
    one, and is None for a table that does not, such as the columns legend.
    """

    name: str
    header: list[str]
    rows: Iterator[list[str]]
    per_run: PerRunRows | None
    run_counter: RunCounter | None


def with_row_check(frame: CsvFrame, check: Callable[[], None]) -> CsvFrame:
    """Return ``frame`` with ``check`` called before each row is produced.

    ``check`` raises to stop the write, so a caller can stop a long build between
    rows. The rows themselves are unchanged. A CSV writer that encodes ``per_run``
    instead of reading ``rows`` does not call ``check`` from here.
    """

    def rows() -> Iterator[list[str]]:
        """Yield the frame's rows, checking before each."""
        for row in frame.rows:
            check()
            yield row

    return CsvFrame(
        name=frame.name,
        header=frame.header,
        rows=rows(),
        per_run=frame.per_run,
        run_counter=frame.run_counter,
    )
