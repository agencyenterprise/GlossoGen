"""The manifest: the text file listing the runs to publish.

One run id, ``<scenario>/<run_number>``, per line. Blank lines and lines starting
with ``#`` are skipped. The manifest names runs and nothing else: each run's
model, provider and setting are read from its own log.
"""

from pathlib import Path

import aiofiles

from glossogen.public_benchmark.benchmark_publish_refusal import PublishRefused
from glossogen.public_benchmark.benchmark_run_id import (
    PublishedRunId,
    parse_run_id,
    run_id_problem,
)

COMMENT_PREFIX = "#"


async def read_manifest(manifest_path: Path) -> list[PublishedRunId]:
    """Return the manifest's run ids in file order.

    Raises ``PublishRefused`` listing every malformed or repeated line.
    """
    async with aiofiles.open(manifest_path, mode="r", encoding="utf-8") as handle:
        text = await handle.read()
    return parse_manifest(text=text)


def parse_manifest(text: str) -> list[PublishedRunId]:
    """Parse a manifest's text into run ids, raising ``PublishRefused`` on bad lines."""
    run_ids: list[PublishedRunId] = []
    reasons: list[str] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith(COMMENT_PREFIX):
            continue
        problem = run_id_problem(text=line)
        if problem is not None:
            reasons.append(f"manifest line {line_number}: {problem}")
            continue
        parsed = parse_run_id(text=line)
        if parsed in run_ids:
            reasons.append(f"manifest line {line_number}: {line} is listed twice")
            continue
        run_ids.append(parsed)
    if reasons:
        raise PublishRefused(reasons=reasons)
    return run_ids
