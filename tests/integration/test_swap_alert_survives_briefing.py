"""A swapped-in agent is told about the channel history it can still read.

``execute_agent_swap`` queues a new-messages alert for the successor, and the
round's briefing follows it. Both have to reach the successor.
"""

import asyncio
import json
from pathlib import Path
from typing import Literal

import pytest

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import AgentSwappedMidRun, ToolResultReceived
from glossogen.models.scheduled_events import SwapAgent
from glossogen.runners.pydantic_ai_runner import PydanticAIRunner
from glossogen.runtime.agent_run_result import AgentRunResult
from glossogen.runtime.simulation_state import SimulationRuntime
from glossogen.testing.scripted_agent import ToolTurn
from glossogen.testing.simulation_harness import never_times_out, run_simulation
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    LINK_CHANNEL_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)

SUCCESSOR = "first_agent_gen2"
SUCCESSOR_MODEL = f"scripted::{SUCCESSOR}"
READ = ToolTurn(tool_name="read_notifications", args={})


@pytest.mark.parametrize("protocol", ["legacy", "event"])
async def test_successor_hears_of_readable_history(
    protocol: Literal["event", "legacy"], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The successor's first request lands after the briefing, as a real model's does."""
    briefed = asyncio.Event()
    deliver = SimulationRuntime.deliver_round_injections
    start = PydanticAIRunner.start

    async def deliver_and_signal(self: SimulationRuntime, round_number: int) -> None:
        await deliver(self, round_number=round_number)
        if round_number == 2:
            briefed.set()

    async def start_after_briefing(
        self: PydanticAIRunner,
        agent_config: AgentConfig,
        runtime: SimulationRuntime,
        cost_tracker: dict[str, float],
    ) -> AgentRunResult:
        if agent_config.model == SUCCESSOR_MODEL:
            await briefed.wait()
        return await start(
            self, agent_config=agent_config, runtime=runtime, cost_tracker=cost_tracker
        )

    monkeypatch.setattr(SimulationRuntime, "deliver_round_injections", deliver_and_signal)
    monkeypatch.setattr(PydanticAIRunner, "start", start_after_briefing)
    scenario = SmokeScenario(
        knobs=SmokeKnobs(
            round_count=2,
            max_round_duration_seconds=45,
            model_overrides={},
            wait_protocol=protocol,
            deadlock_recovery=False,
            scheduled_events=[
                SwapAgent(
                    at_round=2,
                    agent_id=FIRST_AGENT_ID,
                    model=SUCCESSOR_MODEL,
                    provider=Provider.ANTHROPIC,
                    channel_visibility={},
                )
            ],
        )
    )
    message = ToolTurn(
        tool_name="send_message",
        args={"channel_id": LINK_CHANNEL_ID, "text": "blue means left", "force": True},
    )
    result = await run_simulation(
        scenario=scenario,
        scripts={FIRST_AGENT_ID: [READ, message], SUCCESSOR: [READ, READ], SECOND_AGENT_ID: []},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    swap = result.first_index(event_type=AgentSwappedMidRun, round_number=None)
    heard = [
        json.loads(event.result)
        for event in result.events[swap:]
        if isinstance(event, ToolResultReceived) and event.agent_id == FIRST_AGENT_ID
    ]
    assert any(n["type"] == "new_messages" and LINK_CHANNEL_ID in n["channels"] for n in heard)
    assert any(n["type"] == "new_info" and "Round 2" in n["text"] for n in heard)
    if protocol == "event":
        assert heard[0]["type"] == "new_info"
