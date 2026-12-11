"""Holding the published benchmark in memory between requests.

The snapshot is re-read from the store once its read is older than a short window,
so a republish reaches the page without a server restart. A run's detail is built
from its stored event log on the first request for it, then kept for as long as
the snapshot that lists it stays published. A snapshot with a new ``published_at``
drops every kept run. The kept runs are bounded in number; the least recently
requested one is dropped first.

Two requests that miss on one run at the same moment both build it. The work is
the same and the second result replaces the first.

Time is a parameter rather than something read here, so a test states what "later"
means instead of waiting for it.
"""

from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import NamedTuple

from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import BenchmarkStore
from glossogen.server.runs.models import PublicRunDetailResponse

SNAPSHOT_TTL_SECONDS = 30.0
"""How long a read of the snapshot is reused before the store is asked again."""

MAX_CACHED_RUNS = 128
"""How many built run details are kept, enough for every run of a published benchmark."""


class SnapshotRead(NamedTuple):
    """The snapshot as last read from the store, ``None`` when none was published, and when."""

    snapshot: BenchmarkSnapshot | None
    read_at: float


class PublishedBenchmarkCache:
    """The store's snapshot, re-read after a short window, and the run details built so far."""

    def __init__(self, store: BenchmarkStore, snapshot_ttl_seconds: float, max_runs: int) -> None:
        self._store = store
        self._snapshot_ttl_seconds = snapshot_ttl_seconds
        self._max_runs = max_runs
        self._snapshot_read: SnapshotRead | None = None
        self._runs_published_at: datetime | None = None
        self._runs: OrderedDict[str, PublicRunDetailResponse] = OrderedDict()

    @property
    def store(self) -> BenchmarkStore:
        """The store the cache reads from."""
        return self._store

    async def snapshot(self, now: float) -> BenchmarkSnapshot | None:
        """Return the published snapshot, reading the store when the last read is too old."""
        last_read = self._snapshot_read
        if last_read is None or now - last_read.read_at >= self._snapshot_ttl_seconds:
            last_read = SnapshotRead(snapshot=await self._store.read_snapshot(), read_at=now)
            self._snapshot_read = last_read
        return last_read.snapshot

    async def run_detail(
        self,
        run_id: str,
        published_at: datetime,
        build: Callable[[], Awaitable[PublicRunDetailResponse | None]],
    ) -> PublicRunDetailResponse | None:
        """Return the run's detail, calling ``build`` when it is not kept for this snapshot.

        ``build`` returns ``None`` when the run cannot be built; that answer is not kept.
        """
        if self._runs_published_at != published_at:
            self._runs.clear()
            self._runs_published_at = published_at
        kept = self._runs.get(run_id)
        if kept is not None:
            self._runs.move_to_end(run_id)
            return kept
        built = await build()
        if built is None or self._runs_published_at != published_at:
            # Not kept: unbuildable, or a newer snapshot arrived while it was built.
            return built
        self._runs[run_id] = built
        while len(self._runs) > self._max_runs:
            self._runs.popitem(last=False)
        return built
