"""Copying a run's own files, and its agents' ATIF trajectories, into the dataset's ``raw/`` folder.

Each run lands under ``raw/<scenario_name>/<run_dir_name>/``, the layout of a runs
directory, so ``glossogen`` reads the folder back as one. The files kept are those at
the top of the run's folder that the raw zip of ``glossogen export`` keeps without its
logs: the event log, the evaluation report, the labels and the manifests. Subfolders
are left out. They hold what other tools wrote during the run, such as an agent
harness's configuration, identifiers and installed plugins. The ATIF files go under
``atif/`` in the run's folder.

The runs folder's absolute path is removed from each text file, as
``runs_folder_paths`` describes. A file with a NUL byte near its start is binary, and
is copied unchanged: removing bytes from a database or an image breaks it.
"""

import shutil
from pathlib import Path
from typing import NamedTuple

from glossogen.atif_export.atif_models import AtifTrajectory
from glossogen.atif_export.atif_trajectory_builder import (
    serialize_trajectory,
    trajectory_file_name,
)
from glossogen.dataset_export.runs_folder_paths import RunsFolderPaths
from glossogen.run_storage.archive_member_filter import included_run_files
from glossogen.run_storage.run_summary_models import RunSummary

RAW_DIR_NAME = "raw"
_ATIF_DIR_NAME = "atif"

# The bytes read to tell a binary file from a text one, as git does.
_BINARY_SNIFF_BYTES = 8192


class RawCopyTally(NamedTuple):
    """How many files one run's copy wrote, and how many in subfolders it left out."""

    copied: int
    left_out: int


def raw_run_folder(dataset_dir: Path, summary: RunSummary) -> Path:
    """Where one run's files go inside the dataset."""
    run_dir_name = Path(summary.run_dir).name
    return dataset_dir / RAW_DIR_NAME / summary.scenario_name / run_dir_name


def copy_run_files(
    summary: RunSummary,
    trajectories: list[AtifTrajectory],
    destination: Path,
    runs_folder_paths: RunsFolderPaths,
) -> RawCopyTally:
    """Copy the run's kept top-level files and its trajectories under ``destination``.

    The trajectories are expected to have the runs folder's path removed already.
    """
    run_dir = Path(summary.run_dir)
    kept = included_run_files(run_dir=run_dir, include_logs=False)
    top_level = [source for source in kept if source.parent == run_dir]
    destination.mkdir(parents=True, exist_ok=True)
    for source in top_level:
        _copy_without_runs_folder(
            source=source,
            target=destination / runs_folder_paths.text(value=source.name),
            runs_folder_paths=runs_folder_paths,
        )
    atif_dir = destination / _ATIF_DIR_NAME
    for trajectory in trajectories:
        atif_dir.mkdir(parents=True, exist_ok=True)
        target = atif_dir / trajectory_file_name(trajectory=trajectory)
        target.write_text(serialize_trajectory(trajectory=trajectory) + "\n", encoding="utf-8")
    return RawCopyTally(
        copied=len(top_level) + len(trajectories), left_out=len(kept) - len(top_level)
    )


def _copy_without_runs_folder(
    source: Path,
    target: Path,
    runs_folder_paths: RunsFolderPaths,
) -> None:
    """Copy ``source`` to ``target``, removing the runs folder's path unless it is binary."""
    with source.open("rb") as reader:
        is_binary = b"\0" in reader.read(_BINARY_SNIFF_BYTES)
    if is_binary:
        shutil.copyfile(source, target)
        return
    with source.open("rb") as reader, target.open("wb") as writer:
        for line in reader:
            writer.write(runs_folder_paths.data(value=line))
