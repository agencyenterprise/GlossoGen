"""Copying a run's own files, and its agents' ATIF trajectories, into the dataset's ``raw/`` folder.

Each run lands under ``raw/<scenario_name>/<run_dir_name>/``, the layout of a runs
directory, so ``glossogen`` reads the folder back as one. The same files are kept as in
the raw zip of ``glossogen export`` with its logs left out: the event log, the
evaluation report, the labels and the manifests, without debug and stdout logs or
the files that describe work in flight. The ATIF files go under ``atif/`` in the
run's folder.

The runs folder's absolute path is removed from each file's contents and name, as
``runs_folder_paths`` describes.
"""

from pathlib import Path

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


def raw_run_folder(dataset_dir: Path, summary: RunSummary) -> Path:
    """Where one run's files go inside the dataset."""
    run_dir_name = Path(summary.run_dir).name
    return dataset_dir / RAW_DIR_NAME / summary.scenario_name / run_dir_name


def copy_run_files(
    summary: RunSummary,
    trajectories: list[AtifTrajectory],
    destination: Path,
    runs_folder_paths: RunsFolderPaths,
) -> int:
    """Copy the run's kept files and its trajectories under ``destination``; return the count.

    The trajectories are expected to have the runs folder's path removed already.
    """
    run_dir = Path(summary.run_dir)
    sources = included_run_files(run_dir=run_dir, include_logs=False)
    for source in sources:
        relative = runs_folder_paths.text(value=source.relative_to(run_dir).as_posix())
        _copy_without_runs_folder(
            source=source, target=destination / relative, runs_folder_paths=runs_folder_paths
        )
    atif_dir = destination / _ATIF_DIR_NAME
    for trajectory in trajectories:
        atif_dir.mkdir(parents=True, exist_ok=True)
        target = atif_dir / trajectory_file_name(trajectory=trajectory)
        target.write_text(serialize_trajectory(trajectory=trajectory) + "\n", encoding="utf-8")
    return len(sources) + len(trajectories)


def _copy_without_runs_folder(
    source: Path,
    target: Path,
    runs_folder_paths: RunsFolderPaths,
) -> None:
    """Copy ``source`` to ``target`` line by line, removing the runs folder's path."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, target.open("wb") as writer:
        for line in reader:
            writer.write(runs_folder_paths.data(value=line))
