"""What a public benchmark store has to do, whichever thing is storing it.

A store holds one snapshot and the event log of every run a snapshot listed. The
filesystem store serves a checkout with no bucket configured; the bucket store
serves a deployment, where the publishing machine and the server share no disk.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.run_storage.run_file_paths import event_log_path

SNAPSHOT_FILE_NAME = "benchmark_snapshot.json"
"""The snapshot's file name, or its key in a bucket."""

RUNS_FOLDER_NAME = "runs"
"""The folder, or key prefix, the published event logs sit under."""


def stored_event_log_path(run_id: PublishedRunId) -> Path:
    """Return where a run's event log sits, relative to the store's root.

    The layout below ``runs/`` matches a runs directory, ``<scenario>/<run>/<scenario>.jsonl``.
    """
    run_dir = Path(RUNS_FOLDER_NAME) / run_id.scenario_name / run_id.run_number
    return event_log_path(run_dir=run_dir, scenario_name=run_id.scenario_name)


class BenchmarkStore(ABC):
    """Storage for the published benchmark snapshot and its runs' event logs."""

    @abstractmethod
    async def write_snapshot(self, snapshot: BenchmarkSnapshot) -> None:
        """Store ``snapshot``, replacing the one stored before."""

    @abstractmethod
    async def read_snapshot(self) -> BenchmarkSnapshot | None:
        """Return the stored snapshot, or ``None`` when none has been published."""

    @abstractmethod
    async def write_event_log(self, run_id: PublishedRunId, content: bytes) -> None:
        """Store a run's ``{scenario}.jsonl`` event log, replacing any stored before."""

    @abstractmethod
    async def read_event_log(self, run_id: PublishedRunId) -> bytes | None:
        """Return a run's stored event log, or ``None`` when it was never stored."""

    @abstractmethod
    def describe(self) -> str:
        """Return where the store keeps its files, for a message to the publisher."""
