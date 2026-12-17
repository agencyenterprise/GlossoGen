"""A count of the runs an export has read so far, for reporting its progress."""

from collections.abc import Iterable, Iterator


class RunCounter:
    """How many runs a table or an archive has read.

    The build thread adds to it and the server's event loop reads it while the job is
    polled. An int assignment is atomic under the GIL, so neither side needs a lock.
    """

    def __init__(self) -> None:
        self.runs_read = 0

    def count_run(self) -> None:
        """Record that one more run has been read."""
        self.runs_read += 1

    def counted[T](self, runs: Iterable[T]) -> Iterator[T]:
        """Yield each run, and count it once the loop that took it asks for the next.

        A loop body that skips a run with ``continue`` still counts it.
        """
        for run in runs:
            yield run
            self.count_run()
