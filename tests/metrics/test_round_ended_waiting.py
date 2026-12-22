"""A recovered stall and a persistent stall contribute different scores."""

from pathlib import Path

import pytest

from glossogen.models.event import DeadlockRecovery
from glossogen.testing.metric_harness import NO_OPTIONS, MetricRun, score_metrics
from glossogen.testing.scripted_agent import ToolTurn
from glossogen.testing.simulation_harness import never_times_out, run_simulation
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)


async def test_only_the_round_that_exhausted_recovery_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = SmokeScenario(
        knobs=SmokeKnobs(round_count=2, max_round_duration_seconds=45, model_overrides={})
    )
    read = ToolTurn(tool_name="read_notifications", args={})
    finish = ToolTurn(tool_name="finish_round", args={})
    # Both agents finish after one notice. Their finish calls receive the
    # second briefing, then they wait through both notices in round two.
    simulation = await run_simulation(
        scenario=scenario,
        scripts={
            agent: [read, read, finish, read, read, read]
            for agent in (FIRST_AGENT_ID, SECOND_AGENT_ID)
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    recoveries = simulation.of_type(event_type=DeadlockRecovery)
    assert [(e.round_number, e.attempt) for e in recoveries] == [(1, 1), (2, 1), (2, 2)]
    report = await score_metrics(
        run=MetricRun(
            scenario=scenario, run_dir=tmp_path, log_path=simulation.log_path, simulation=simulation
        ),
        metric_names=["round_ended_waiting", "round_ended_idle"],
        judge_responses=[],
        options=NO_OPTIONS,
        report_path=tmp_path / "report.json",
        monkeypatch=monkeypatch,
    )
    waiting = report.measurement(metric_name="round_ended_waiting")
    assert waiting.score == 1
    assert [(o.value, o.note) for o in waiting.per_round] == [
        (0, "all_agents_finished"),
        (1, "all_agents_waiting"),
    ]
    assert report.measurement(metric_name="round_ended_idle").score == 0
