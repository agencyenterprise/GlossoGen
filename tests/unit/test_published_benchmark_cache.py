"""The server's in-memory hold on the published benchmark: when it asks the store again.

Time is passed in, so each test states how much of it has passed.
"""

from datetime import UTC, datetime

from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import BenchmarkStore
from glossogen.server.public_benchmark.published_benchmark_cache import PublishedBenchmarkCache
from glossogen.server.runs.models import PublicRunDetailResponse

TTL_SECONDS = 30.0
FIRST_PUBLISHED_AT = datetime(2026, 12, 11, tzinfo=UTC)
REPUBLISHED_AT = datetime(2026, 12, 12, tzinfo=UTC)


def a_snapshot(published_at: datetime) -> BenchmarkSnapshot:
    return BenchmarkSnapshot(
        title="Benchmark", published_at=published_at, glossogen_commit="abc", settings=[]
    )


class CountingStore(BenchmarkStore):
    """A store holding one snapshot in memory that counts how often it is read."""

    def __init__(self, snapshot: BenchmarkSnapshot | None) -> None:
        self.snapshot = snapshot
        self.snapshot_reads = 0

    async def write_snapshot(self, snapshot: BenchmarkSnapshot) -> None:
        self.snapshot = snapshot

    async def read_snapshot(self) -> BenchmarkSnapshot | None:
        self.snapshot_reads += 1
        return self.snapshot

    async def write_event_log(self, run_id: PublishedRunId, content: bytes) -> None:
        raise NotImplementedError

    async def read_event_log(self, run_id: PublishedRunId) -> bytes | None:
        raise NotImplementedError

    def describe(self) -> str:
        return "memory"


class CountingBuilder:
    """Builds a run's detail, or nothing, and counts how often it was asked."""

    def __init__(self, builds_a_run: bool) -> None:
        self.builds_a_run = builds_a_run
        self.calls = 0

    async def __call__(self) -> PublicRunDetailResponse | None:
        self.calls += 1
        if not self.builds_a_run:
            return None
        return PublicRunDetailResponse.model_construct(run_id=f"veyru/{self.calls}")


def a_cache(store: CountingStore, max_runs: int) -> PublishedBenchmarkCache:
    return PublishedBenchmarkCache(store=store, snapshot_ttl_seconds=TTL_SECONDS, max_runs=max_runs)


async def test_the_snapshot_is_read_again_only_once_its_window_has_passed() -> None:
    store = CountingStore(snapshot=a_snapshot(published_at=FIRST_PUBLISHED_AT))
    cache = a_cache(store=store, max_runs=4)

    await cache.snapshot(now=0.0)
    await cache.snapshot(now=TTL_SECONDS - 1)
    assert store.snapshot_reads == 1

    await store.write_snapshot(snapshot=a_snapshot(published_at=REPUBLISHED_AT))
    republished = await cache.snapshot(now=TTL_SECONDS)

    assert store.snapshot_reads == 2
    assert republished is not None
    assert republished.published_at == REPUBLISHED_AT


async def test_no_published_snapshot_is_also_held_for_the_window() -> None:
    store = CountingStore(snapshot=None)
    cache = a_cache(store=store, max_runs=4)

    assert await cache.snapshot(now=0.0) is None
    assert await cache.snapshot(now=1.0) is None
    assert store.snapshot_reads == 1


async def test_a_run_is_built_once_per_published_snapshot() -> None:
    cache = a_cache(store=CountingStore(snapshot=None), max_runs=4)
    build = CountingBuilder(builds_a_run=True)

    first = await cache.run_detail(run_id="veyru/1", published_at=FIRST_PUBLISHED_AT, build=build)
    again = await cache.run_detail(run_id="veyru/1", published_at=FIRST_PUBLISHED_AT, build=build)
    assert build.calls == 1
    assert again is first

    rebuilt = await cache.run_detail(run_id="veyru/1", published_at=REPUBLISHED_AT, build=build)
    assert build.calls == 2
    assert rebuilt is not first


async def test_a_run_that_cannot_be_built_is_asked_for_again() -> None:
    cache = a_cache(store=CountingStore(snapshot=None), max_runs=4)
    build = CountingBuilder(builds_a_run=False)

    for _ in range(2):
        assert (
            await cache.run_detail(run_id="veyru/1", published_at=FIRST_PUBLISHED_AT, build=build)
            is None
        )
    assert build.calls == 2


async def test_the_least_recently_requested_run_is_dropped_first() -> None:
    cache = a_cache(store=CountingStore(snapshot=None), max_runs=2)
    build = CountingBuilder(builds_a_run=True)

    for run_id in ["veyru/a", "veyru/b", "veyru/a", "veyru/c"]:
        await cache.run_detail(run_id=run_id, published_at=FIRST_PUBLISHED_AT, build=build)
    assert build.calls == 3

    await cache.run_detail(run_id="veyru/a", published_at=FIRST_PUBLISHED_AT, build=build)
    assert build.calls == 3
    await cache.run_detail(run_id="veyru/b", published_at=FIRST_PUBLISHED_AT, build=build)
    assert build.calls == 4
