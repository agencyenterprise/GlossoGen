"""`round_ended_idle`: how many rounds an older run ended with ``all_agents_idle``.

Distinguishes a round that finished from one that ran out of wall clock. A run
whose rounds all time out is a run whose agents were still working when the
clock cut them off, and its throughput numbers mean something different.
"""

from pathlib import Path

import pytest

from glossogen.models.round_end_trigger import RoundEndTrigger
from glossogen.testing.metric_harness import (
    NO_OPTIONS,
    MetricRun,
    isolated_run,
    score_metrics,
)
from tests.metrics.conftest import METRIC_RUN_GROUP, ROUND_COUNT

pytestmark = METRIC_RUN_GROUP

METRIC = "round_ended_idle"
ROUND_END_TRIGGER = f'"{RoundEndTrigger.ALL_AGENTS_WAITING}"'
OLDER_TRIGGER = f'"{RoundEndTrigger.ALL_AGENTS_IDLE}"'


async def test_it_counts_the_rounds_that_ended_on_idle(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clock no longer ends a main phase on idle, so the log is given the older trigger."""
    older_run = isolated_run(run=metric_run, tmp_path=tmp_path)
    log = older_run.log_path.read_text()
    assert ROUND_END_TRIGGER in log
    older_run.log_path.write_text(log.replace(ROUND_END_TRIGGER, OLDER_TRIGGER))
    scored = await score_metrics(
        run=older_run,
        metric_names=[METRIC],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=tmp_path / "report.json",
        monkeypatch=monkeypatch,
    )

    measurement = scored.measurement(metric_name=METRIC)
    assert measurement.score == pytest.approx(float(ROUND_COUNT))
    assert len(measurement.per_round) == ROUND_COUNT


async def test_the_timeout_counterpart_stays_at_zero(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two partition the run, so idle and timeout must not both fire.

    Asserting only the idle count would pass just as well if every round were
    counted twice.
    """
    scored = await score_metrics(
        run=metric_run,
        metric_names=["round_ended_timeout"],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=tmp_path / "report.json",
        monkeypatch=monkeypatch,
    )

    measurement = scored.measurement(metric_name="round_ended_timeout")
    assert measurement.score == pytest.approx(0.0)
    assert [(o.round_number, o.value) for o in measurement.per_round] == [
        (number, 0.0) for number in range(1, ROUND_COUNT + 1)
    ]
