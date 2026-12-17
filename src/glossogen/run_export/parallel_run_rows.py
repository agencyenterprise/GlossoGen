"""Building a table's rows one run at a time in worker processes, in run order.

The message and round-context tables read every run's event log, and that
reading is most of an export's time: measured over 500 veyru runs, 5.3s of
building rows against 0.8s to 1.8s of writing them. Row building is pure Python,
so threads would share one core; worker processes each get their own.

Each run's rows are built in a worker and sent back whole, and the parent yields
them in the order of the records, so the table is the same as a serial build. For
a CSV file the worker also encodes them, and sends back bytes.
Only a bounded number of runs are in flight at once, so a large export holds a
few dozen runs' rows in memory, not all of them.

Workers are spawned, not forked: a fork of the server would copy its event loop
and threads. Spawning costs each worker an import of glossogen and its scenario
catalog, 2s to 3s measured on a laptop, so a selection smaller than
``PARALLEL_FROM_RUN_COUNT`` is built in the calling process. On the same laptop,
8 workers built the message table for 600 veyru runs in 5.8s against 4.1s in one
process, and for 1,000 runs in 6.7s against 9.5s.
"""

import multiprocessing
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor
from functools import partial
from typing import NamedTuple

from glossogen.run_export.csv_row_encoding import encode_csv_rows
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.run_counter import RunCounter
from glossogen.scenario_contract.scenario_sources import (
    child_catalog_setup,
    load_catalog_in_worker,
)

PARALLEL_FROM_RUN_COUNT = 1000
MAX_WORKER_PROCESSES = 8
_RUNS_IN_FLIGHT_PER_WORKER = 4

type RunRows = Callable[[ExportRunRecord], list[list[str]]]


class PerRunRows(NamedTuple):
    """A table whose rows are built one run at a time.

    ``run_rows`` builds one run's rows and must be picklable: a module-level
    function, or a ``functools.partial`` of one. ``worker_count`` is how many
    processes build them, 1 meaning the calling process. ``run_counter`` counts each
    run once the caller has taken its rows.
    """

    records: list[ExportRunRecord]
    run_rows: RunRows
    worker_count: int
    run_counter: RunCounter


class RunCsv(NamedTuple):
    """One run's rows encoded as CSV bytes, and how many rows they hold."""

    text: bytes
    row_count: int


def export_worker_count(run_count: int) -> int:
    """Return how many worker processes should build rows for ``run_count`` runs.

    1 means building in the calling process.
    """
    if run_count < PARALLEL_FROM_RUN_COUNT:
        return 1
    return max(1, min(MAX_WORKER_PROCESSES, multiprocessing.cpu_count()))


def rows_by_run(per_run: PerRunRows) -> Iterator[list[str]]:
    """Yield every run's rows in record order.

    Closing the iterator early cancels the runs not yet started.
    """
    built = _in_record_order(
        records=per_run.records, task=per_run.run_rows, worker_count=per_run.worker_count
    )
    for rows in per_run.run_counter.counted(runs=built):
        yield from rows


def csv_by_run(per_run: PerRunRows) -> Iterator[RunCsv]:
    """Yield every run's rows as CSV bytes, in record order, encoded where they were built.

    Encoding in the workers leaves the caller only the bytes to write: cleaning,
    quoting and encoding each cell is most of what writing a CSV costs.
    """
    encoded = _in_record_order(
        records=per_run.records,
        task=partial(run_csv, run_rows=per_run.run_rows),
        worker_count=per_run.worker_count,
    )
    yield from per_run.run_counter.counted(runs=encoded)


def run_csv(record: ExportRunRecord, run_rows: RunRows) -> RunCsv:
    """Build one run's rows and encode them as CSV."""
    rows = run_rows(record)
    return RunCsv(text=encode_csv_rows(rows=rows), row_count=len(rows))


def _in_record_order[T](
    records: list[ExportRunRecord],
    task: Callable[[ExportRunRecord], T],
    worker_count: int,
) -> Iterator[T]:
    """Yield ``task(record)`` for each record, in order, run by ``worker_count`` processes."""
    if worker_count < 2:
        for record in records:
            yield task(record)
        return

    pool = ProcessPoolExecutor(
        max_workers=worker_count,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=load_catalog_in_worker,
        initargs=(child_catalog_setup(),),
    )
    try:
        yield from _ordered_results(
            pool=pool,
            records=records,
            task=task,
            in_flight=worker_count * _RUNS_IN_FLIGHT_PER_WORKER,
        )
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _ordered_results[T](
    pool: ProcessPoolExecutor,
    records: list[ExportRunRecord],
    task: Callable[[ExportRunRecord], T],
    in_flight: int,
) -> Iterator[T]:
    """Keep up to ``in_flight`` runs submitted, yielding each result in record order."""
    remaining = iter(records)
    pending: deque[Future[T]] = deque()
    for record in remaining:
        pending.append(pool.submit(task, record))
        if len(pending) >= in_flight:
            break
    while pending:
        result = pending.popleft().result()
        following = next(remaining, None)
        if following is not None:
            pending.append(pool.submit(task, following))
        yield result
