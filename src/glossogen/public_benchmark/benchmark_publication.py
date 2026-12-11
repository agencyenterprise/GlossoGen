"""Publishing the benchmark: check every listed run, build the snapshot, upload it.

Nothing is uploaded unless every run qualifies and the runs agree on the commit.
The event logs go up first and the snapshot last, so the page never lists a run
whose log the store does not hold yet.
"""

import logging
from datetime import datetime
from pathlib import Path

import aiofiles

from glossogen.public_benchmark.benchmark_manifest import read_manifest
from glossogen.public_benchmark.benchmark_publish_refusal import PublishRefused, RunRefused
from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_snapshot_builder import build_snapshot
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import BenchmarkStore
from glossogen.public_benchmark.recorded_benchmark_run import (
    RecordedBenchmarkRun,
    read_benchmark_run,
)

logger = logging.getLogger(__name__)


async def publish_benchmark(
    runs_dir: Path,
    manifest_path: Path,
    title: str,
    published_at: datetime,
    store: BenchmarkStore,
) -> BenchmarkSnapshot:
    """Publish the manifest's runs to ``store`` and return the snapshot written.

    Raises ``PublishRefused`` with every reason found, before anything is uploaded.
    """
    run_ids = await read_manifest(manifest_path=manifest_path)
    runs = await read_benchmark_runs(runs_dir=runs_dir, run_ids=run_ids)
    snapshot = build_snapshot(title=title, published_at=published_at, runs=runs)
    for run in runs:
        async with aiofiles.open(run.log_path, mode="rb") as handle:
            content = await handle.read()
        await store.write_event_log(run_id=run.run_id, content=content)
    await store.write_snapshot(snapshot=snapshot)
    return snapshot


async def read_benchmark_runs(
    runs_dir: Path, run_ids: list[PublishedRunId]
) -> list[RecordedBenchmarkRun]:
    """Read every listed run, raising ``PublishRefused`` with each run's reason when any fails."""
    runs: list[RecordedBenchmarkRun] = []
    reasons: list[str] = []
    for run_id in run_ids:
        try:
            runs.append(await read_benchmark_run(runs_dir=runs_dir, run_id=run_id))
        except RunRefused as refusal:
            logger.exception("Run %s cannot be published", run_id.as_text())
            reasons.append(f"{run_id.as_text()}: {refusal}")
    if reasons:
        raise PublishRefused(reasons=reasons)
    return runs
