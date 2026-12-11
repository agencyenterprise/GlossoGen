"""Public routes for the benchmark page: the snapshot, and each run it lists.

Every route sits under ``/api/public/``, which the identity middleware lets through
without a credential. They only read, and the run route serves only runs the
published snapshot lists, so nothing else in the store or the runs directory is
reachable from here.

A run is served from the event log the store holds, copied into a temporary run
directory and read with the same reader the group-scoped run route uses. That
directory holds nothing else, so the run has no labels or note. The response
model carries neither the run's cost nor an evaluation report.
"""

import logging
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
from glossogen.server.runs.detail_reader import load_run_detail
from glossogen.server.runs.models import PublicRunDetailResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/public/benchmark")

_NOT_PUBLISHED = "No benchmark has been published."


def _store(request: Request) -> BenchmarkStore:
    """Return the store ``create_app`` chose for the benchmark."""
    store: BenchmarkStore = request.app.state.public_benchmark_store
    return store


@router.get("", response_model=BenchmarkSnapshot)
async def get_benchmark(request: Request) -> BenchmarkSnapshot:
    """Return the published snapshot, or 404 when none has been published."""
    snapshot = await _store(request=request).read_snapshot()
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
    store = _store(request=request)
    snapshot = await store.read_snapshot()
    if snapshot is None or not snapshot.lists_run(run_id=run_id.as_text()):
        raise HTTPException(
            status_code=404, detail=f"The benchmark lists no run {run_id.as_text()}."
        )
    content = await store.read_event_log(run_id=run_id)
    if content is None:
        logger.error("The benchmark lists %s but the store holds no log for it", run_id.as_text())
        raise HTTPException(status_code=404, detail=f"The log of {run_id.as_text()} is missing.")
    return await _read_published_run(run_id=run_id, content=content)


async def _read_published_run(run_id: PublishedRunId, content: bytes) -> PublicRunDetailResponse:
    """Write the log into a temporary run directory and read the run's public fields from it."""
    async with aiofiles.tempfile.TemporaryDirectory() as temporary_dir:
        run_dir = FilePath(temporary_dir) / run_id.scenario_name / run_id.run_number
        await aiofiles.os.makedirs(run_dir)
        log_path = event_log_path(run_dir=run_dir, scenario_name=run_id.scenario_name)
        async with aiofiles.open(log_path, mode="wb") as handle:
            await handle.write(content)
        detail = await load_run_detail(log_path=log_path, children=[])
    return PublicRunDetailResponse.model_validate(detail, from_attributes=True)
