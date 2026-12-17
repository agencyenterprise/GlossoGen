"""The export job store: how jobs end, who can see them, and when their files go.

Time is a fake clock the tests advance, and builds are coroutines that wait on
events the tests set, so no test depends on how long anything takes.
"""

import asyncio
import uuid
from pathlib import Path
from typing import IO

from fastapi import HTTPException

from glossogen.run_export.export_limits import ExportTooLargeError
from glossogen.server.runs.export_jobs import (
    ABANDONED_AFTER_SECONDS,
    KEPT_FOR_SECONDS,
    MAX_CONCURRENT_BUILDS,
    CancelCheck,
    ExportBuild,
    ExportJob,
    ExportJobState,
    ExportJobStore,
    ExportProgress,
    FollowProgress,
)

GROUP_ID = uuid.UUID(int=1)
USER_ID = "user"


class FakeClock:
    """A clock that moves only when a test advances it."""

    def __init__(self) -> None:
        self.now = 0.0

    def read(self) -> float:
        """Return the current fake time."""
        return self.now


def start(store: ExportJobStore, build: ExportBuild) -> ExportJob:
    """Start a job for the test user."""
    return store.start(
        group_id=GROUP_ID,
        user_id=USER_ID,
        filename="export.csv",
        media_type="text/csv",
        build=build,
    )


def found(store: ExportJobStore, job: ExportJob) -> ExportJob | None:
    """Look ``job`` up as its owner would."""
    return store.job_for(job_id=job.job_id, group_id=GROUP_ID, user_id=USER_ID)


async def write_hello(
    destination: IO[bytes], raise_if_cancelled: CancelCheck, follow_progress: FollowProgress
) -> None:
    """A build that writes five bytes."""
    _ = raise_if_cancelled, follow_progress
    destination.write(b"hello")


class HeldBuild:
    """A build that writes a little, then waits until the test releases it.

    It reports ``runs_done`` of 10 runs as its progress.
    """

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.finished = False
        self.runs_done = 0

    def progress(self) -> ExportProgress:
        """The build's progress: ``runs_done`` of 10 runs."""
        return ExportProgress(
            table_number=None, table_count=None, runs_done=self.runs_done, run_count=10
        )

    async def __call__(
        self,
        destination: IO[bytes],
        raise_if_cancelled: CancelCheck,
        follow_progress: FollowProgress,
    ) -> None:
        follow_progress(self.progress)
        destination.write(b"partial")
        self.started.set()
        await self.release.wait()
        raise_if_cancelled()
        self.finished = True


async def test_a_finished_build_is_ready_with_its_size(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    job = start(store=store, build=write_hello)
    assert job.task is not None
    await job.task

    assert job.state == ExportJobState.READY
    assert job.size_bytes == 5
    assert job.path.read_bytes() == b"hello"


async def test_a_building_job_reports_the_progress_its_build_follows(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    build = HeldBuild()
    job = start(store=store, build=build)
    assert store.status(job=job).progress is None

    await build.started.wait()
    build.runs_done = 4
    progress = store.status(job=job).progress
    assert progress is not None
    assert (progress.runs_done, progress.run_count) == (4, 10)

    build.release.set()
    assert job.task is not None
    await job.task
    assert store.status(job=job).progress is None


async def test_only_a_ready_job_gives_out_its_download_path(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    build = HeldBuild()
    job = start(store=store, build=build)
    await build.started.wait()

    assert store.status(job=job).download_path is None
    assert store.ready_job_for_token(token=job.download_token) is None

    build.release.set()
    assert job.task is not None
    await job.task

    assert store.status(job=job).download_path == f"/api/export-files/{job.download_token}"
    assert store.ready_job_for_token(token=job.download_token) is job
    assert store.ready_job_for_token(token="not-the-token") is None


async def test_a_download_token_stops_working_with_its_file(tmp_path: Path) -> None:
    clock = FakeClock()
    store = ExportJobStore(clock=clock.read, directory=tmp_path)
    job = start(store=store, build=write_hello)
    assert job.task is not None
    await job.task

    clock.now = KEPT_FOR_SECONDS + 1
    store.sweep()

    assert store.ready_job_for_token(token=job.download_token) is None


async def test_each_job_gets_its_own_download_token(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    first = start(store=store, build=write_hello)
    second = start(store=store, build=write_hello)

    assert first.download_token != second.download_token


async def test_another_user_or_group_cannot_see_the_job(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    job = start(store=store, build=write_hello)
    assert job.task is not None
    await job.task

    assert store.job_for(job_id=job.job_id, group_id=GROUP_ID, user_id="someone else") is None
    assert store.job_for(job_id=job.job_id, group_id=uuid.UUID(int=2), user_id=USER_ID) is None
    assert found(store=store, job=job) is job


async def test_cancelling_a_running_build_stops_it_and_deletes_its_file(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    build = HeldBuild()
    job = start(store=store, build=build)
    assert job.task is not None
    await build.started.wait()

    store.cancel(job=job)
    build.release.set()
    await job.task

    assert not build.finished
    assert not job.path.exists()
    assert found(store=store, job=job) is None


async def test_a_build_nobody_polls_is_cancelled_by_the_sweep(tmp_path: Path) -> None:
    clock = FakeClock()
    store = ExportJobStore(clock=clock.read, directory=tmp_path)
    build = HeldBuild()
    job = start(store=store, build=build)
    assert job.task is not None
    await build.started.wait()

    clock.now = ABANDONED_AFTER_SECONDS - 1
    store.poll(job=job)
    clock.now = 2 * ABANDONED_AFTER_SECONDS - 2
    store.sweep()
    assert not job.cancelled.is_set()

    clock.now = 2 * ABANDONED_AFTER_SECONDS
    store.sweep()
    build.release.set()
    await job.task

    assert not build.finished
    assert found(store=store, job=job) is None


async def test_a_finished_file_is_kept_for_a_while_then_deleted(tmp_path: Path) -> None:
    clock = FakeClock()
    store = ExportJobStore(clock=clock.read, directory=tmp_path)
    job = start(store=store, build=write_hello)
    assert job.task is not None
    await job.task

    clock.now = KEPT_FOR_SECONDS
    store.sweep()
    assert job.path.exists()

    clock.now = KEPT_FOR_SECONDS + 1
    store.sweep()
    assert not job.path.exists()
    assert found(store=store, job=job) is None


async def test_a_refused_build_fails_with_its_reason(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)

    async def too_large(
        destination: IO[bytes], raise_if_cancelled: CancelCheck, follow_progress: FollowProgress
    ) -> None:
        _ = raise_if_cancelled, follow_progress
        destination.write(b"partial")
        raise ExportTooLargeError("One table's rows exceed 4.0 GiB before compression.")

    async def bad_column(
        destination: IO[bytes], raise_if_cancelled: CancelCheck, follow_progress: FollowProgress
    ) -> None:
        _ = destination, raise_if_cancelled, follow_progress
        raise HTTPException(status_code=422, detail="Unknown column(s): knob.x")

    large = start(store=store, build=too_large)
    column = start(store=store, build=bad_column)
    assert large.task is not None
    assert column.task is not None
    await asyncio.gather(large.task, column.task)

    assert (large.state, large.error) == (
        ExportJobState.FAILED,
        "One table's rows exceed 4.0 GiB before compression.",
    )
    assert not large.path.exists()
    assert (column.state, column.error) == (ExportJobState.FAILED, "Unknown column(s): knob.x")


async def test_an_unexpected_error_fails_without_its_message(tmp_path: Path) -> None:
    """The exception's text can name server paths, so the client gets a fixed message."""
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)

    async def broken(
        destination: IO[bytes], raise_if_cancelled: CancelCheck, follow_progress: FollowProgress
    ) -> None:
        _ = destination, raise_if_cancelled, follow_progress
        raise OSError("/data/runs/veyru/1/veyru.jsonl: unreadable")

    job = start(store=store, build=broken)
    assert job.task is not None
    await job.task

    assert job.state == ExportJobState.FAILED
    assert job.error is not None
    assert "/data" not in job.error


async def test_builds_past_the_limit_wait_queued(tmp_path: Path) -> None:
    store = ExportJobStore(clock=FakeClock().read, directory=tmp_path)
    builds = [HeldBuild() for _ in range(MAX_CONCURRENT_BUILDS + 1)]
    jobs = [start(store=store, build=build) for build in builds]
    await asyncio.gather(*(build.started.wait() for build in builds[:-1]))

    assert [job.state for job in jobs] == [ExportJobState.BUILDING] * MAX_CONCURRENT_BUILDS + [
        ExportJobState.QUEUED
    ]
    assert not builds[-1].started.is_set()

    for build in builds:
        build.release.set()
    await asyncio.gather(*(job.task for job in jobs if job.task is not None))
    assert {job.state for job in jobs} == {ExportJobState.READY}
