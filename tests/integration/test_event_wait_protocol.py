"""Event-driven waits against the benchmark scenarios and the real agent runner."""

import asyncio
import json
from pathlib import Path

import pytest

from glossogen.models.event import (
    AgentRegistered,
    AgentResumed,
    DeadlockRecovery,
    MessageSent,
    RoundEnded,
    ToolCallInvoked,
    ToolResultReceived,
    WaitRegistered,
)
from glossogen.run_storage.run_archive import recorded_wait_settings
from glossogen.scenario_contract.recorded_scenario_rebuild import build_recorded_scenario
from glossogen.scenario_contract.scenario_world import WorldContext
from glossogen.scenarios.veyru.stabilization_judge import StabilizationJudgment
from glossogen.testing.scenario_runtime import assert_no_agent_crashed, build_scenario
from glossogen.testing.scripted_agent import EventGate, GatedTurn, ToolTurn
from glossogen.testing.simulation_harness import never_times_out, resume_simulation, run_simulation
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)
from tests.scenarios.custom_tool_harness import stub_the_judge
from tests.scenarios.spot_the_intersection.conftest import TEAM_A

READ = ToolTurn(tool_name="read_notifications", args={})
FINISH = ToolTurn(tool_name="finish_round", args={})
CHANNEL = ToolTurn(tool_name="read_channel", args={"channel_id": "link", "last_n": 10})


def send(text: str) -> ToolTurn:
    """A task message on the benchmark link."""
    return ToolTurn(
        tool_name="send_message", args={"channel_id": "link", "text": text, "force": True}
    )


@pytest.mark.parametrize(
    "protocol,recovery,expected", [("legacy", True, 1), ("event", True, 2), ("event", False, 2)]
)
async def test_veyru_contact_after_finishing(
    protocol: str, recovery: bool, expected: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduce the ordering in 1797877024 round 5, waiting for the engineer to park."""
    scenario = build_scenario(
        scenario_name="veyru",
        preset_name="knobs_benchmark_budget_300",
        overrides={
            "wait_protocol": protocol,
            "deadlock_recovery": recovery,
            "round_count": 1,
            "postmortem_enabled": False,
            "postmortem_after_swap": False,
        },
    )
    finished = FINISH
    if protocol == "legacy":
        finished = ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"})
    parked = EventGate(
        matches=lambda event: event["event_type"] == "wait_registered"
        and event["agent_id"] == "stabilization_engineer"
        and event["wait_for"] == "next_round",
        description="engineer finished",
    )
    scripts: dict[str, list[GatedTurn]] = {
        "field_observer": [READ, parked, send("Which valve?"), READ, CHANNEL, finished],
        "stabilization_engineer": [READ, finished, CHANNEL, send("Left."), finished],
    }
    result = await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    messages = result.of_type(event_type=MessageSent)
    assert len(messages) == expected
    if protocol == "event":
        assert not result.of_type(event_type=DeadlockRecovery)
        assert any("new_message" in e.wake_reasons for e in result.of_type(event_type=AgentResumed))
    else:
        assert len(result.of_type(event_type=DeadlockRecovery)) == 1
    assert [e.trigger for e in result.of_type(event_type=RoundEnded)] == ["all_agents_finished"]


async def test_spot_repeated_observations_park(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unchanged channel cannot sustain the read loop seen in 1797875033 round 14."""
    scenario = build_scenario(
        scenario_name="spot_the_intersection",
        preset_name="knobs_benchmark",
        overrides={"round_count": 1, "postmortem_enabled": False},
    )
    poll = ToolTurn(tool_name="read_channel", args={"channel_id": "link_a", "last_n": 10})
    scripts: dict[str, list[GatedTurn]] = {agent: [READ, FINISH] for agent in TEAM_A}
    scripts[TEAM_A[0]] = [READ, *([poll] * 150)]
    result = await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    assert [e.trigger for e in result.of_type(event_type=RoundEnded)] == ["all_agents_waiting"]
    assert (
        len(
            [e for e in result.of_type(event_type=ToolCallInvoked) if e.tool_name == "read_channel"]
        )
        == 3
    )
    assert all(w.deadline_s is None for w in result.of_type(event_type=WaitRegistered))
    assert not result.of_type(event_type=DeadlockRecovery)


async def test_repeating_an_action_does_not_park_the_observer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only channel reads should park when the same result keeps coming back."""
    scenario = build_scenario(
        scenario_name="veyru",
        preset_name="knobs_benchmark_budget_300",
        overrides={
            "round_count": 1,
            "postmortem_enabled": False,
            "postmortem_after_swap": False,
        },
    )
    attempts = 96
    verdict = StabilizationJudgment(match=False, explanation="stub")
    judge = stub_the_judge(monkeypatch=monkeypatch, verdict=verdict)
    for _ in range(attempts - len(judge.responses)):
        judge.queue(response=verdict)
    attempt = ToolTurn(tool_name="stabilize_veyru", args={"action": "Try again."})
    result = await run_simulation(
        scenario=scenario,
        scripts={
            "field_observer": [READ, *[attempt] * attempts, FINISH],
            "stabilization_engineer": [READ, FINISH],
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    assert len(judge.calls) == attempts
    assert [e.trigger for e in result.of_type(event_type=RoundEnded)] == ["all_agents_finished"]


async def test_event_waits_offer_no_wall_timers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = build_scenario(
        scenario_name="signal_game", preset_name="knobs_benchmark", overrides={"round_count": 1}
    )
    timed = ToolTurn(tool_name="read_notifications", args={"timeout_s": 90})
    result = await run_simulation(
        scenario=scenario,
        scripts={agent: [READ, timed, FINISH] for agent in ("player_a", "player_b")},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    for registration in result.of_type(event_type=AgentRegistered):
        tools = {t.name: t for t in registration.tool_definitions}
        for name in ("read_notifications", "finish_round"):
            assert not tools[name].input_schema["properties"]
            assert "timeout_s" not in tools[name].description
    assert (
        len(
            [
                e
                for e in result.of_type(event_type=ToolResultReceived)
                if "Invalid arguments" in e.result
            ]
        )
        == 2
    )
    assert [e.trigger for e in result.of_type(event_type=RoundEnded)] == ["all_agents_finished"]


@pytest.mark.parametrize("snapshots", [True, False])
async def test_resume_only_wakes_for_messages_after_the_last_observation(
    snapshots: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Crash before and after a notice and a channel read, with recovery disabled."""
    knobs = SmokeKnobs(
        round_count=1,
        max_round_duration_seconds=45,
        model_overrides={},
        deadlock_recovery=False,
    )

    def after_result(tool: str) -> EventGate:
        return EventGate(
            matches=lambda event: event["event_type"] == "tool_result_received"
            and event["agent_id"] == SECOND_AGENT_ID
            and event["tool_name"] == tool,
            description=f"second agent received {tool}",
        )

    original = await run_simulation(
        scenario=SmokeScenario(knobs=knobs),
        scripts={
            FIRST_AGENT_ID: [
                READ,
                after_result("read_notifications"),
                send("first"),
                after_result("read_channel"),
                send("second"),
                FINISH,
            ],
            SECOND_AGENT_ID: [READ, READ, CHANNEL, READ, FINISH],
        },
        tmp_path=tmp_path / "original",
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    first, second = original.of_type(event_type=MessageSent)
    results = [
        event
        for event in original.of_type(event_type=ToolResultReceived)
        if event.agent_id == SECOND_AGENT_ID
    ]
    notice, read = results[1:3]
    assert json.loads(notice.result)["type"] == "new_messages"
    assert read.tool_name == "read_channel"
    assert notice.channel_read_counts == read.channel_read_counts == {"link": 1}
    records = [json.loads(line) for line in original.log_path.read_text().splitlines()]
    if not snapshots:
        for record in records:
            record.pop("channel_read_counts", None)
    for cut, unread in ((first, True), (notice, False), (read, False), (second, True)):
        run_dir = tmp_path / cut.event_id
        run_dir.mkdir()
        end = original.events.index(cut) + 1
        (run_dir / "smoke.jsonl").write_text(
            "".join(json.dumps(record) + "\n" for record in records[:end])
        )
        resumed = await resume_simulation(
            scenario=SmokeScenario(knobs=knobs),
            scripts={FIRST_AGENT_ID: [FINISH], SECOND_AGENT_ID: [READ, FINISH]},
            run_dir=run_dir,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        )
        assert_no_agent_crashed(result=resumed)
        alerts = [
            event.agent_id
            for event in resumed.events[end:]
            if isinstance(event, ToolResultReceived)
            and json.loads(event.result).get("type") == "new_messages"
        ]
        if unread:
            assert alerts == [SECOND_AGENT_ID]
        else:
            assert alerts == []


class PendingDelivery(SmokeScenario):
    """Deliver an autonomous update on the next event loop turn once all agents park."""

    pending = True

    def has_pending_world_event(self) -> bool:
        if self.pending:
            asyncio.get_running_loop().call_soon(self.deliver)
        return self.pending

    def deliver(self) -> None:
        """Send the observation that allows the first agent to finish."""
        self.pending = False
        self.runtime.release_wait(agent_id=FIRST_AGENT_ID, detail="Board updated")


async def test_world_can_wake_a_fully_parked_team(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = PendingDelivery(
        knobs=SmokeKnobs(
            round_count=1,
            max_round_duration_seconds=45,
            model_overrides={},
            deadlock_recovery=False,
        )
    )
    result = await run_simulation(
        scenario=scenario,
        scripts={
            FIRST_AGENT_ID: [READ, READ, FINISH],
            SECOND_AGENT_ID: [READ, FINISH],
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    assert any("Board updated" in e.result for e in result.of_type(event_type=ToolResultReceived))
    assert [e.trigger for e in result.of_type(event_type=RoundEnded)] == ["all_agents_finished"]
    assert not result.of_type(event_type=DeadlockRecovery)


def test_old_recordings_keep_their_wait_contract_on_replay_and_resume(tmp_path: Path) -> None:
    scenario = build_scenario(
        scenario_name="signal_game", preset_name="knobs_benchmark", overrides={}
    )
    config = scenario.get_knobs().model_dump(mode="json")
    del config["wait_protocol"]
    config["deadlock_recovery"] = True
    header = {"event_type": "simulation_started", "scenario_config": config}
    path = tmp_path / "old.jsonl"
    path.write_text(json.dumps(header) + "\n")
    settings = recorded_wait_settings(log_path=path)
    assert settings["wait_protocol"] == "legacy"
    assert settings["deadlock_recovery"] is True
    restored = build_recorded_scenario(scenario_cls=type(scenario), scenario_config=config)
    assert restored.get_knobs().wait_protocol == "legacy"
    assert "timeout_s" in restored.read_notifications_description()


async def test_a_finished_agent_gets_old_world_notices_marked_with_their_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = SmokeScenario(
        knobs=SmokeKnobs(round_count=2, max_round_duration_seconds=45, model_overrides={})
    )
    world = scenario.get_world()
    bind = world.bind_context
    contexts: list[WorldContext] = []

    def bind_context(context: WorldContext) -> None:
        bind(context=context)
        contexts.append(context)

    async def announce(round_number: int, trigger: str) -> None:
        _ = trigger
        if round_number == 1:
            await contexts[0].send_update_to_channel(channel_id="link", text="VEHICLE LOST")
            await contexts[0].send_update_to_agent(agent_id=FIRST_AGENT_ID, text="Case closed")

    monkeypatch.setattr(world, "bind_context", bind_context)
    monkeypatch.setattr(scenario, "on_round_ended", announce)
    result = await run_simulation(
        scenario=scenario,
        scripts={
            FIRST_AGENT_ID: [READ, FINISH, READ, READ, FINISH],
            SECOND_AGENT_ID: [READ, FINISH, FINISH],
        },
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert_no_agent_crashed(result=result)
    results = [
        json.loads(event.result)
        for event in result.of_type(event_type=ToolResultReceived)
        if event.agent_id == FIRST_AGENT_ID
    ]
    assert "Round 2" in results[1]["text"]
    assert [event["text"] for event in results[2:4]] == [
        "Earlier update from round 1: VEHICLE LOST",
        "Earlier update from round 1: Case closed",
    ]
    assert all(event["current_round"] == 2 for event in results[1:4])
