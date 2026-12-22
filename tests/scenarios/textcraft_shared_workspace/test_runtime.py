"""The scenario through the real runner, MCP tools and game clock, with scripted models."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.messages import ModelRequest, ToolReturnPart

from glossogen.models.event import (
    AgentResumed,
    DeadlockRecovery,
    LLMResponseReceived,
    MessageSent,
    RoundAdvanced,
    ToolResultReceived,
    WaitRegistered,
)
from glossogen.run_replay.message_rewind import (
    build_rewind_state_at_event,
    build_rewind_state_from_log_end,
)
from glossogen.runtime.agent_session import AgentSession
from glossogen.scenario_contract.notification_delivery import Wake
from glossogen.scenario_contract.platform_runner_prompts import DEADLOCK_NOTICE
from glossogen.scenario_contract.scenario_tool import SCENARIO_TOOL_TIMEOUT_SECONDS
from glossogen.scenarios.textcraft_shared_workspace.events import (
    WorkspaceActionExecuted,
    WorkspaceCraftCompleted,
    WorkspaceMessageContextDelivered,
    WorkspaceRequestReleased,
    WorkspaceRoundResolved,
)
from glossogen.scenarios.textcraft_shared_workspace.scenario import (
    TextcraftSharedWorkspaceScenario,
)
from glossogen.testing.scenario_runtime import (
    assert_no_agent_crashed,
    assert_round_loop_completed,
    build_scenario,
)
from glossogen.testing.scripted_agent import EventGate, GatedTurn, ScriptedTurn, ToolTurn
from glossogen.testing.simulation_harness import (
    SimulationResult,
    never_times_out,
    resume_simulation,
    run_simulation,
)

pytestmark = pytest.mark.xdist_group("textcraft_shared_workspace")

SMALL: dict[str, Any] = {
    "crafter_count": 2,
    "steps_per_agent": 1,
    "pool_agent_count": 2,
    "dag_cross_edge_density": 0.0,
    "virtual_clock": False,
    "max_round_duration_seconds": 30,
}


def build(preset_name: str, overrides: dict[str, Any]) -> TextcraftSharedWorkspaceScenario:
    scenario = build_scenario(
        scenario_name="textcraft_shared_workspace",
        preset_name=preset_name,
        overrides={**SMALL, **overrides},
    )
    assert isinstance(scenario, TextcraftSharedWorkspaceScenario)
    return scenario


def witness(scenario: TextcraftSharedWorkspaceScenario) -> list[str]:
    task = scenario._tasks[0]  # pyright: ignore[reportPrivateUsage]
    return [command for _, command in task.witness]


def read() -> ToolTurn:
    return ToolTurn(tool_name="read_notifications", args={})


def act(command: str) -> ToolTurn:
    return ToolTurn(tool_name="act", args={"command": command})


def finish() -> ToolTurn:
    return ToolTurn(tool_name="finish_round", args={})


def wait_for_message(timeout_s: float | None) -> ToolTurn:
    args: dict[str, object] = {}
    if timeout_s is not None:
        args["timeout_s"] = timeout_s
    return ToolTurn(tool_name="read_notifications", args=args)


def send(text: str) -> ToolTurn:
    return ToolTurn(tool_name="send_message", args={"text": text})


def once_waiting_for_a_message(agent_id: str) -> EventGate:
    """Holds a script until ``agent_id`` has received its briefing."""
    return EventGate(
        matches=lambda event: event["event_type"] == "tool_result_received"
        and event["agent_id"] == agent_id
        and event["tool_name"] == "read_notifications",
        description=f"{agent_id} waits for a message",
    )


def waits_for(result: SimulationResult, wait_for: str) -> list[WaitRegistered]:
    return [e for e in result.of_type(event_type=WaitRegistered) if e.wait_for == wait_for]


def resume_of(result: SimulationResult, wait: WaitRegistered) -> AgentResumed:
    return next(e for e in result.of_type(event_type=AgentResumed) if e.wait_id == wait.wait_id)


async def run(
    scenario: TextcraftSharedWorkspaceScenario,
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


def resolved(result: SimulationResult) -> WorkspaceRoundResolved:
    return result.of_type(event_type=WorkspaceRoundResolved)[0]


async def test_a_team_crafting_every_target_wins_the_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={})
    first, second = witness(scenario=scenario)
    scripts: dict[str, list[ScriptedTurn]] = {
        "crafter_1": [read(), act(command=first), finish()],
        "crafter_2": [read(), act(command=second), finish()],
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    assert_round_loop_completed(result=result, round_count=1)
    outcome = resolved(result=result)
    assert outcome.success
    assert outcome.trigger == "all_targets_satisfied"
    actions = result.of_type(event_type=WorkspaceActionExecuted)
    assert [action.version for action in actions] == [1, 2]
    assert all("Depot now" in action.observation for action in actions)


async def test_a_message_wakes_a_waiting_teammate_and_is_delivered_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={})
    first, second = witness(scenario=scenario)
    note = "I take column one."
    # Without the gate, crafter_1 can send before crafter_2 reads its briefing.
    # The note then arrives with the briefing, and crafter_2 waits for a message
    # nobody sends.
    scripts: dict[str, list[GatedTurn]] = {
        "crafter_1": [
            read(),
            once_waiting_for_a_message(agent_id="crafter_2"),
            send(text=note),
            act(command=first),
            finish(),
        ],
        "crafter_2": [read(), wait_for_message(timeout_s=None), act(command=second), finish()],
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    outcome = resolved(result=result)
    assert outcome.success
    assert outcome.characters_used == len(note)
    waits = [w for w in waits_for(result=result, wait_for="any") if w.agent_id == "crafter_2"][1:2]
    assert [e.agent_id for e in waits] == ["crafter_2"]
    assert "new_notification" in resume_of(result=result, wait=waits[0]).wake_reasons
    briefing, message_wake = [
        json.loads(e.result)
        for e in result.of_type(event_type=ToolResultReceived)
        if e.agent_id == "crafter_2" and e.tool_name == "read_notifications"
    ][:2]
    assert [entry["type"] for entry in briefing["lifecycle"]] == ["new_info"]
    assert "TEAM TASK" in briefing["lifecycle"][0]["text"]
    assert note not in briefing["workspace"]
    assert note in message_wake["workspace"]
    deliveries = result.of_type(event_type=WorkspaceMessageContextDelivered)
    assert [(e.agent_id, e.delivery_carrier) for e in deliveries] == [("crafter_2", "wake")]
    receipt = next(
        e.result
        for e in result.of_type(event_type=ToolResultReceived)
        if e.tool_name == "send_message"
    )
    assert '"status": "sent"' in receipt and "Depot now" in receipt


@pytest.mark.parametrize("round_count", [1, 2])
async def test_finish_is_a_round_claim_and_the_next_round_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, round_count: int
) -> None:
    scenario = build(preset_name="knobs_default", overrides={"round_count": round_count})
    scripts: dict[str, list[ScriptedTurn]] = {
        agent: [read(), *[finish() for _ in range(round_count)]]
        for agent in ("crafter_1", "crafter_2")
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    assert_round_loop_completed(result=result, round_count=round_count)
    outcomes = result.of_type(event_type=WorkspaceRoundResolved)
    assert len(outcomes) == round_count
    assert all(e.trigger == "all_agents_finished" and not e.success for e in outcomes)


async def test_a_team_parked_without_deadlines_ends_the_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={})
    scripts: dict[str, list[ScriptedTurn]] = {
        agent: [read(), *[wait_for_message(timeout_s=None) for _ in range(3)]]
        for agent in ("crafter_1", "crafter_2")
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    assert resolved(result=result).trigger == "all_agents_waiting"
    resumed = [
        resume_of(result=result, wait=w)
        for w in waits_for(result=result, wait_for="any")
        if "released" in resume_of(result=result, wait=w).wake_reasons
    ]
    assert len(resumed) == 4
    assert all(e.wake_reasons == ["released"] and not e.terminated for e in resumed)
    assert [e.attempt for e in result.of_type(event_type=DeadlockRecovery)] == [1, 2]
    notices = [
        event
        for event in result.of_type(event_type=ToolResultReceived)
        if DEADLOCK_NOTICE in event.result
    ]
    assert len(notices) == 4


async def test_a_wait_with_a_timeout_wakes_on_its_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={"virtual_clock": True})
    scripts: dict[str, list[ScriptedTurn]] = {
        "crafter_1": [read(), wait_for_message(timeout_s=5), finish()],
        "crafter_2": [read(), finish()],
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    wake = resume_of(
        result=result,
        wait=next(w for w in waits_for(result=result, wait_for="any") if w.deadline_s == 5),
    )
    assert wake.wake_reasons == ["timeout"]
    assert wake.waited_seconds == 5.0


async def test_silent_agents_are_offered_no_channel_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_no_comms", overrides={})
    scripts: dict[str, list[ScriptedTurn]] = {
        agent: [read(), send(text="hi"), finish()] for agent in ("crafter_1", "crafter_2")
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    assert not result.messages_on(channel_id="workspace")
    assert resolved(result=result).characters_used == 0


async def test_effects_follow_simulated_latency_not_arrival_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(
        preset_name="knobs_default",
        overrides={"virtual_clock": True, "virtual_output_tokens_per_second": 10.0},
    )
    first, second = witness(scenario=scenario)
    long_message = " ".join(f"word{index}" for index in range(300))
    # crafter_1 first writes a long message, so its craft lands late in virtual
    # time; crafter_2 crafts at once. The scripted model answers both instantly.
    scripts: dict[str, list[ScriptedTurn]] = {
        "crafter_1": [
            read(),
            send(text=long_message),
            act(command=second),
            finish(),
        ],
        "crafter_2": [read(), act(command=first), finish()],
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    releases = [
        e for e in result.of_type(event_type=WorkspaceRequestReleased) if e.agent_id == "crafter_1"
    ]
    briefing_release, message_release, craft_release = releases[:3]
    assert message_release.started_at_s == briefing_release.completed_at_s
    assert message_release.completed_at_s > 20.0
    assert craft_release.started_at_s == message_release.completed_at_s
    actions = result.of_type(event_type=WorkspaceActionExecuted)
    assert [action.agent_id for action in actions] == ["crafter_2", "crafter_1"]
    first_time, second_time = [action.virtual_time_s for action in actions]
    assert first_time is not None and second_time is not None
    assert first_time < message_release.completed_at_s < second_time
    outcome = resolved(result=result)
    assert outcome.success
    assert outcome.virtual_elapsed_seconds == second_time


@pytest.mark.parametrize("split", [True, False])
async def test_timed_crafts_overlap_across_agents_and_queue_within_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, split: bool
) -> None:
    overrides: dict[str, Any] = {"virtual_clock": True, "craft_duration_s": 20.0}
    if not split:
        overrides.update(pool_agent_count=1, comms_enabled=False)
    scenario = build(preset_name="knobs_default", overrides=overrides)
    first, second = witness(scenario=scenario)
    scripts: dict[str, list[ScriptedTurn]] = {
        "crafter_1": [read(), act(command=first), act(command=second), finish()]
    }
    if split:
        scripts = {
            "crafter_1": [read(), act(command=first), finish()],
            "crafter_2": [read(), act(command=second), finish()],
        }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    starts = result.of_type(event_type=WorkspaceActionExecuted)
    landings = result.of_type(event_type=WorkspaceCraftCompleted)
    assert len(starts) == len(landings) == 2
    assert all(count < 0 for start in starts for count in start.delta.values())
    assert all(count > 0 for landing in landings for count in landing.delta.values())
    assert all(landing.virtual_time_s - landing.started_at_s == 20.0 for landing in landings)
    outcome = resolved(result=result)
    assert outcome.success
    makespan = outcome.virtual_elapsed_seconds
    assert makespan is not None
    assert makespan == max(landing.virtual_time_s for landing in landings)
    if split:
        assert 20.0 < makespan < 25.0
    else:
        assert makespan > 40.0


async def test_released_responses_are_charged_to_the_team_token_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={"team_token_limit": 1})
    scripts: dict[str, list[ScriptedTurn]] = {
        agent: [read(), finish()] for agent in ("crafter_1", "crafter_2")
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    assert resolved(result=result).trigger == "team_tokens_exhausted"


async def test_the_end_of_the_run_wakes_a_parked_agent_with_done_and_its_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={})
    scripts: dict[str, list[ScriptedTurn]] = {
        "crafter_1": [read(), finish()],
        "crafter_2": [read(), send(text="Still here?"), finish()],
    }
    result = await run(
        scenario=scenario, scripts=scripts, tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    last = json.loads(
        [
            e.result
            for e in result.of_type(event_type=ToolResultReceived)
            if e.agent_id == "crafter_1" and e.tool_name == "read_notifications"
        ][-1]
    )
    assert last["type"] == "done"
    assert [entry["type"] for entry in last["lifecycle"]] == ["done"]


def test_a_timed_craft_may_run_for_the_whole_round() -> None:
    timed = build(
        preset_name="knobs_default", overrides={"virtual_clock": True, "craft_duration_s": 20.0}
    )
    instant = build(preset_name="knobs_default", overrides={"virtual_clock": True})
    assert timed.scenario_tool_timeout_s() == timed.get_knobs().max_round_duration_seconds
    assert instant.scenario_tool_timeout_s() == SCENARIO_TOOL_TIMEOUT_SECONDS


def test_a_resumed_run_carries_virtual_time_on_from_its_latest_release() -> None:
    scenario = build(preset_name="knobs_default", overrides={"virtual_clock": True})
    releases = [
        WorkspaceRequestReleased(
            round_number=1,
            agent_id="crafter_1",
            started_at_s=started,
            completed_at_s=started + 2.0,
            output_tokens=50,
        )
        for started in (0.0, 40.0, 12.0)
    ]
    scenario.restore_state_from_events(events=releases)
    assert scenario.clock_now_s() == 42.0


@pytest.mark.parametrize("carrier", ["act", "send", "observe", "wake"])
async def test_resume_of_older_run_keeps_only_undelivered_inline_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, carrier: str
) -> None:
    """Cut a pre-snapshot log after a second message, before the teammate reads it."""
    scenario = build(preset_name="knobs_default", overrides={})
    receive = {
        "act": act(command=witness(scenario=scenario)[0]),
        "send": send(text="On it"),
        "observe": ToolTurn(tool_name="observe", args={}),
        "wake": read(),
    }[carrier]
    sent = EventGate(
        matches=lambda event: event["event_type"] == "message_sent",
        description="first message sent",
    )
    first = "Use the blue lever"
    second = "Then use the red one"
    seen = EventGate(
        matches=lambda event: event["event_type"] == "tool_result_received"
        and event["agent_id"] == "crafter_2"
        and first in str(event["result"]),
        description="first message delivered inline",
    )
    played = await run(
        scenario=scenario,
        scripts={
            "crafter_1": [
                read(),
                once_waiting_for_a_message(agent_id="crafter_2"),
                send(text=first),
                seen,
                send(text=second),
                finish(),
            ],
            "crafter_2": [read(), sent, receive, read(), finish()],
        },
        tmp_path=tmp_path / "original",
        monkeypatch=monkeypatch,
    )
    last = played.of_type(event_type=MessageSent)[-1]
    assert last.message.text == second
    resumed_dir = tmp_path / "resumed"
    resumed_dir.mkdir()
    records: list[str] = []
    for line in played.log_path.read_text().splitlines():
        record = json.loads(line)
        record.pop("channel_read_counts", None)
        records.append(json.dumps(record))
        if record["event_id"] == last.event_id:
            break
    (resumed_dir / f"{scenario.name()}.jsonl").write_text("\n".join(records) + "\n")
    result = await resume_simulation(
        scenario=build(preset_name="knobs_default", overrides={}),
        scripts={
            "crafter_1": [finish()],
            "crafter_2": [ToolTurn(tool_name="observe", args={}), finish()],
        },
        run_dir=resumed_dir,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    prefix = result.events[: len(records)]
    [delivery] = [
        event
        for event in prefix
        if isinstance(event, WorkspaceMessageContextDelivered) and event.agent_id == "crafter_2"
    ]
    assert delivery.delivery_carrier == carrier
    # A cut before the tool returns leaves the first message unread.
    before = build_rewind_state_at_event(
        events=prefix, target_event_id=delivery.event_id, cutoff_round=None, agent_filters={}
    )
    assert before.channel_read_counts.get("crafter_2", {}).get("workspace", 0) == 0
    [observation] = [
        event.result
        for event in result.events[len(records) :]
        if isinstance(event, ToolResultReceived) and event.tool_name == "observe"
    ]
    assert second in observation
    assert first not in observation


async def test_resume_continues_a_virtual_wait_without_an_extra_model_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cut after a timer was registered. It must fire before the agent acts again."""
    scenario = build(preset_name="knobs_default", overrides={"virtual_clock": True})
    played = await run(
        scenario=scenario,
        scripts={
            "crafter_1": [read(), wait_for_message(timeout_s=5), finish()],
            "crafter_2": [read(), finish()],
        },
        tmp_path=tmp_path / "original",
        monkeypatch=monkeypatch,
    )
    timer = next(w for w in played.of_type(event_type=WaitRegistered) if w.deadline_s == 5)
    assert timer.virtual_deadline_s is not None
    lines = played.log_path.read_text().splitlines(keepends=True)
    cut = next(i for i, line in enumerate(lines) if timer.event_id in line) + 1
    resumed_dir = tmp_path / "resumed"
    resumed_dir.mkdir()
    (resumed_dir / f"{scenario.name()}.jsonl").write_text("".join(lines[:cut]))
    result = await resume_simulation(
        scenario=build(preset_name="knobs_default", overrides={"virtual_clock": True}),
        scripts={"crafter_1": [finish()], "crafter_2": [finish()]},
        run_dir=resumed_dir,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    resumed = resume_of(result=result, wait=timer)
    assert resumed.wake_reasons == ["timeout"]
    assert resumed.waited_seconds == pytest.approx(5.0)
    call = next(
        c
        for c in result.tool_calls(tool_name="read_notifications")
        if c.arguments.get("timeout_s") == 5
    )
    returns = [
        e for e in result.of_type(event_type=ToolResultReceived) if e.call_id == call.call_id
    ]
    assert len(returns) == 1
    wake = json.loads(returns[0].result)
    assert wake["wake_reasons"] == ["timeout"]
    assert wake["workspace"]
    # Even a second interruption immediately after the tool result must
    # preserve that wake and must not start the same timer again.
    state = build_rewind_state_from_log_end(
        events=result.events[: result.events.index(returns[0]) + 1], agent_filters={}
    )
    assert not state.pending_timers
    assert [
        part.content
        for message in state.agent_message_histories[call.agent_id]
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart) and part.tool_call_id == call.call_id
    ] == [returns[0].result]
    assert sum(w.wait_id == timer.wait_id for w in result.of_type(event_type=WaitRegistered)) == 1


async def test_act_cannot_spend_the_next_task_pool_before_reading_the_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build(preset_name="knobs_default", overrides={"round_count": 2})
    next_task = scenario._tasks[1]  # pyright: ignore[reportPrivateUsage]
    command = next_task.witness[0][1]
    boundary = asyncio.Event()
    held = asyncio.Event()
    original_wait = AgentSession.wait_for_phase

    async def wait_for_phase(self: AgentSession) -> None:
        if self.agent_id == "crafter_1" and boundary.is_set():
            held.set()
        await original_wait(self)

    monkeypatch.setattr(AgentSession, "wait_for_phase", wait_for_phase)
    original_read = scenario.read_notifications
    original_end = scenario.on_round_ended

    async def delayed_read(agent_id: str, wake: Wake) -> str:
        result = await original_read(agent_id=agent_id, wake=wake)
        if agent_id == "crafter_1":
            await boundary.wait()
        return result

    async def close_round(round_number: int, trigger: str) -> None:
        boundary.set()
        await held.wait()
        await original_end(round_number=round_number, trigger=trigger)

    monkeypatch.setattr(scenario, "read_notifications", delayed_read)
    monkeypatch.setattr(scenario, "on_round_ended", close_round)
    result = await run(
        scenario=scenario,
        scripts={
            "crafter_1": [read(), act(command=command), read(), act(command=command), finish()],
            "crafter_2": [
                read(),
                *[act(command=c) for c in witness(scenario=scenario)],
                finish(),
                finish(),
            ],
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )
    actions = [
        event
        for event in result.of_type(event_type=WorkspaceActionExecuted)
        if event.round_number == 2
    ]
    assert len(actions) == 1 and actions[0].agent_id == "crafter_1"
    replies = [
        e.result
        for e in result.of_type(event_type=ToolResultReceived)
        if e.agent_id == "crafter_1" and e.tool_name == "act"
    ]
    assert "read_notifications()" in replies[0]
    response = next(
        event
        for event in result.of_type(event_type=LLMResponseReceived)
        if event.agent_id == "crafter_1"
    )
    assert response.tool_calls[0].tool_name == "read_notifications"
    assert result.events.index(response) < result.first_index(
        event_type=RoundAdvanced, round_number=2
    )
