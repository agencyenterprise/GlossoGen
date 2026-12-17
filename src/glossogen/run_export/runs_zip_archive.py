"""Writing run directories into a zip, one run or many.

Every member is streamed through :func:`shutil.copyfileobj` into an entry opened
for writing, never handed to `ZipFile.write`. `write` stats the file and
records that size in the member header, so a JSONL an in-progress simulation is
still appending to produces an entry whose declared size no longer matches its
contents. Copying into an open entry lets the size be whatever was read.

A multi-run archive nests each run under `{scenario_name}/{run_dir_name}/`,
because run directory names are unix timestamps and two scenarios can hold the
same one. A single-run archive keeps the bare `{run_dir_name}/` it has always
used, so it still drops into one scenario's runs directory.

A multi-run archive can also hold the agents' trajectories, generated from each
run's event log: as ATIF files under `atif/` in each run's folder, or as one
Inspect-format log at the archive root that holds every agent of every run.
"""

import csv
import io
import logging
import shutil
import tempfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import IO, NamedTuple

from glossogen.atif_export.atif_trajectory_builder import (
    serialize_trajectory,
    trajectory_file_name,
)
from glossogen.atif_export.inspect_log_builder import (
    INSPECT_LOG_FILE_NAME,
    InspectLogWriter,
    build_inspect_samples,
)
from glossogen.atif_export.trajectory_format import TrajectoryFormat
from glossogen.run_export.run_counter import RunCounter
from glossogen.run_export.run_trajectory_loader import load_run_trajectories
from glossogen.run_storage.archive_member_filter import included_run_files
from glossogen.run_storage.run_summary_models import RunSummary

logger = logging.getLogger(__name__)

_MANIFEST_MEMBER_NAME = "manifest.csv"

_ATIF_MEMBER_DIR = "atif"

_SPOOL_COPY_CHUNK_BYTES = 1024 * 1024

_ZIP_MIN_DATE_TIME: tuple[int, int, int, int, int, int] = (1980, 1, 1, 0, 0, 0)


class RunZipTally(NamedTuple):
    """How much of one run went into an archive."""

    file_count: int
    byte_count: int


class RunsZipTally(NamedTuple):
    """How much of a whole selection went into an archive."""

    run_count: int
    file_count: int
    byte_count: int


def zip_date_time(mtime: float) -> tuple[int, int, int, int, int, int]:
    """Return a zip-compatible ``date_time`` tuple, clamped to the 1980 epoch.

    The zip format cannot represent timestamps before 1980; run directories
    copied or extracted from older archives can carry such mtimes.
    """
    parts = time.localtime(mtime)
    if parts.tm_year < 1980:
        return _ZIP_MIN_DATE_TIME
    return (parts.tm_year, parts.tm_mon, parts.tm_mday, parts.tm_hour, parts.tm_min, parts.tm_sec)


def add_run_to_zip(
    archive: zipfile.ZipFile,
    run_dir: Path,
    arc_root: PurePosixPath,
    scenario_name: str,
    include_logs: bool,
    include_atif: bool,
) -> RunZipTally:
    """Add every included file under ``run_dir`` to ``archive`` beneath ``arc_root``.

    ``include_atif`` also writes each agent's ATIF trajectory, generated from the
    run's event log, under ``atif/``.
    """
    file_count = 0
    byte_count = 0
    for entry_path in included_run_files(run_dir=run_dir, include_logs=include_logs):
        stat_result = entry_path.stat()
        arcname = str(arc_root / entry_path.relative_to(run_dir))
        info = zipfile.ZipInfo(
            filename=arcname,
            date_time=zip_date_time(mtime=stat_result.st_mtime),
        )
        info.compress_type = zipfile.ZIP_DEFLATED
        with entry_path.open("rb") as source, archive.open(info, mode="w") as target:
            shutil.copyfileobj(source, target)
        file_count += 1
        byte_count += stat_result.st_size
    if include_atif:
        atif_tally = _add_atif_trajectories(
            archive=archive,
            run_dir=run_dir,
            arc_root=arc_root,
            scenario_name=scenario_name,
        )
        file_count += atif_tally.file_count
        byte_count += atif_tally.byte_count
    return RunZipTally(file_count=file_count, byte_count=byte_count)


def _add_atif_trajectories(
    archive: zipfile.ZipFile,
    run_dir: Path,
    arc_root: PurePosixPath,
    scenario_name: str,
) -> RunZipTally:
    """Write one ATIF trajectory per agent generation under ``arc_root/atif/``."""
    trajectories = load_run_trajectories(run_dir=run_dir, scenario_name=scenario_name)
    byte_count = 0
    for trajectory in trajectories:
        payload = serialize_trajectory(trajectory=trajectory).encode("utf-8")
        member = arc_root / _ATIF_MEMBER_DIR / trajectory_file_name(trajectory=trajectory)
        info = zipfile.ZipInfo(filename=str(member), date_time=zip_date_time(mtime=time.time()))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, payload)
        byte_count += len(payload)
    return RunZipTally(file_count=len(trajectories), byte_count=byte_count)


def _add_inspect_log(archive: zipfile.ZipFile, spool: IO[bytes]) -> int:
    """Copy the Inspect log written to ``spool`` to the archive root, and return its size.

    The copy goes in chunks, so the log is never held in memory whole.
    """
    size = spool.tell()
    spool.seek(0)
    info = zipfile.ZipInfo(
        filename=INSPECT_LOG_FILE_NAME, date_time=zip_date_time(mtime=time.time())
    )
    info.compress_type = zipfile.ZIP_DEFLATED
    with archive.open(info, mode="w", force_zip64=True) as member:
        shutil.copyfileobj(spool, member, _SPOOL_COPY_CHUNK_BYTES)
    return size


def write_single_run_zip(
    run_dir: Path,
    run_dir_name: str,
    scenario_name: str,
    include_logs: bool,
    include_atif: bool,
    destination: IO[bytes],
) -> RunZipTally:
    """Write one run's zip, nesting its files under a ``{run_dir_name}/`` folder.

    Extracting the archive into a scenario's runs directory reproduces the
    original run directory.
    """
    with zipfile.ZipFile(destination, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        return add_run_to_zip(
            archive=archive,
            run_dir=run_dir,
            arc_root=PurePosixPath(run_dir_name),
            scenario_name=scenario_name,
            include_logs=include_logs,
            include_atif=include_atif,
        )


def _manifest_bytes(rows: list[tuple[str, str, str, str, str, int]]) -> bytes:
    """Render the archive's manifest rows as CSV."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["run_id", "scenario_name", "run_dir_name", "status", "timestamp", "bytes"])
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def write_runs_zip(
    runs: list[RunSummary],
    include_logs: bool,
    trajectory_format: TrajectoryFormat | None,
    destination: IO[bytes],
    check: Callable[[], None] | None,
    run_counter: RunCounter,
) -> RunsZipTally:
    """Write many runs into one zip, each under ``{scenario_name}/{run_dir_name}/``.

    Adds a ``manifest.csv`` at the archive root naming what went in.
    ``trajectory_format`` adds the agents' trajectories: ATIF files under each run's
    ``atif/``, or one ``inspect_log.json`` at the archive root. None adds none.
    ``check`` is called before each run and raises to stop the write, as when the
    export job is cancelled. ``run_counter`` counts each run once its files are in.
    """
    manifest_rows: list[tuple[str, str, str, str, str, int]] = []
    total_files = 0
    total_bytes = 0

    # A zip takes one member at a time, so the Inspect log, which grows with every
    # run, goes to a temporary file and is copied in after the last run.
    with (
        tempfile.TemporaryFile() as inspect_spool,
        zipfile.ZipFile(destination, mode="w", compression=zipfile.ZIP_DEFLATED) as archive,
    ):
        inspect_log = InspectLogWriter(stream=inspect_spool)
        for summary in run_counter.counted(runs=runs):
            if check is not None:
                check()
            run_dir = Path(summary.run_dir)
            run_dir_name = run_dir.name
            tally = add_run_to_zip(
                archive=archive,
                run_dir=run_dir,
                arc_root=PurePosixPath(summary.scenario_name) / run_dir_name,
                scenario_name=summary.scenario_name,
                include_logs=include_logs,
                include_atif=trajectory_format == TrajectoryFormat.ATIF,
            )
            total_files += tally.file_count
            total_bytes += tally.byte_count
            if trajectory_format == TrajectoryFormat.INSPECT:
                inspect_log.write_samples(
                    samples=build_inspect_samples(
                        trajectories=load_run_trajectories(
                            run_dir=run_dir, scenario_name=summary.scenario_name
                        )
                    )
                )
            manifest_rows.append(
                (
                    summary.run_id,
                    summary.scenario_name,
                    run_dir_name,
                    summary.status.value,
                    summary.timestamp.isoformat(),
                    tally.byte_count,
                )
            )

        if trajectory_format == TrajectoryFormat.INSPECT:
            inspect_log.close()
            inspect_bytes = _add_inspect_log(archive=archive, spool=inspect_spool)
            total_files += 1
            total_bytes += inspect_bytes
        archive.writestr(_MANIFEST_MEMBER_NAME, _manifest_bytes(rows=manifest_rows))

    logger.info(
        "Wrote raw export: %d runs, %d files, %d bytes",
        len(runs),
        total_files,
        total_bytes,
    )
    return RunsZipTally(run_count=len(runs), file_count=total_files, byte_count=total_bytes)
