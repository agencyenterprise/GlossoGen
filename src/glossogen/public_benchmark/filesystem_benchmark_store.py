"""The public benchmark as files under one folder.

A checkout with no bucket configured keeps it under ``<runs-dir>/_public_benchmark``,
where the no-bucket server reads it. Files are written to a temporary name and
renamed into place, so a reader never sees half of one.
"""

import asyncio
from pathlib import Path
from uuid import uuid4

import aiofiles
import aiofiles.os

from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot
from glossogen.public_benchmark.benchmark_store import (
    SNAPSHOT_FILE_NAME,
    BenchmarkStore,
    stored_event_log_path,
)

PUBLIC_BENCHMARK_DIR_NAME = "_public_benchmark"
"""The folder under a runs directory that holds the local benchmark."""


def local_benchmark_dir(runs_dir: Path) -> Path:
    """Return where a runs directory's benchmark lives when no bucket is configured."""
    return runs_dir / PUBLIC_BENCHMARK_DIR_NAME


class FilesystemBenchmarkStore(BenchmarkStore):
    """The snapshot and the event logs as files below ``root``."""

    def __init__(self, root: Path) -> None:
        self._root = root

    async def write_snapshot(self, snapshot: BenchmarkSnapshot) -> None:
        """Write the snapshot file, replacing the previous one atomically."""
        await self._write(
            path=self._root / SNAPSHOT_FILE_NAME,
            content=snapshot.model_dump_json(indent=2).encode("utf-8"),
        )

    async def read_snapshot(self) -> BenchmarkSnapshot | None:
        """Read the snapshot file, or return ``None`` when there is none."""
        content = await self._read(path=self._root / SNAPSHOT_FILE_NAME)
        if content is None:
            return None
        return BenchmarkSnapshot.model_validate_json(content)

    async def write_event_log(self, run_id: PublishedRunId, content: bytes) -> None:
        """Write a run's event log, replacing any previous copy atomically."""
        await self._write(path=self._root / stored_event_log_path(run_id=run_id), content=content)

    async def read_event_log(self, run_id: PublishedRunId) -> bytes | None:
        """Read a run's event log, or return ``None`` when it was never written."""
        return await self._read(path=self._root / stored_event_log_path(run_id=run_id))

    def describe(self) -> str:
        """Return the folder the store writes to."""
        return f"folder {self._root}"

    async def _write(self, path: Path, content: bytes) -> None:
        """Write ``content`` to a temporary sibling of ``path``, then rename it into place."""
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        pending = path.with_name(f".{path.name}.{uuid4()}.pending")
        try:
            async with aiofiles.open(pending, mode="wb") as handle:
                await handle.write(content)
            await asyncio.to_thread(pending.replace, path)
        finally:
            await asyncio.to_thread(pending.unlink, missing_ok=True)

    async def _read(self, path: Path) -> bytes | None:
        """Return the file's bytes, or ``None`` when it does not exist."""
        if not await aiofiles.os.path.isfile(path):
            return None
        async with aiofiles.open(path, mode="rb") as handle:
            return await handle.read()
