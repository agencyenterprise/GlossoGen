"""Export jobs: building a multi-run export in the background and serving the file once it exists.

A browser gives up on a response after about five minutes, and an export of a few
thousand runs takes longer than that to build. So the export endpoints answer at
once with a job, the client polls the job's status, and it downloads the file when
the build has finished. No request stays open while a build runs.

A ready job's status carries a download path that holds a random token. The path
needs no sign-in, so a browser can open it as a plain link and save the file
straight to disk, without holding it in the tab's memory. The token grants that one
file and nothing else, and it stops working when the file is deleted.

Jobs live in the server process, and each job's file is a temporary file in the
directory the store is given, which the server sets to ``TMPDIR``. A restart drops every job, and a client polling one gets a 404. This
holds for one server process; several replicas would need a shared store.

While a job builds, its status reports how many of the selection's runs the build
has read, and for a table export which table it is writing. The build registers a
function that reads its counters, and each poll calls it.

A build nobody has polled for ``ABANDONED_AFTER_SECONDS`` is cancelled, so a closed
tab stops its build. A finished job's file is deleted ``KEPT_FOR_SECONDS`` after the
build ends. At most ``MAX_CONCURRENT_BUILDS`` builds run at once; the rest wait as
``queued``, so a few large exports cannot take every core the server answers
requests with.
"""

import asyncio
import logging
import secrets
import tempfile
import threading
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import IO
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel

from glossogen.run_export.export_limits import ExportTooLargeError

logger = logging.getLogger(__name__)

ABANDONED_AFTER_SECONDS = 180.0
KEPT_FOR_SECONDS = 1800.0
SWEEP_INTERVAL_SECONDS = 30.0
MAX_CONCURRENT_BUILDS = 2
EXPORT_FILE_PATH_PREFIX = "/api/export-files/"

_SERVER_FAILURE_DETAIL = "The export failed on the server. The server log has the details."

type CancelCheck = Callable[[], None]


class ExportJobState(StrEnum):
    """Where an export job is: waiting for a build slot, building, or finished."""

    QUEUED = "queued"
    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"


class ExportProgress(BaseModel):
    """How far a building export has got.

    The build has read ``runs_done`` of the ``run_count`` selected runs. A table
    export writes its tables one after another and reads every run for each, so it
    also names the table being written, ``table_number`` of ``table_count``, counted
    from 1. A raw export writes one zip and sets both to None.
    """

    table_number: int | None
    table_count: int | None
    runs_done: int
    run_count: int


type ProgressSource = Callable[[], ExportProgress]
type FollowProgress = Callable[[ProgressSource], None]
type ExportBuild = Callable[[IO[bytes], CancelCheck, FollowProgress], Awaitable[None]]


class ExportJobStatus(BaseModel):
    """What a client polling an export job is told.

    ``progress`` is set while the job builds, once the build has started counting
    runs. ``download_path`` is set once the job is ready: the server-relative path
    that sends the file, without a sign-in.
    """

    job_id: str
    state: ExportJobState
    filename: str
    elapsed_seconds: float
    size_bytes: int | None
    error: str | None
    progress: ExportProgress | None
    download_path: str | None


class ExportJobCancelled(Exception):
    """Raised inside a build whose job was cancelled, to stop it."""


@dataclass
class ExportJob:
    """One export job and the file its build writes."""

    job_id: str
    group_id: UUID
    user_id: str
    filename: str
    media_type: str
    path: Path
    download_token: str
    created_at: float
    last_polled_at: float
    finished_at: float | None
    state: ExportJobState
    size_bytes: int | None
    error: str | None
    cancelled: threading.Event
    task: asyncio.Task[None] | None
    progress: ProgressSource | None

    def follow_progress(self, source: ProgressSource) -> None:
        """Report ``source``'s answer as the job's progress from now on."""
        self.progress = source

    def raise_if_cancelled(self) -> None:
        """Raise ``ExportJobCancelled`` once the job has been cancelled; safe from any thread."""
        if self.cancelled.is_set():
            raise ExportJobCancelled(self.job_id)


class ExportJobStore:
    """The export jobs of one server process."""

    def __init__(self, clock: Callable[[], float], directory: Path) -> None:
        self._clock = clock
        self._directory = directory
        self._jobs: dict[str, ExportJob] = {}
        self._build_slots = asyncio.Semaphore(MAX_CONCURRENT_BUILDS)

    def start(
        self,
        group_id: UUID,
        user_id: str,
        filename: str,
        media_type: str,
        build: ExportBuild,
    ) -> ExportJob:
        """Register a job and schedule its build; return the job at once."""
        # Created readable by this process's user only, and left for the build to fill.
        with tempfile.NamedTemporaryFile(
            prefix="glossogen_export_", dir=self._directory, delete=False
        ) as created:
            path = Path(created.name)
        now = self._clock()
        job = ExportJob(
            job_id=uuid.uuid4().hex,
            group_id=group_id,
            user_id=user_id,
            filename=filename,
            media_type=media_type,
            path=path,
            download_token=secrets.token_urlsafe(32),
            created_at=now,
            last_polled_at=now,
            finished_at=None,
            state=ExportJobState.QUEUED,
            size_bytes=None,
            error=None,
            cancelled=threading.Event(),
            task=None,
            progress=None,
        )
        self._jobs[job.job_id] = job
        job.task = asyncio.create_task(self._run(job=job, build=build))
        logger.info("Export job %s started: %s", job.job_id, filename)
        return job

    def job_for(self, job_id: str, group_id: UUID, user_id: str) -> ExportJob | None:
        """Return the job if it exists and belongs to this user in this group."""
        job = self._jobs.get(job_id)
        if job is None or job.group_id != group_id or job.user_id != user_id:
            return None
        return job

    def ready_job_for_token(self, token: str) -> ExportJob | None:
        """Return the ready job whose download token is ``token``, if there is one."""
        for job in self._jobs.values():
            if job.state == ExportJobState.READY and secrets.compare_digest(
                job.download_token.encode(), token.encode()
            ):
                return job
        return None

    def poll(self, job: ExportJob) -> ExportJobStatus:
        """Record that a client is still waiting for ``job`` and return its status."""
        job.last_polled_at = self._clock()
        return self.status(job=job)

    def status(self, job: ExportJob) -> ExportJobStatus:
        """Return what a client is told about ``job``."""
        end = job.finished_at
        if end is None:
            end = self._clock()
        progress = None
        if job.state == ExportJobState.BUILDING and job.progress is not None:
            progress = job.progress()
        download_path = None
        if job.state == ExportJobState.READY:
            download_path = f"{EXPORT_FILE_PATH_PREFIX}{job.download_token}"
        return ExportJobStatus(
            job_id=job.job_id,
            state=job.state,
            filename=job.filename,
            elapsed_seconds=end - job.created_at,
            size_bytes=job.size_bytes,
            error=job.error,
            progress=progress,
            download_path=download_path,
        )

    def cancel(self, job: ExportJob) -> None:
        """Stop the job's build if it is running and delete its file."""
        job.cancelled.set()
        if job.task is None or job.task.done():
            self._discard(job=job)
        # A running build sees the flag at its next check and discards itself.

    def sweep(self) -> None:
        """Cancel builds nobody polls any more and delete files kept past their time."""
        now = self._clock()
        for job in list(self._jobs.values()):
            if job.finished_at is None:
                if now - job.last_polled_at > ABANDONED_AFTER_SECONDS:
                    logger.info("Export job %s was not polled; cancelling it", job.job_id)
                    self.cancel(job=job)
            elif now - job.finished_at > KEPT_FOR_SECONDS:
                self._discard(job=job)

    async def sweep_forever(self) -> None:
        """Sweep every ``SWEEP_INTERVAL_SECONDS`` until cancelled."""
        while True:
            await asyncio.sleep(SWEEP_INTERVAL_SECONDS)
            self.sweep()

    def close(self) -> None:
        """Cancel every job and delete every file, for server shutdown."""
        for job in list(self._jobs.values()):
            job.cancelled.set()
            self._discard(job=job)

    async def _run(self, job: ExportJob, build: ExportBuild) -> None:
        """Wait for a build slot, run the build, and record how it ended."""
        try:
            async with self._build_slots:
                job.raise_if_cancelled()
                job.state = ExportJobState.BUILDING
                with job.path.open("wb") as destination:
                    await build(destination, job.raise_if_cancelled, job.follow_progress)
                    job.size_bytes = destination.tell()
            job.state = ExportJobState.READY
            logger.info("Export job %s ready (%d bytes)", job.job_id, job.size_bytes)
        except ExportJobCancelled:
            # A cancel is a request, not an error, so it is logged without a stack trace.
            logger.info("Export job %s cancelled", job.job_id)
        except ExportTooLargeError as exc:
            logger.exception("Export job %s refused as too large", job.job_id)
            self._fail(job=job, detail=str(exc))
        except HTTPException as exc:
            logger.exception("Export job %s refused", job.job_id)
            self._fail(job=job, detail=str(exc.detail))
        except Exception:
            logger.exception("Export job %s failed", job.job_id)
            self._fail(job=job, detail=_SERVER_FAILURE_DETAIL)
        finally:
            job.finished_at = self._clock()
            if job.cancelled.is_set():
                self._discard(job=job)

    def _fail(self, job: ExportJob, detail: str) -> None:
        """Mark ``job`` failed with ``detail`` and delete what its build wrote."""
        job.state = ExportJobState.FAILED
        job.error = detail
        job.size_bytes = None
        job.path.unlink(missing_ok=True)

    def _discard(self, job: ExportJob) -> None:
        """Forget ``job`` and delete its file."""
        self._jobs.pop(job.job_id, None)
        job.path.unlink(missing_ok=True)
