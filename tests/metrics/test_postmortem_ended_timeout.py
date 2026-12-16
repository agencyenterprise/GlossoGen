"""`postmortem_ended_timeout`: postmortems cut off by the clock, not by silence.

A postmortem that runs out of wall clock was still in progress when it ended,
so whatever the agents were working out did not finish. Distinguishing that
from one that ended because everyone was done changes what the round's
discussion means.
"""

from pathlib import Path

import pytest

from glossogen.evaluation.metrics.round_ended.trigger_detection import find_postmortem_end_triggers
from glossogen.models.event import (
    PostmortemEnded,
    PostmortemStarted,
    RoundAdvanced,
    SimulationEvent,
)
from glossogen.models.round_end_trigger import RoundEndTrigger
from glossogen.testing.metric_harness import NO_OPTIONS, MetricRun, score_metrics
from tests.metrics.conftest import METRIC_RUN_GROUP, ROUND_COUNT

pytestmark = METRIC_RUN_GROUP

METRIC = "postmortem_ended_timeout"


async def test_it_counts_the_phases_the_clock_cut_off(
    timed_out_postmortem_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every round's postmortem times out here, so every round is flagged.

    The final round is the one worth having: its postmortem end is not followed
    by a `round_advanced`, so a metric reading only advance events would miss
    it and under-report by one on every run.
    """
    scored = await score_metrics(
        run=timed_out_postmortem_run,
        metric_names=[METRIC],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=tmp_path / "report.json",
        monkeypatch=monkeypatch,
    )

    measurement = scored.measurement(metric_name=METRIC)
    assert measurement.score == pytest.approx(float(ROUND_COUNT))
    assert [(o.round_number, o.value) for o in measurement.per_round] == [
        (number, 1.0) for number in range(1, ROUND_COUNT + 1)
    ]
    assert scored.judge.calls == []


async def test_a_run_with_no_postmortem_writes_no_measurement(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hybrid contract, and the reason this metric has two absent cases.

    Zero would mean "postmortems ran and none was cut off", which is a claim
    about a phase that never happened. A run with no postmortem at all reports
    nothing instead.
    """
    scored = await score_metrics(
        run=metric_run,
        metric_names=[METRIC],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=tmp_path / "report.json",
        monkeypatch=monkeypatch,
    )

    assert scored.report.measurements == []


def test_an_older_run_takes_each_postmortem_ending_from_the_next_advance() -> None:
    """Before `postmortem_ended`, the advance after a postmortem recorded how it ended.

    Round 1's postmortem went idle and round 2's timed out; both are judged. The
    fork's opening advance after round 3 ended nothing, and round 3's postmortem
    has no other record, so it is left out rather than counted as not timed out.
    """
    events: list[SimulationEvent] = [
        PostmortemStarted(round_number=1),
        RoundAdvanced(round_number=2, trigger=RoundEndTrigger.ALL_AGENTS_IDLE),
        PostmortemStarted(round_number=2),
        RoundAdvanced(round_number=3, trigger=RoundEndTrigger.POSTMORTEM_TIMEOUT),
        PostmortemStarted(round_number=3),
        RoundAdvanced(round_number=4, trigger=RoundEndTrigger.FORK_AFTER_ROUND),
    ]

    assert find_postmortem_end_triggers(events=events) == {
        1: RoundEndTrigger.ALL_AGENTS_IDLE,
        2: RoundEndTrigger.POSTMORTEM_TIMEOUT,
    }


def test_a_postmortem_ended_event_wins_over_the_advance() -> None:
    """`postmortem_ended` is the authoritative record when the log has it."""
    events: list[SimulationEvent] = [
        PostmortemStarted(round_number=1),
        PostmortemEnded(round_number=1, trigger=RoundEndTrigger.POSTMORTEM_TIMEOUT),
        RoundAdvanced(round_number=2, trigger=RoundEndTrigger.ALL_AGENTS_IDLE),
    ]

    assert find_postmortem_end_triggers(events=events) == {1: RoundEndTrigger.POSTMORTEM_TIMEOUT}
