"""FastAPI router sending a finished export job's file to whoever holds its download token.

The path sits outside the group routes and needs no sign-in, so a browser can open it
as a plain link and save the file straight to disk. The token in the path is what
grants the file; the job store says how the token is made and when it stops working.
"""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from glossogen.server.runs.export_jobs import EXPORT_FILE_PATH_PREFIX, ExportJobStore

router = APIRouter()


@router.get(
    f"{EXPORT_FILE_PATH_PREFIX}{{token}}",
    response_model=None,
    responses={
        200: {
            "description": (
                "The finished export: a zip, or one CSV or Parquet file when a single "
                "table was asked for."
            ),
            "content": {
                "text/csv": {},
                "application/vnd.apache.parquet": {},
                "application/zip": {},
            },
        },
    },
)
async def download_export_file(token: str, request: Request) -> FileResponse:
    """Send the file of the ready export job whose download token is ``token``."""
    store: ExportJobStore = request.app.state.export_jobs
    job = store.ready_job_for_token(token=token)
    if job is None:
        raise HTTPException(status_code=404, detail="This export no longer exists.")
    return FileResponse(path=job.path, media_type=job.media_type, filename=job.filename)
