"""FastAPI router for exporting many runs at once.

Three POSTs, not GETs. The body carries a run-id list that can run to hundreds of
ids and a column list that can run to a hundred keys; as a query string that exceeds
what some browsers and reverse proxies accept, and the failure comes back as an
opaque 414 that no interface can explain. Sharing one body model between the preview
and the downloads is also what keeps "the preview describes what the download
produces" true by construction.

The two downloads answer at once with a job rather than with the file. A selection
of a few thousand runs takes longer to build than a browser waits for a response,
so the client polls the job and fetches the file when it is ready; the job store
says how jobs are kept and cancelled. Selection errors, such as a missing run or
an empty selection, are still answered on the POST. Everything that needs the
runs' records, including the byte ceilings, is checked inside the job and comes
back as the job's error.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import IO

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from glossogen.run_export.csv_frame import with_row_check
from glossogen.run_export.export_column_catalog import (
    build_export_preview,
    estimate_raw_bytes,
)
from glossogen.run_export.export_limits import check_raw_bytes, check_table_bytes
from glossogen.run_export.export_preview_models import MultiRunExportPreview
from glossogen.run_export.export_request_models import (
    ExportPreviewRequest,
    RawExportRequest,
    RunSelection,
    TableExportRequest,
    TableFileFormat,
)
from glossogen.run_export.export_run_record import ExportRunRecord, load_export_run_records
from glossogen.run_export.frame_parquet_writer import run_column_kinds
from glossogen.run_export.run_selection_resolution import ResolvedSelection
from glossogen.run_export.runs_zip_archive import write_runs_zip
from glossogen.run_export.table_export_archive import (
    build_export_frames,
    build_legend_frame,
    write_frames_to_zip,
    write_single_frame,
)
from glossogen.run_storage.knob_filter import KnobFilterValueError
from glossogen.run_storage.run_summary_models import RunSummary
from glossogen.server.runs.export_jobs import (
    CancelCheck,
    ExportBuild,
    ExportJob,
    ExportJobState,
    ExportJobStatus,
    ExportJobStore,
)
from glossogen.server.runs.export_selection import resolve_export_selection
from glossogen.server.runs.lookup import get_identity

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/g/{group_slug}")

_PARQUET_MEDIA_TYPE = "application/vnd.apache.parquet"


def _stamp() -> str:
    """Return a UTC stamp for an export filename."""
    return datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")


def _write_check(destination: IO[bytes], raise_if_cancelled: CancelCheck) -> Callable[[], None]:
    """Return the check a table writer calls as it goes: cancelled, or over the ceiling.

    The destination's position is the delivered size: compressed for a zip, as written
    for a bare file. Counting the rows' own bytes instead would hold the shapes of this
    endpoint to ceilings differing by the compression ratio, and CSV deflates by two
    orders of magnitude.
    """

    def check() -> None:
        """Stop a cancelled job, then check the bytes written so far against the ceiling."""
        raise_if_cancelled()
        check_table_bytes(total_bytes=destination.tell())

    return check


async def resolve_selection_or_422(
    request: Request,
    selection: RunSelection,
) -> ResolvedSelection:
    """Resolve a selection within the active group, answering 422 for a knob value
    that cannot be read as the type a run recorded.

    The condition parsed, so the request model accepted it; only against a run's
    own config does ``round_count>=lots`` turn out to have no answer. Shared with
    the analysis endpoints, which resolve the same selection model.
    """
    try:
        return await resolve_export_selection(request=request, selection=selection)
    except KnobFilterValueError as exc:
        logger.exception("Rejected a knob filter value that cannot be compared")
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _check_requested_columns(body: TableExportRequest, records: list[ExportRunRecord]) -> None:
    """Refuse a column or metric name the selection cannot fill.

    The frames write a blank cell for a key no run carries, so a mistyped column
    comes back as an empty column rather than an error. The preview is what offered
    the names, and it is computed from the same records, so it is the authority here.
    """
    preview = build_export_preview(records=records, missing_run_ids=[], raw_bytes_estimate=None)
    known_columns = {column.key for column in preview.columns}
    known_metrics = {metric.metric_name for metric in preview.metrics}
    unknown_columns = [column for column in body.columns if column not in known_columns]
    unknown_metrics = [metric for metric in body.metrics if metric not in known_metrics]
    problems: list[str] = []
    if unknown_columns:
        problems.append(f"Unknown column(s): {', '.join(dict.fromkeys(unknown_columns))}")
    if unknown_metrics:
        problems.append(f"Unknown metric(s): {', '.join(dict.fromkeys(unknown_metrics))}")
    if not problems:
        return
    raise HTTPException(
        status_code=422,
        detail=(
            f"{'. '.join(problems)}. The export preview lists the columns and "
            "metrics this selection carries."
        ),
    )


async def _resolved_summaries(
    request: Request,
    selection: RunSelection,
) -> list[RunSummary]:
    """Resolve a selection to run summaries, refusing an empty one.

    Missing ids are fatal for a download. A caller who asked for a run and got a
    table without it has no way to notice.
    """
    resolved = await resolve_selection_or_422(request=request, selection=selection)
    if resolved.missing_run_ids:
        raise HTTPException(
            status_code=404,
            detail=(
                "These runs are no longer available: "
                f"{', '.join(sorted(resolved.missing_run_ids))}"
            ),
        )
    if not resolved.summaries:
        raise HTTPException(status_code=422, detail="This selection matches no runs.")
    return resolved.summaries


def _export_jobs(request: Request) -> ExportJobStore:
    """The server's export job store."""
    return request.app.state.export_jobs


def _start_job(
    request: Request,
    filename: str,
    media_type: str,
    build: ExportBuild,
) -> ExportJobStatus:
    """Start an export job owned by the requesting user and return its first status."""
    identity = get_identity(request=request)
    store = _export_jobs(request=request)
    job = store.start(
        group_id=identity.active_group_id,
        user_id=identity.user_id,
        filename=filename,
        media_type=media_type,
        build=build,
    )
    return store.status(job=job)


def _owned_job_or_404(request: Request, job_id: str) -> ExportJob:
    """Return the requesting user's job, or answer 404 for any other id."""
    identity = get_identity(request=request)
    job = _export_jobs(request=request).job_for(
        job_id=job_id, group_id=identity.active_group_id, user_id=identity.user_id
    )
    if job is None:
        raise HTTPException(status_code=404, detail="This export no longer exists.")
    return job


@router.post("/runs/export/preview", response_model=MultiRunExportPreview)
async def preview_multi_run_export(
    body: ExportPreviewRequest,
    request: Request,
) -> MultiRunExportPreview:
    """Describe what a selection would export, without building anything."""
    resolved = await resolve_selection_or_422(request=request, selection=body.selection)
    records = await load_export_run_records(runs=resolved.summaries)

    raw_bytes_estimate = None
    if body.include_raw_size_estimate:
        raw_bytes_estimate = estimate_raw_bytes(records=records, include_logs=body.include_logs)

    return build_export_preview(
        records=records,
        missing_run_ids=resolved.missing_run_ids,
        raw_bytes_estimate=raw_bytes_estimate,
    )


@router.post("/runs/export/raw", response_model=ExportJobStatus, status_code=202)
async def export_runs_raw(
    body: RawExportRequest,
    request: Request,
) -> ExportJobStatus:
    """Start a job exporting the selected runs' folders as one zip."""
    summaries = await _resolved_summaries(request=request, selection=body.selection)

    async def build(destination: IO[bytes], raise_if_cancelled: CancelCheck) -> None:
        records = await load_export_run_records(runs=summaries)
        # Sizing the selection first refuses an oversized one before any compression.
        estimated_bytes = estimate_raw_bytes(records=records, include_logs=body.include_logs)
        check_raw_bytes(total_bytes=estimated_bytes)
        logger.info("Raw export of %d runs, about %d bytes", len(summaries), estimated_bytes)
        raise_if_cancelled()
        # The estimate leaves out the trajectories, which are generated during the
        # build, so the ceiling can still be crossed partway through.
        await asyncio.to_thread(
            write_runs_zip,
            runs=summaries,
            include_logs=body.include_logs,
            trajectory_format=body.trajectory_format,
            destination=destination,
        )

    return _start_job(
        request=request,
        filename=f"glossogen_runs_{_stamp()}.zip",
        media_type="application/zip",
        build=build,
    )


@router.post("/runs/export/tables", response_model=ExportJobStatus, status_code=202)
async def export_runs_tables(
    body: TableExportRequest,
    request: Request,
) -> ExportJobStatus:
    """Start a job exporting the selected runs as CSV or Parquet tables.

    The job's file is one bare table when a single table was asked for, otherwise a
    zip of them plus the ``columns`` legend.
    """
    if not body.frames:
        raise HTTPException(status_code=422, detail="Choose at least one table to export.")
    if not body.columns and not body.metrics:
        raise HTTPException(status_code=422, detail="Choose at least one column to export.")

    summaries = await _resolved_summaries(request=request, selection=body.selection)

    async def build(destination: IO[bytes], raise_if_cancelled: CancelCheck) -> None:
        records = await load_export_run_records(runs=summaries)
        _check_requested_columns(body=body, records=records)
        await asyncio.to_thread(
            _write_tables,
            records=records,
            body=body,
            destination=destination,
            raise_if_cancelled=raise_if_cancelled,
        )

    frames = list(dict.fromkeys(body.frames))
    if len(frames) == 1:
        filename = f"{frames[0].value}_{_stamp()}.{body.file_format.value}"
        media_type = _single_table_media_type(file_format=body.file_format)
    else:
        filename = f"glossogen_{body.file_format.value}_{_stamp()}.zip"
        media_type = "application/zip"
    return _start_job(request=request, filename=filename, media_type=media_type, build=build)


def _single_table_media_type(file_format: TableFileFormat) -> str:
    """The media type of one bare table file in ``file_format``."""
    if file_format == TableFileFormat.PARQUET:
        return _PARQUET_MEDIA_TYPE
    return "text/csv"


def _write_tables(
    records: list[ExportRunRecord],
    body: TableExportRequest,
    destination: IO[bytes],
    raise_if_cancelled: CancelCheck,
) -> None:
    """Write the requested tables to ``destination``, stopping once the job is cancelled.

    Rows read in this process are checked one by one. A table encoded in worker
    processes is checked after each run, through the writer's ``check``.
    """
    frames = [
        with_row_check(frame=frame, check=raise_if_cancelled)
        for frame in build_export_frames(records=records, request=body)
    ]
    run_kinds = run_column_kinds(records=records)
    check = _write_check(destination=destination, raise_if_cancelled=raise_if_cancelled)
    if len(frames) == 1:
        write_single_frame(
            frame=frames[0],
            destination=destination,
            check=check,
            file_format=body.file_format,
            run_kinds=run_kinds,
        )
        return
    write_frames_to_zip(
        frames=frames,
        legend=build_legend_frame(records=records, request=body),
        destination=destination,
        check=check,
        file_format=body.file_format,
        run_kinds=run_kinds,
    )


@router.get("/runs/export/jobs/{job_id}", response_model=ExportJobStatus)
async def export_job_status(job_id: str, request: Request) -> ExportJobStatus:
    """Report an export job's progress; polling is what keeps its build running."""
    job = _owned_job_or_404(request=request, job_id=job_id)
    return _export_jobs(request=request).poll(job=job)


@router.get(
    "/runs/export/jobs/{job_id}/file",
    response_model=None,
    responses={
        200: {
            "description": (
                "The finished export: a zip, or one CSV or Parquet file when a single "
                "table was asked for."
            ),
            "content": {"text/csv": {}, _PARQUET_MEDIA_TYPE: {}, "application/zip": {}},
        },
    },
)
async def export_job_file(job_id: str, request: Request) -> FileResponse:
    """Send a finished export job's file."""
    job = _owned_job_or_404(request=request, job_id=job_id)
    if job.state != ExportJobState.READY:
        raise HTTPException(status_code=409, detail=f"This export is {job.state.value}.")
    return FileResponse(path=job.path, media_type=job.media_type, filename=job.filename)


@router.delete("/runs/export/jobs/{job_id}", status_code=204)
async def cancel_export_job(job_id: str, request: Request) -> None:
    """Cancel an export job and delete its file."""
    job = _owned_job_or_404(request=request, job_id=job_id)
    _export_jobs(request=request).cancel(job=job)
