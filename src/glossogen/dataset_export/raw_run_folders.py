"""Copying a run's own files, and its agents' ATIF trajectories, into the dataset's ``raw/`` folder.

Each run lands under ``raw/<scenario_name>/<run_dir_name>/``, the layout of a runs
directory, so ``glossogen`` reads the folder back as one. The same files are kept as in
the raw zip of ``glossogen export`` with its logs left out: the event log, the
evaluation report, the labels and the manifests, without debug and stdout logs or
the files that describe work in flight. The ATIF files go under ``atif/`` in the
run's folder.
"""

import shutil
from pathlib import Path

from glossogen.atif_export.atif_models import AtifTrajectory
from glossogen.atif_export.atif_trajectory_builder import (
    serialize_trajectory,
    trajectory_file_name,
)
from glossogen.run_storage.archive_member_filter import should_include_in_archive
from glossogen.run_storage.run_summary_models import RunSummary

RAW_DIR_NAME = "raw"
_ATIF_DIR_NAME = "atif"


def raw_run_folder(dataset_dir: Path, summary: RunSummary) -> Path:
    """Where one run's files go inside the dataset."""
    run_dir_name = Path(summary.run_dir).name
    return dataset_dir / RAW_DIR_NAME / summary.scenario_name / run_dir_name


def copy_run_files(
    summary: RunSummary,
    trajectories: list[AtifTrajectory],
    destination: Path,
) -> int:
    """Copy the run's kept files and its trajectories under ``destination``; return the count."""
    run_dir = Path(summary.run_dir)
    file_count = 0
    for source in sorted(run_dir.rglob("*")):
        if source.is_symlink() or not source.is_file():
            continue
        if not should_include_in_archive(path=source, run_dir=run_dir, include_logs=False):
            continue
        target = destination / source.relative_to(run_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        file_count += 1
    atif_dir = destination / _ATIF_DIR_NAME
    for trajectory in trajectories:
        atif_dir.mkdir(parents=True, exist_ok=True)
        target = atif_dir / trajectory_file_name(trajectory=trajectory)
        target.write_text(serialize_trajectory(trajectory=trajectory) + "\n", encoding="utf-8")
        file_count += 1
    return file_count
