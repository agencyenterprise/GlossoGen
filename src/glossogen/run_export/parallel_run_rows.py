"""Building a table's rows one run at a time in worker processes, in run order.

The message and round-context tables read every run's event log, and that
reading is most of an export's time: measured over 500 veyru runs, 5.3s of
building rows against 0.8s to 1.8s of writing them. Row building is pure Python,
so threads would share one core; worker processes each get their own.

Each run's rows are built in a worker and sent back whole, and the parent yields
them in the order of the records, so the table is the same as a serial build.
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
import os
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ProcessPoolExecutor

from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.scenario_contract.scenario_sources import (
    child_catalog_setup,
    load_catalog_in_worker,
)

PARALLEL_FROM_RUN_COUNT = 1000
MAX_WORKER_PROCESSES = 8
_RUNS_IN_FLIGHT_PER_WORKER = 4

type RunRows = Callable[[ExportRunRecord], list[list[str]]]


def export_worker_count(run_count: int) -> int:
    """Return how many worker processes should build rows for ``run_count`` runs.

    1 means building in the calling process.
    """
    if run_count < PARALLEL_FROM_RUN_COUNT:
        return 1
    available = os.process_cpu_count()
    if available is None:
        return 1
    return max(1, min(MAX_WORKER_PROCESSES, available))


def rows_by_run(
    records: list[ExportRunRecord],
    run_rows: RunRows,
    worker_count: int,
) -> Iterator[list[str]]:
    """Yield ``run_rows(record)`` for each record, in order, built by ``worker_count`` processes.

    ``run_rows`` must be picklable: a module-level function, or a
    ``functools.partial`` of one. Closing the iterator early cancels the runs not
    yet started.
    """
    if worker_count < 2:
        for record in records:
            yield from run_rows(record)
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
            run_rows=run_rows,
            in_flight=worker_count * _RUNS_IN_FLIGHT_PER_WORKER,
        )
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def _ordered_results(
    pool: ProcessPoolExecutor,
    records: list[ExportRunRecord],
    run_rows: RunRows,
    in_flight: int,
) -> Iterator[list[str]]:
    """Keep up to ``in_flight`` runs submitted, yielding each run's rows in record order."""
    remaining = iter(records)
    pending: deque[Future[list[list[str]]]] = deque()
    for record in remaining:
        pending.append(pool.submit(run_rows, record))
        if len(pending) >= in_flight:
            break
    while pending:
        rows = pending.popleft().result()
        following = next(remaining, None)
        if following is not None:
            pending.append(pool.submit(run_rows, following))
        yield from rows
