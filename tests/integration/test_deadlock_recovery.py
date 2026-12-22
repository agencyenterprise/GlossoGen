"""Benchmark waits through the real runner, clock, scoring and event log."""

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from glossogen.models.event import (
    AgentResumed,
    DeadlockRecovery,
    RoundEnded,
    RoundResultRecorded,
    SimulationEnded,
    WorldEventDelivered,
)
from glossogen.run_replay.message_rewind import build_rewind_state_at_event
from glossogen.scenarios.veyru.stabilization_judge import StabilizationJudgment
from glossogen.testing.scenario_runtime import assert_no_agent_crashed, build_scenario
from glossogen.testing.scripted_agent import ScriptedTurn, ToolTurn
from glossogen.testing.simulation_harness import never_times_out, run_simulation
from tests.scenarios.custom_tool_harness import stub_the_judge
from tests.scenarios.signal_game.signal_game_play import end_round
from tests.scenarios.spot_the_intersection.conftest import TEAM_A, answer_of, submit

READ = ToolTurn(tool_name="read_notifications", args={})
MESSAGE = ToolTurn(tool_name="read_notifications", args={})
FINISHED = ToolTurn(tool_name="finish_round", args={})


@pytest.mark.parametrize(("recover", "waits"), [(False, 1), (True, 1), (True, 2)])
async def test_intersection_only_wakes_the_two_missing_viewers(
    recover: bool, waits: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two submit and two wait for messages, as in benchmark run 1797004401."""
    overrides: dict[str, object] = {"round_count": 1}
    overrides["deadlock_recovery"] = recover
    scenario = build_scenario(
        scenario_name="spot_the_intersection", preset_name="knobs_benchmark", overrides=overrides
    )
    answer = submit(obj=answer_of(scenario=scenario))
    result = await run_simulation(
        scenario=scenario,
        scripts={
            TEAM_A[0]: [READ, *([MESSAGE] * waits), answer, FINISHED],
            TEAM_A[1]: [READ, answer, FINISHED],
            TEAM_A[2]: [READ, answer, READ],
            TEAM_A[3]: [READ, *([MESSAGE] * waits), answer, FINISHED],
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    assert result.of_type(event_type=SimulationEnded)
    [verdict] = result.of_type(event_type=RoundResultRecorded)
    assert verdict.success is recover
    attempts = result.of_type(event_type=DeadlockRecovery)
    if recover:
        assert [e.attempt for e in attempts] == list(range(1, waits + 1))
        assert all(e.agent_ids == [TEAM_A[0], TEAM_A[3]] for e in attempts)
        state = build_rewind_state_at_event(
            events=result.events,
            target_event_id=attempts[-1].event_id,
            cutoff_round=None,
            agent_filters={},
        )
        assert state.deadlock_attempts == waits
    else:
        assert not attempts
        assert "only 2/4" in verdict.reason


@pytest.mark.parametrize("budget", [150, 300])
async def test_veyru_keeps_the_finished_engineer_asleep_and_resets_the_limit(
    budget: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build_scenario(
        scenario_name="veyru",
        preset_name=f"knobs_benchmark_budget_{budget}",
        overrides={
            "deadlock_recovery": True,
            "round_count": 2,
            "postmortem_enabled": False,
            "postmortem_after_swap": False,
        },
    )
    judge = stub_the_judge(
        monkeypatch=monkeypatch, verdict=StabilizationJudgment(match=False, explanation="stub")
    )
    action = ToolTurn(tool_name="stabilize_veyru", args={"action": "Apply the suggested fix."})
    result = await run_simulation(
        scenario=scenario,
        scripts={
            "field_observer": [READ, READ, action, *([MESSAGE] * 7)],
            # The collapse notice precedes the next briefing in the queue.
            "stabilization_engineer": [READ, FINISHED, READ, FINISHED],
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    assert result.of_type(event_type=SimulationEnded)
    assert judge.calls
    recoveries = result.of_type(event_type=DeadlockRecovery)
    assert [(e.round_number, e.attempt) for e in recoveries] == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert all(e.agent_ids == ["field_observer"] for e in recoveries)
    assert [e.trigger for e in result.of_type(event_type=RoundEnded)] == ["all_agents_waiting"] * 2


@pytest.mark.parametrize(
    ("wait_for", "expected"),
    [("any", "both_finished"), ("message", "round_timeout"), ("next_round", "all_agents_finished")],
)
async def test_only_active_timers_keep_signal_game_open(
    wait_for: str, expected: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drive timers only after a clock tick has seen both players parked."""
    scenario = build_scenario(
        scenario_name="signal_game",
        preset_name="knobs_benchmark",
        overrides={"wait_protocol": "legacy", "round_count": 1},
    )
    timers: dict[str, Callable[[], None]] = {}

    def schedule(agent_id: str, timeout_s: float, fire: Callable[[], None]) -> Callable[[], None]:
        assert timeout_s in (40, 90)
        timers[agent_id] = fire

        def cancel() -> None:
            timers.pop(agent_id, None)

        return cancel

    parked_ticks = 0

    def phase_over(age: float, limit: float) -> bool:
        nonlocal parked_ticks
        _ = age, limit
        if len(timers) != 2:
            return False
        parked_ticks += 1
        if wait_for == "next_round":
            # Both players declared completion. The first idle check must
            # finish the round before the next tick reaches its phase limit.
            return parked_ticks > 1
        if expected == "round_timeout":
            return True
        for fire in timers.values():
            asyncio.get_running_loop().call_soon(fire)
        return False

    monkeypatch.setattr(scenario, "schedule_wait_timeout", schedule)
    scripts: dict[str, list[ScriptedTurn]] = {
        player: [
            READ,
            ToolTurn(
                tool_name="read_notifications", args={"wait_for": wait_for, "timeout_s": seconds}
            ),
            end_round(),
            FINISHED,
        ]
        for player, seconds in (("player_a", 90), ("player_b", 40))
    }
    result = await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=phase_over,
    )
    assert_no_agent_crashed(result=result)
    assert result.of_type(event_type=SimulationEnded)
    assert not result.of_type(event_type=DeadlockRecovery)
    [ending] = result.of_type(event_type=RoundEnded)
    timeouts = [
        e.agent_id for e in result.of_type(event_type=AgentResumed) if "timeout" in e.wake_reasons
    ]
    assert ending.trigger == expected
    if expected == "both_finished":
        assert sorted(timeouts) == ["player_a", "player_b"]
    else:
        assert not timeouts


@pytest.mark.parametrize(
    "scenario_name", ["veyru", "satellite_contact_window", "warehouse_robot_recovery"]
)
async def test_finishing_without_solving_explains_why_the_round_failed(
    scenario_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build_scenario(
        scenario_name=scenario_name, preset_name="knobs_default", overrides={"round_count": 1}
    )
    agents = scenario.get_agents(default_model="m", default_provider="anthropic")
    result = await run_simulation(
        scenario=scenario,
        scripts={agent.agent_id: [READ, FINISHED] for agent in agents},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    [ending] = result.of_type(event_type=RoundEnded)
    assert ending.trigger == "all_agents_finished"
    assert not result.of_type(event_type=DeadlockRecovery)
    assert any(
        "Agents stopped acting before" in event.text
        for event in result.of_type(event_type=WorldEventDelivered)
    )
