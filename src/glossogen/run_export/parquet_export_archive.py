"""Delivering the requested frames as Parquet: into a directory, as one file, or as a zip.

These are the Parquet counterparts of the CSV writers in ``csv_export_archive``, with
the same three shapes and the same ``columns`` legend. Parquet files are already
compressed, so the zip stores them as they are. The zip and the single file are
written straight into their destination, so the size check runs after each batch.
"""

import logging
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import IO

from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.frame_parquet_writer import (
    write_frame_as_parquet,
    write_frame_to_stream,
)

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
    """Write every frame plus the legend into one zip, calling ``check`` after each batch.

    ``check`` is expected to raise if the export has grown too large.
    """
    with (
        tempfile.TemporaryDirectory(prefix=_SCRATCH_PREFIX) as scratch,
        zipfile.ZipFile(destination, mode="w", compression=zipfile.ZIP_STORED) as archive,
    ):
        for frame in [*frames, legend]:
            with archive.open(name=f"{frame.name}.parquet", mode="w", force_zip64=True) as entry:
                row_count = write_frame_to_stream(
                    frame=frame, sink=entry, scratch_dir=Path(scratch), check=check
                )
            logger.info("Wrote %s.parquet (%d rows)", frame.name, row_count)


def write_single_frame_as_parquet(
    frame: CsvFrame,
    destination: IO[bytes],
    check: Callable[[], None],
) -> None:
    """Write one frame as a bare Parquet file, calling ``check`` after each batch."""
    with tempfile.TemporaryDirectory(prefix=_SCRATCH_PREFIX) as scratch:
        row_count = write_frame_to_stream(
            frame=frame, sink=destination, scratch_dir=Path(scratch), check=check
        )
    logger.info("Wrote %s.parquet (%d rows)", frame.name, row_count)
