"""Scripted turns and a runner for signal_game round-loop tests."""

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from glossogen.scenarios.signal_game.ids import PLAYER_A, PLAYER_B
from glossogen.scenarios.signal_game.monitor import MonitorReading
from glossogen.scenarios.signal_game.scenario import SignalGameScenario
from glossogen.testing.scenario_runtime import assert_no_agent_crashed, build_scenario
from glossogen.testing.scripted_agent import GatedTurn, ScriptedTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation
from glossogen.testing.stub_llm_provider import StubLLMProvider

ONE_ROUND: dict[str, Any] = {"round_count": 1}
"""Round 1 under seed 42: player_a's grid is red red / green blue, player_b's is
blue blue / red red, and both start on row 2, col 2 (player_a on blue, player_b on red)."""


def build(preset_name: str, overrides: dict[str, Any]) -> SignalGameScenario:
    scenario = build_scenario(
        scenario_name="signal_game", preset_name=preset_name, overrides=overrides
    )
    assert isinstance(scenario, SignalGameScenario)
    return scenario


def read() -> ToolTurn:
    return ToolTurn(tool_name="read_notifications", args={})


def wait_for_next_round() -> ToolTurn:
    return ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"})


def move(directions: list[str]) -> ToolTurn:
    return ToolTurn(
        tool_name="move", args={"directions": directions, "reasoning": "Scripted move."}
    )


def end_round() -> ToolTurn:
    return ToolTurn(tool_name="end_round", args={"reasoning": "Scripted end."})


async def play(
    scenario: SignalGameScenario,
    scripts: Mapping[str, Sequence[GatedTurn]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    async with asyncio.timeout(60):
        result = await run_simulation(
            scenario=scenario,
            scripts=scripts,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        )
    assert_no_agent_crashed(result=result)
    return result


def with_stub_monitor(
    scenario: SignalGameScenario, monkeypatch: pytest.MonkeyPatch, guessed_words: list[str]
) -> StubLLMProvider:
    """Put a stub in the monitor's place that names ``guessed_words`` in turn."""
    stub = StubLLMProvider()
    for word in guessed_words:
        stub.queue(
            response=MonitorReading(
                player_a_message="a word",
                player_b_message="the same word",
                guessed_word=word,
                explanation="Scripted reading.",
                protocol="Scripted protocol.",
            )
        )
    monkeypatch.setattr(scenario, "monitor", stub)
    return stub


async def play_three_rounds_monitoring_two_and_three(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sees_earlier_grids: bool
) -> tuple[SimulationResult, StubLLMProvider]:
    """Round 1 is free, rounds 2 and 3 are monitored; the stub names lamp twice."""
    scenario = build(
        preset_name="knobs_words_monitor",
        overrides={
            "round_count": 3,
            "monitored_rounds": [2, 3],
            "monitor_sees_earlier_grids": sees_earlier_grids,
        },
    )
    stub = with_stub_monitor(
        scenario=scenario, monkeypatch=monkeypatch, guessed_words=["lamp", "lamp"]
    )
    one_round: list[ScriptedTurn] = [end_round(), wait_for_next_round()]
    scripts: dict[str, list[ScriptedTurn]] = {
        PLAYER_A: [read(), move(directions=["right"]), *one_round, *one_round, *one_round],
        PLAYER_B: [read(), move(directions=["up"]), *one_round, *one_round, *one_round],
    }
    result = await play(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    return result, stub
