"""Delivering the requested frames as Parquet: into a directory, as one file, or as a zip.

These are the Parquet counterparts of the CSV writers in ``csv_export_archive``, with
the same three shapes and the same ``columns`` legend. Each table is written to a
scratch directory first, because its column types are known only once every row has
been read. The finished file is then copied to the destination. Parquet files are
already compressed, so the zip stores them as they are.
"""

import logging
import shutil
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import IO

from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.frame_parquet_writer import write_frame_as_parquet

logger = logging.getLogger(__name__)

_SCRATCH_PREFIX = "glossogen-parquet-"


def write_frames_to_parquet_directory(
    frames: list[CsvFrame],
    legend: CsvFrame,
    out_dir: Path,
) -> list[Path]:
    """Write every frame plus the legend as ``<frame>.parquet`` in ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with tempfile.TemporaryDirectory(prefix=_SCRATCH_PREFIX) as scratch:
        for frame in [*frames, legend]:
            tally = write_frame_as_parquet(
                frame=frame,
                table_dir=out_dir,
                scratch_dir=Path(scratch),
                canary=None,
                shard_bytes=None,
            )
            logger.info("Wrote %s.parquet (%d rows)", frame.name, tally.row_count)
            written.extend(tally.files)
    return written


def write_frames_to_parquet_zip(
    frames: list[CsvFrame],
    legend: CsvFrame,
    destination: IO[bytes],
    check: Callable[[], None],
) -> None:
    """Write every frame plus the legend into one zip, calling ``check`` after each file.

    ``check`` is expected to raise if the export has grown too large.
    """
    with (
        tempfile.TemporaryDirectory(prefix=_SCRATCH_PREFIX) as scratch,
        zipfile.ZipFile(destination, mode="w", compression=zipfile.ZIP_STORED) as archive,
    ):
        for frame in [*frames, legend]:
            path = _parquet_file(frame=frame, scratch_dir=Path(scratch))
            archive.write(filename=path, arcname=path.name)
            path.unlink()
            check()


def write_single_frame_as_parquet(
    frame: CsvFrame,
    destination: IO[bytes],
    check: Callable[[], None],
) -> None:
    """Write one frame as a bare Parquet file, then call ``check`` on its size."""
    with tempfile.TemporaryDirectory(prefix=_SCRATCH_PREFIX) as scratch:
        path = _parquet_file(frame=frame, scratch_dir=Path(scratch))
        with path.open("rb") as handle:
            shutil.copyfileobj(handle, destination)
    check()


def _parquet_file(frame: CsvFrame, scratch_dir: Path) -> Path:
    """Write ``frame`` as one Parquet file under ``scratch_dir`` and return its path."""
    tally = write_frame_as_parquet(
        frame=frame,
        table_dir=scratch_dir / "tables",
        scratch_dir=scratch_dir,
        canary=None,
        shard_bytes=None,
    )
    logger.info("Wrote %s.parquet (%d rows)", frame.name, tally.row_count)
    return tally.files[0]
