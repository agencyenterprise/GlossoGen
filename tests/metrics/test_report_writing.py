"""The report itself, rather than any one metric.

`run_scenario_evaluation` is shared by every metric, so a fault here breaks all
of them at once and none of the per-metric files would say why. It lives in this
package because it needs the same scored run they do.
"""

from pathlib import Path

import orjson
import pytest
from pydantic import ValidationError

from glossogen.evaluation.reports.evaluation_report import write_report
from glossogen.evaluation.scenario_evaluation_runner import reject_repeated_rounds
from glossogen.scenario_contract.keyed_observation import KeyedObservation
from glossogen.scenario_contract.measurement import (
    AgentObservation,
    Measurement,
    RoundNote,
    RoundObservation,
    count_flagged_rounds,
    flag_judged_rounds,
)
from glossogen.testing.metric_harness import NO_OPTIONS, MetricRun, score_metrics
from tests.metrics.conftest import METRIC_RUN_GROUP

pytestmark = METRIC_RUN_GROUP


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_report_numbers_must_be_finite(value: float) -> None:
    """Non-finite values become null in orjson and cannot be loaded as floats."""
    with pytest.raises(ValidationError):
        Measurement(
            metric_name="broken",
            score=value,
            score_unit="count",
            summary="",
            per_round=[],
            per_agent=[],
        )
    with pytest.raises(ValidationError):
        RoundObservation(round_number=1, value=value, note="")
    with pytest.raises(ValidationError):
        AgentObservation(agent_id="agent", value=value, note="")
    with pytest.raises(ValidationError):
        KeyedObservation(keys={"item": "one"}, value=value)


def test_measurement_accepts_repeated_observation_keys_from_existing_reports() -> None:
    measurement = Measurement(
        metric_name="historical",
        score=2.0,
        score_unit="count",
        summary="",
        per_round=[
            RoundObservation(round_number=1, value=1.0, note="first"),
            RoundObservation(round_number=1, value=1.0, note="second"),
        ],
        per_agent=[
            AgentObservation(agent_id="agent", value=1.0, note="first"),
            AgentObservation(agent_id="agent", value=1.0, note="second"),
        ],
    )

    assert len(measurement.per_round) == 2
    assert len(measurement.per_agent) == 2


def test_judge_notes_for_the_same_round_contribute_one_observation() -> None:
    observations = flag_judged_rounds(
        judged_rounds=[1, 2, 3],
        notes=[
            RoundNote(round_number=2, note="first phenomenon"),
            RoundNote(round_number=2, note="second phenomenon"),
            RoundNote(round_number=3, note="third phenomenon"),
        ],
        no_finding_note="nothing found",
    )

    assert [(o.round_number, o.value) for o in observations] == [(1, 0.0), (2, 1.0), (3, 1.0)]
    assert observations[0].note == "nothing found"
    assert observations[1].note == "first phenomenon\nsecond phenomenon"
    assert count_flagged_rounds(observations=observations) == 2


def test_a_note_on_a_round_the_judge_was_not_shown_is_dropped() -> None:
    """A judge that names a round outside the transcript cannot push the count past it."""
    observations = flag_judged_rounds(
        judged_rounds=[1],
        notes=[
            RoundNote(round_number=1, note="seen"),
            RoundNote(round_number=7, note="invented"),
        ],
        no_finding_note="nothing found",
    )

    assert [(o.round_number, o.value) for o in observations] == [(1, 1.0)]


def test_evaluation_rejects_a_measurement_that_repeats_a_round() -> None:
    """A repeated round would count twice in the export's round table and its round count."""
    measurement = Measurement(
        metric_name="repeats",
        score=2.0,
        score_unit="count",
        summary="",
        per_round=[
            RoundObservation(round_number=1, value=1.0, note="first"),
            RoundObservation(round_number=1, value=1.0, note="second"),
        ],
        per_agent=[],
    )

    with pytest.raises(ValueError, match=r"repeats lists rounds \[1\]"):
        reject_repeated_rounds(measurements=[measurement])


async def test_the_report_reaches_disk_in_the_shape_evaluate_writes(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything downstream reads the file, not the return value.

    The runs API, the frontend and the analysis exporters all load
    `<scenario>_report.json`. A report that is right in memory and wrong on disk
    fails only there, long after the run that produced it.
    """
    report_path = tmp_path / "report.json"
    await score_metrics(
        run=metric_run,
        metric_names=["mean_chars_per_round", "round_success"],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=report_path,
        monkeypatch=monkeypatch,
    )

    written = orjson.loads(report_path.read_bytes())
    assert written["scenario_name"] == metric_run.scenario.name()
    assert written["simulation_id"]
    assert {m["metric_name"] for m in written["measurements"]} == {
        "mean_chars_per_round",
        "round_success",
    }


async def test_a_failed_report_replace_keeps_the_previous_file(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report_path = tmp_path / "report.json"
    scored = await score_metrics(
        run=metric_run,
        metric_names=["mean_chars_per_round"],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=report_path,
        monkeypatch=monkeypatch,
    )
    previous = report_path.read_bytes()

    def fail_replace(_source: Path, _destination: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr("glossogen.evaluation.reports.evaluation_report.os.replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        await write_report(report=scored.report, report_path=report_path)

    assert report_path.read_bytes() == previous
    assert list(tmp_path.glob(".report.json.*.tmp")) == []


async def test_a_second_evaluation_keeps_the_metrics_it_did_not_rerun(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Evaluating one metric must not drop the rest of the report.

    Metrics are routinely run in separate passes, the expensive ones long after
    the cheap ones. If the second pass replaced the report instead of merging
    into it, the first pass's results would vanish with nothing to say so.
    """
    report_path = tmp_path / "report.json"
    first = await score_metrics(
        run=metric_run,
        metric_names=["mean_chars_per_round"],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=report_path,
        monkeypatch=monkeypatch,
    )
    assert first.has(metric_name="mean_chars_per_round")

    second = await score_metrics(
        run=metric_run,
        metric_names=["round_success"],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=report_path,
        monkeypatch=monkeypatch,
    )

    assert second.has(metric_name="round_success")
    assert second.has(metric_name="mean_chars_per_round"), "the earlier metric was dropped"


async def test_an_unknown_metric_name_is_rejected_before_anything_runs(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A typo in `--metrics` has to fail, not silently score less than asked.

    The error carries the available names, because that is what the caller
    needs and the list is long enough to be worth printing.
    """
    with pytest.raises(ValueError) as raised:
        await score_metrics(
            run=metric_run,
            metric_names=["mean_chars_per_round", "round_sucess"],
            judge_responses=[],
            options=NO_OPTIONS,
            report_path=tmp_path / "report.json",
            monkeypatch=monkeypatch,
        )
    assert "round_success" in str(raised.value)


async def test_another_scenarios_metric_is_rejected_before_anything_runs(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """signal_game's metrics read signal_game's events, and resolve on no other log.

    Accepting one here would score a run it cannot read, which a metric reports as
    having nothing to measure: indistinguishable from a real empty result. No report
    is written, so the cheap metric asked for beside it does not land either.
    """
    report_path = tmp_path / "report.json"
    with pytest.raises(ValueError) as raised:
        await score_metrics(
            run=metric_run,
            metric_names=["mean_chars_per_round", "excess_moves"],
            judge_responses=[],
            options=NO_OPTIONS,
            report_path=report_path,
            monkeypatch=monkeypatch,
        )

    message = str(raised.value)
    assert "Unknown metric: 'excess_moves'" in message
    assert "longest_streak" not in message, "the available list offers signal_game's metrics"
    assert not report_path.exists()


async def test_a_failing_metric_does_not_lose_the_ones_that_worked(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A judge metric with no queued answer raises; the report still lands.

    Evaluation writes what succeeded and then exits non-zero, so a run whose
    expensive metric failed keeps the cheap ones instead of having to redo
    everything.
    """
    report_path = tmp_path / "report.json"
    with pytest.raises(Exception) as raised:
        await score_metrics(
            run=metric_run,
            metric_names=["mean_chars_per_round", "neologism"],
            judge_responses=[],
            options=NO_OPTIONS,
            report_path=report_path,
            monkeypatch=monkeypatch,
        )
    assert "neologism" in str(raised.value)

    written = orjson.loads(report_path.read_bytes())
    names = {m["metric_name"] for m in written["measurements"]}
    assert names == {"mean_chars_per_round"}
