"""Public routes for the benchmark page: the snapshot, and each run it lists.

Every route sits under ``/api/public/``, which the identity middleware lets through
without a credential. They only read, and the run route serves only runs the
published snapshot lists, so nothing else in the store or the runs directory is
reachable from here.

Both routes read through the app's ``PublishedBenchmarkCache``. A run is built
once per published snapshot from the event log the store holds: the log is copied
into a temporary run directory and read with the same reader the group-scoped run
route uses. That directory holds nothing else, so the run has no labels or note.
The response model carries neither the run's cost nor an evaluation report.
"""

import logging
import time
from functools import partial
from pathlib import Path as FilePath
from typing import Annotated

import aiofiles
import aiofiles.os
import aiofiles.tempfile
from fastapi import APIRouter, HTTPException, Path, Request

from glossogen.public_benchmark.benchmark_run_id import (
    RUN_NUMBER_PATTERN,
    SCENARIO_NAME_PATTERN,
    PublishedRunId,
    published_run_id,
)
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import BenchmarkStore
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.server.public_benchmark.published_benchmark_cache import PublishedBenchmarkCache
from glossogen.server.runs.detail_reader import load_run_detail
from glossogen.server.runs.models import PublicRunDetailResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/public/benchmark")

_NOT_PUBLISHED = "No benchmark has been published."


def _cache(request: Request) -> PublishedBenchmarkCache:
    """Return the cache ``create_app`` built over the benchmark's store."""
    cache: PublishedBenchmarkCache = request.app.state.public_benchmark_cache
    return cache


@router.get("", response_model=BenchmarkSnapshot)
async def get_benchmark(request: Request) -> BenchmarkSnapshot:
    """Return the published snapshot, or 404 when none has been published."""
    snapshot = await _cache(request=request).snapshot(now=time.monotonic())
    if snapshot is None:
        raise HTTPException(status_code=404, detail=_NOT_PUBLISHED)
    return snapshot


@router.get("/runs/{scenario_name}/{run_number}", response_model=PublicRunDetailResponse)
async def get_benchmark_run(
    request: Request,
    scenario_name: Annotated[str, Path(pattern=SCENARIO_NAME_PATTERN)],
    run_number: Annotated[str, Path(pattern=RUN_NUMBER_PATTERN)],
) -> PublicRunDetailResponse:
    """Return one run the snapshot lists, or 404 for any run it does not list."""
    run_id = published_run_id(scenario_name=scenario_name, run_number=run_number)
    cache = _cache(request=request)
    snapshot = await cache.snapshot(now=time.monotonic())
    if snapshot is None or not snapshot.lists_run(run_id=run_id.as_text()):
        raise HTTPException(
            status_code=404, detail=f"The benchmark lists no run {run_id.as_text()}."
        )
    detail = await cache.run_detail(
        run_id=run_id.as_text(),
        published_at=snapshot.published_at,
        build=partial(_build_published_run, store=cache.store, run_id=run_id),
    )
    if detail is None:
        logger.error("The benchmark lists %s but the store holds no log for it", run_id.as_text())
        raise HTTPException(status_code=404, detail=f"The log of {run_id.as_text()} is missing.")
    return detail


async def _build_published_run(
    store: BenchmarkStore, run_id: PublishedRunId
) -> PublicRunDetailResponse | None:
    """Read the run's stored log into its public detail, or ``None`` when the store has no log."""
    content = await store.read_event_log(run_id=run_id)
    if content is None:
        return None
    async with aiofiles.tempfile.TemporaryDirectory() as temporary_dir:
        run_dir = FilePath(temporary_dir) / run_id.scenario_name / run_id.run_number
        await aiofiles.os.makedirs(run_dir)
        log_path = event_log_path(run_dir=run_dir, scenario_name=run_id.scenario_name)
        async with aiofiles.open(log_path, mode="wb") as handle:
            await handle.write(content)
        detail = await load_run_detail(log_path=log_path, children=[])
    return PublicRunDetailResponse.model_validate(detail, from_attributes=True)
