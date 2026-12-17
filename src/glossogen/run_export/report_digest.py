"""What the export preview reads from each run's evaluation report, and a memo of it.

The preview lists the metrics a selection carries, and that needs every selected
run's report. Parsing thousands of reports on each preview made opening the Export
dialog slow, so the server remembers each report's digest against the report
file's modification time and size. A digest is taken from the same parse the export
does (`load_export_run_record`), so a report the export would treat as absent is
absent here too. The stamp is taken before the read: a write that lands during the
read leaves a stamp older than the file, and the next preview reads it again.
"""

import asyncio
import logging
from collections import OrderedDict
from pathlib import Path
from typing import NamedTuple

from glossogen.evaluation.reports.evaluation_report import EvaluationReport
from glossogen.run_export.export_run_record import ExportRunRecord, load_export_run_record
from glossogen.run_export.metric_column_projection import measurements_by_name, rounds_by_number
from glossogen.run_storage.run_file_paths import evaluation_report_path
from glossogen.run_storage.run_summary_models import RunSummary

logger = logging.getLogger(__name__)

_LOAD_CONCURRENCY = 16

# Entries for deleted runs are evicted only once the memo holds this many reports,
# least recently used first.
MAX_REMEMBERED_REPORTS = 50_000


class MetricDigest(NamedTuple):
    """One metric of a report: its unit, and how many distinct rounds it observed."""

    metric_name: str
    score_unit: str
    round_count: int


class ReportDigest(NamedTuple):
    """Whether a run has a readable report, and the metrics it carries."""

    has_report: bool
    metrics: tuple[MetricDigest, ...]


class PreviewRun(NamedTuple):
    """One run as the export preview describes it."""

    summary: RunSummary
    report: ReportDigest


class _ReportStamp(NamedTuple):
    """When a report file last changed and how long it is."""

    mtime_ns: int
    size: int


class _RememberedDigest(NamedTuple):
    """A report's digest, as read while the file had this stamp."""

    stamp: _ReportStamp
    digest: ReportDigest


_NO_REPORT = ReportDigest(has_report=False, metrics=())

# Read and written only on the server's event loop, so it needs no lock.
_MEMO: OrderedDict[Path, _RememberedDigest] = OrderedDict()


def digest_report(report: EvaluationReport | None) -> ReportDigest:
    """Reduce a report to what the preview lists, indexing it the way the frames do."""
    if report is None:
        return _NO_REPORT
    return ReportDigest(
        has_report=True,
        metrics=tuple(
            MetricDigest(
                metric_name=name,
                score_unit=measurement.score_unit,
                round_count=len(rounds_by_number(measurement=measurement)),
            )
            for name, measurement in measurements_by_name(measurements=report.measurements).items()
        ),
    )


def preview_runs_of(records: list[ExportRunRecord]) -> list[PreviewRun]:
    """Describe runs whose reports are already loaded."""
    return [
        PreviewRun(summary=record.summary, report=digest_report(report=record.report))
        for record in records
    ]


async def load_preview_runs(runs: list[RunSummary]) -> list[PreviewRun]:
    """Describe each run, parsing only the reports that changed since they were last read."""
    limiter = asyncio.Semaphore(_LOAD_CONCURRENCY)
    return list(
        await asyncio.gather(
            *(_load_preview_run(summary=summary, limiter=limiter) for summary in runs)
        )
    )


async def _load_preview_run(summary: RunSummary, limiter: asyncio.Semaphore) -> PreviewRun:
    """Describe one run, from the memo when its report has not changed."""
    report_path = evaluation_report_path(
        run_dir=Path(summary.run_dir), scenario_name=summary.scenario_name
    )
    stamp = _stamp(report_path=report_path)
    if stamp is None:
        return PreviewRun(summary=summary, report=_NO_REPORT)
    remembered = _MEMO.get(report_path)
    if remembered is not None and remembered.stamp == stamp:
        _MEMO.move_to_end(report_path)
        return PreviewRun(summary=summary, report=remembered.digest)
    async with limiter:
        record = await load_export_run_record(summary=summary)
    digest = digest_report(report=record.report)
    _remember(report_path=report_path, stamp=stamp, digest=digest)
    return PreviewRun(summary=summary, report=digest)


def _stamp(report_path: Path) -> _ReportStamp | None:
    """Stat the report, or None when there is none or it cannot be read."""
    try:
        stat = report_path.stat()
    except FileNotFoundError:
        return None
    except OSError:
        logger.exception("Failed to stat evaluation report %s", report_path)
        return None
    return _ReportStamp(mtime_ns=stat.st_mtime_ns, size=stat.st_size)


def _remember(report_path: Path, stamp: _ReportStamp, digest: ReportDigest) -> None:
    """Store a digest, evicting the least recently used once the memo is full."""
    _MEMO[report_path] = _RememberedDigest(stamp=stamp, digest=digest)
    _MEMO.move_to_end(report_path)
    while len(_MEMO) > MAX_REMEMBERED_REPORTS:
        _MEMO.popitem(last=False)
