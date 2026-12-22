"""Forking a finished run at a round boundary, end to end.

A fork after round N keeps rounds 1..N complete and plays N+1 onward in a new
run directory. Two shapes exist. When the source itself advanced past the
boundary, the clone ends at the source's ``RoundAdvanced(N+1)`` and the resume
re-opens that round. When round N was the source's final round, no such event
exists: the clone ends just before ``SimulationEnded`` and the resumed clock
must advance into a round the source never played.

The failure modes are silent. A fork that re-runs the boundary round doubles its
verdict; one that skips injection delivery plays a round no agent was briefed
for; a duplicated ``RoundAdvanced`` shifts every per-round metric. So the
assertions are about the merged event log's structure, not about whether the
resume ran.
"""

import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any

import orjson
import pytest

from glossogen.models.event import (
    AgentRegistered,
    InjectionDelivered,
    LLMResponseReceived,
    RoundAdvanced,
    RoundEnded,
    RunStatus,
    SimulationEnded,
)
from glossogen.run_derivation.replace_agent import ReplaceAgentRequest, prepare_replace_agent_run
from glossogen.run_derivation.run_launching import PreparedForkRun
from glossogen.run_replay.resume_state_loader import load_resume_state
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.recorded_token_ids import recorded_token_ids
from glossogen.testing.scripted_agent import SayTurn, ScriptedTurn, ToolTurn
from glossogen.testing.simulation_harness import (
    SimulationResult,
    never_times_out,
    resume_simulation,
    run_simulation,
)
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    LINK_CHANNEL_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)

SOURCE_ROUND_COUNT = 2


def speak_then_idle(*, text: str) -> list[ScriptedTurn]:
    """One send, then park. The suffix identifies the message, nothing more."""
    return [
        ToolTurn(
            tool_name="send_message",
            args={"channel_id": LINK_CHANNEL_ID, "text": text, "force": True},
        ),
        ToolTurn(tool_name="read_notifications", args={}),
        SayTurn(text="idle"),
    ]


def build_scenario(*, round_count: int) -> SmokeScenario:
    """Build the smoke scenario for ``round_count`` rounds."""
    return SmokeScenario(
        knobs=SmokeKnobs(
            round_count=round_count,
            max_round_duration_seconds=45,
            model_overrides={},
        )
    )


async def make_source_run(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Run a two-round source to completion and return its run directory."""
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    result = await run_simulation(
        scenario=build_scenario(round_count=SOURCE_ROUND_COUNT),
        scripts={
            FIRST_AGENT_ID: speak_then_idle(text="src-first") * SOURCE_ROUND_COUNT,
            SECOND_AGENT_ID: speak_then_idle(text="src-second") * SOURCE_ROUND_COUNT,
        },
        tmp_path=source_dir,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    assert result.of_type(event_type=SimulationEnded), "source run did not finish"
    return source_dir


async def prepare_fork(
    *,
    source_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    after_round: int,
    rounds_after: int | None,
    knobs: dict[str, Any] | None,
) -> PreparedForkRun:
    """Prepare a fork of the smoke source on disk, without launching anything.

    The smoke scenario is registered nowhere, so the scenario lookup inside
    the prepare flow is pointed at it directly. The credential preflight
    reads the environment, so the anthropic key the source agents were
    registered under is stubbed.
    """

    def smoke_class(name: str) -> type[SmokeScenario]:
        assert name == "smoke"
        return SmokeScenario

    monkeypatch.setattr("glossogen.run_derivation.replace_agent.get_scenario_class", smoke_class)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    return await prepare_replace_agent_run(
        request=ReplaceAgentRequest(
            source_run_dir=source_dir,
            scenario_name="smoke",
            after_round=after_round,
            rounds_after=rounds_after,
            replaced_agent_id=None,
            model=None,
            provider=None,
            knobs=knobs,
            channels_with_visible_history=None,
            channel_history_floors={},
            history_floor_round=None,
            runs_dir=tmp_path / "runs",
        )
    )


async def resume_fork(
    *,
    prepared: PreparedForkRun,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    """Resume the prepared fork in-process, building the scenario from its config.

    ``replace_config.json`` is what the launched subprocess would pass as
    ``--config``, so building the knobs from it keeps the test on the same
    path a real fork takes.
    """
    config: dict[str, Any] = orjson.loads(
        (prepared.new_run_dir / "replace_config.json").read_bytes()
    )
    scenario = SmokeScenario(knobs=SmokeKnobs.model_validate(config))
    return await resume_simulation(
        scenario=scenario,
        scripts={
            FIRST_AGENT_ID: speak_then_idle(text="fork-first"),
            SECOND_AGENT_ID: speak_then_idle(text="fork-second"),
        },
        run_dir=prepared.new_run_dir,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )


def rounds_advanced(result: SimulationResult) -> list[tuple[int, str]]:
    """Every RoundAdvanced as (round_number, trigger), in log order."""
    return [
        (int(event.round_number), str(event.trigger))
        for event in result.of_type(event_type=RoundAdvanced)
    ]


async def test_a_fork_before_the_source_end_re_opens_the_entry_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After round 1 of a two-round source, the fork replays round 2 and only round 2.

    The clone keeps the source's ``RoundAdvanced(2)``, so no fresh advance is
    logged, and the round-2 injections the truncation dropped are delivered
    again into the resumed sessions.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    prepared = await prepare_fork(
        source_dir=source_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=1,
        rounds_after=None,
        knobs=None,
    )

    manifest = orjson.loads((prepared.new_run_dir / "replace_manifest.json").read_bytes())
    assert manifest["round_start"] == 2
    assert manifest["rounds_after_swap"] == 0
    assert manifest["replaced_agent_id"] is None

    config = orjson.loads((prepared.new_run_dir / "replace_config.json").read_bytes())
    assert config["round_count"] == 2

    result = await resume_fork(prepared=prepared, monkeypatch=monkeypatch)

    # One advance per round, and none of them fresh: the clone's own
    # RoundAdvanced(2) is the one the resumed clock re-opened.
    assert rounds_advanced(result=result) == [(1, "simulation_start"), (2, "all_agents_waiting")]

    # The truncation dropped round 2's injections, so the resume delivered them
    # again, after the boundary, to both agents.
    round_two_injections = [
        event for event in result.of_type(event_type=InjectionDelivered) if event.round_number == 2
    ]
    assert {event.agent_id for event in round_two_injections} == {
        FIRST_AGENT_ID,
        SECOND_AGENT_ID,
    }
    boundary_index = result.first_index(event_type=RoundAdvanced, round_number=2)
    injection_index = result.first_index(event_type=InjectionDelivered, round_number=2)
    assert boundary_index < injection_index

    # Round 1 stays exactly as the source played it, and the run ends once.
    assert len([r for r, _ in rounds_advanced(result=result) if r == 1]) == 1
    ended = result.of_type(event_type=SimulationEnded)
    assert len(ended) == 1
    assert ended[0] is result.events[-1] or ended[0].round_number == 2

    # The fork's own messages reached the channel next to the source's.
    texts = {str(m.text) for m in result.messages_on(channel_id=LINK_CHANNEL_ID)}
    assert "fork-first" in texts
    assert "src-first" in texts

    # A later --resume of this fork is crash recovery, not a second replay:
    # the log grew past the manifest's anchor, so the state comes from the
    # last message and no fresh advance is queued.
    recovered = await load_resume_state(
        run_dir=prepared.new_run_dir,
        events=await load_events(log_path=prepared.new_run_dir / "smoke.jsonl"),
    )
    assert recovered.enter_round_by_advancing is False
    assert recovered.round_number == 2


async def test_a_fork_after_the_final_round_advances_into_a_new_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After round 2 of a two-round source, the fork plays round 3, which the source never did.

    The clone holds no ``RoundAdvanced(3)`` and no ``SimulationEnded``, so the
    resumed clock records the advance fresh, briefs the agents for round 3, and
    ends the run there. Round 2 is not re-run: its verdict count stays one.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    prepared = await prepare_fork(
        source_dir=source_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=2,
        rounds_after=1,
        knobs=None,
    )

    manifest = orjson.loads((prepared.new_run_dir / "replace_manifest.json").read_bytes())
    assert manifest["round_start"] == 3
    assert manifest["rounds_after_swap"] == 0

    config = orjson.loads((prepared.new_run_dir / "replace_config.json").read_bytes())
    assert config["round_count"] == 3

    # The truncation cut the source's end marker, so the clone reads as a run
    # standing at the close of round 2.
    clone_lines = (prepared.new_run_dir / "smoke.jsonl").read_bytes().splitlines()
    clone_events = [orjson.loads(line) for line in clone_lines if line.strip()]
    assert all(event["event_type"] != "simulation_ended" for event in clone_events)
    assert (
        max(
            int(event["round_number"])
            for event in clone_events
            if event["event_type"] == "round_advanced"
        )
        == 2
    )

    result = await resume_fork(prepared=prepared, monkeypatch=monkeypatch)

    # The advance into round 3 was recorded fresh, exactly once, and marked as
    # the fork's own doing rather than an ordinary idle transition.
    assert rounds_advanced(result=result) == [
        (1, "simulation_start"),
        (2, "all_agents_waiting"),
        (3, "fork_after_round"),
    ]

    # Round 3 was briefed after the fresh advance, to both agents.
    round_three_injections = [
        event for event in result.of_type(event_type=InjectionDelivered) if event.round_number == 3
    ]
    assert {event.agent_id for event in round_three_injections} == {
        FIRST_AGENT_ID,
        SECOND_AGENT_ID,
    }
    assert result.first_index(event_type=RoundAdvanced, round_number=3) < result.first_index(
        event_type=InjectionDelivered, round_number=3
    )

    # Round 2 closed once, in the source; the fork did not re-judge it.
    round_two_endings = [
        event for event in result.of_type(event_type=RoundEnded) if event.round_number == 2
    ]
    assert len(round_two_endings) == 1

    # The run ends once, at the fork's own round.
    ended = result.of_type(event_type=SimulationEnded)
    assert len(ended) == 1
    assert ended[0].round_number == 3

    # The fork's messages landed in the new round.
    fork_messages = [
        m for m in result.messages_on(channel_id=LINK_CHANNEL_ID) if str(m.text).startswith("fork-")
    ]
    assert fork_messages
    assert all(int(m.round_number) == 3 for m in fork_messages)

    # A later --resume of this fork must not re-log the fork_after_round
    # advance: the log grew past the anchor, so recovery resumes from the
    # last message instead of re-deciding the advance from the manifest.
    recovered = await load_resume_state(
        run_dir=prepared.new_run_dir,
        events=await load_events(log_path=prepared.new_run_dir / "smoke.jsonl"),
    )
    assert recovered.enter_round_by_advancing is False
    assert recovered.round_number == 3


async def test_a_fork_clone_carries_no_stale_end_markers_or_inherited_manifests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crashed-then-recovered source's clone must read as a running run.

    A mid-log ``simulation_ended`` from a kill the source recovered from would
    trip every orchestration that gates evaluation on that event while the
    fork still runs. An inherited ``cross_run_replace_manifest.json`` is worse:
    the resume dispatch checks it first, so the fork would silently resume at
    the source's old boundary instead of the requested one.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    doctored_dir = tmp_path / "doctored"
    shutil.copytree(src=source_dir, dst=doctored_dir)

    log_path = doctored_dir / "smoke.jsonl"
    lines = log_path.read_bytes().splitlines()
    events = await load_events(log_path=log_path)
    first_advance = next(
        index for index, event in enumerate(events) if isinstance(event, RoundAdvanced)
    )
    stale_marker = SimulationEnded(
        round_number=1,
        reason=RunStatus.KILLED,
        total_messages=0,
        total_cost_usd=0.0,
    ).model_copy(update={"timestamp": events[first_advance].timestamp + timedelta(milliseconds=1)})
    lines.insert(first_advance + 1, stale_marker.model_dump_json().encode())
    log_path.write_bytes(b"\n".join(lines) + b"\n")

    (doctored_dir / "fork_manifest.json").write_bytes(b"{}")
    (doctored_dir / "imported_history_source.jsonl").write_bytes(b"{}")

    prepared = await prepare_fork(
        source_dir=doctored_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=1,
        rounds_after=None,
        knobs=None,
    )

    clone_log = (prepared.new_run_dir / "smoke.jsonl").read_bytes()
    assert b'"simulation_ended"' not in clone_log
    assert not (prepared.new_run_dir / "fork_manifest.json").exists()
    assert not (prepared.new_run_dir / "imported_history_source.jsonl").exists()
    assert (prepared.new_run_dir / "replace_manifest.json").exists()


async def test_a_cross_run_source_cannot_be_forked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The imported agent's history cannot be rebuilt from the fork's own lineage.

    A cross-run run's log holds the original agent's turns before the import
    boundary and the imported agent's after it, under one agent_id. A fork
    rebuilding from that log would seed the seat with the agent that was
    explicitly replaced away, so the fork is refused.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    (source_dir / "cross_run_replace_manifest.json").write_bytes(b"{}")

    with pytest.raises(ValueError, match=r"is a cross-run replace-agent run"):
        await prepare_fork(
            source_dir=source_dir,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            after_round=1,
            rounds_after=None,
            knobs=None,
        )


async def test_a_fork_that_crashed_at_startup_anchors_at_the_boundary_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bookkeeping events past the anchor are a launch, not play.

    A launch appends re-registrations before any agent acts, so a fork that
    crashed there must not be treated as having played: recovering it from
    the last message would re-open the completed boundary round and replay
    its verdict.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    prepared = await prepare_fork(
        source_dir=source_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=2,
        rounds_after=1,
        knobs=None,
    )

    log_path = prepared.new_run_dir / "smoke.jsonl"
    events = await load_events(log_path=log_path)
    registrations = [e for e in events if isinstance(e, AgentRegistered)]
    with log_path.open("a", encoding="utf-8") as handle:
        for registration in registrations:
            handle.write(registration.model_dump_json() + "\n")

    state = await load_resume_state(
        run_dir=prepared.new_run_dir,
        events=await load_events(log_path=log_path),
    )

    assert state.enter_round_by_advancing is True
    assert state.round_number == 2


async def test_a_fork_that_crashed_after_its_fresh_advance_re_opens_that_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clock logs the fork's advance before any agent acts.

    A crash in that window leaves ``RoundAdvanced(entry, "fork_after_round")``
    in the log. Recovery must carry it instead of re-anchoring at the boundary,
    or the resumed clock would append a second advance for the same round.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    prepared = await prepare_fork(
        source_dir=source_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=2,
        rounds_after=1,
        knobs=None,
    )

    log_path = prepared.new_run_dir / "smoke.jsonl"
    events = await load_events(log_path=log_path)
    registrations = [e for e in events if isinstance(e, AgentRegistered)]
    with log_path.open("a", encoding="utf-8") as handle:
        for registration in registrations:
            handle.write(registration.model_dump_json() + "\n")
        handle.write(
            RoundAdvanced(round_number=3, trigger="fork_after_round").model_dump_json() + "\n"
        )

    state = await load_resume_state(
        run_dir=prepared.new_run_dir,
        events=await load_events(log_path=log_path),
    )

    assert state.enter_round_by_advancing is False
    assert state.round_number == 3


async def test_a_knobs_model_override_is_recorded_beside_the_source_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``--knobs`` model_overrides entry wins for its agent; the other keeps its source model."""
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    source_events = await load_events(log_path=source_dir / "smoke.jsonl")
    first_registration = next(
        event
        for event in source_events
        if isinstance(event, AgentRegistered) and event.agent_id == FIRST_AGENT_ID
    )
    prepared = await prepare_fork(
        source_dir=source_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=1,
        rounds_after=None,
        knobs={
            "model_overrides": {
                SECOND_AGENT_ID: {"model": "claude-haiku-4-5", "provider": "anthropic"}
            }
        },
    )

    config = orjson.loads((prepared.new_run_dir / "replace_config.json").read_bytes())
    assert config["model_overrides"] == {
        FIRST_AGENT_ID: {
            "model": first_registration.model,
            "provider": first_registration.provider,
        },
        SECOND_AGENT_ID: {"model": "claude-haiku-4-5", "provider": "anthropic"},
    }


async def test_a_knobs_model_override_with_a_null_provider_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fork pins each agent to its own source provider, so a null one has no default to take.

    The entry is refused before a run directory is claimed, rather than read
    as the provider named "None".
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    with pytest.raises(ValueError, match="must name a provider"):
        await prepare_fork(
            source_dir=source_dir,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            after_round=1,
            rounds_after=None,
            knobs={"model_overrides": {SECOND_AGENT_ID: {"model": "gpt-5.4", "provider": None}}},
        )
    assert not (tmp_path / "runs" / "smoke").exists()


def record_token_ids_in_log(log_path: Path) -> None:
    """Give every response in a finished source log the fields ``record_token_ids`` logs.

    Scripted agents log no token ids, so the fields a self-hosted run would carry
    are written in: each agent's responses numbered from 0, each prompt the whole
    previous prompt and answer plus one new id, and one logprob per answer id.
    """
    index_by_agent: dict[str, int] = {}
    lines: list[bytes] = []
    for line in log_path.read_bytes().splitlines():
        record = orjson.loads(line)
        if record["event_type"] == "llm_response_received":
            agent_id = record["agent_id"]
            index = index_by_agent.get(agent_id, 0)
            index_by_agent[agent_id] = index + 1
            record["token_ids_index"] = index
            record["prompt_prefix_tokens"] = 3 * index
            record["prompt_tail_ids"] = [100 + index]
            record["token_ids"] = [200 + index, 300 + index]
            record["token_logprobs"] = [-0.5, -0.25]
        lines.append(orjson.dumps(record))
    log_path.write_bytes(b"\n".join(lines) + b"\n")


async def test_a_fork_keeps_the_token_ids_its_source_recorded_before_the_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clone is cut, rewritten and patched line by line, and every pass keeps the fields.

    Replace-agent, cross-run replace-agent and fork-at-round all clone through
    the same steps, so a fork-at-round stands for the three. This source has no
    response cut at the boundary to re-insert. Losing one of the id fields makes
    ``recorded_token_ids`` skip the response silently, losing the logprobs reads
    them back as None, and losing one response in the middle raises
    ``TokenIdLogGap``. Resuming leaves the clone's recorded responses readable as
    they were; the fork's scripted runners record none of their own.
    """
    source_dir = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    record_token_ids_in_log(log_path=source_dir / "smoke.jsonl")
    source_events = await load_events(log_path=source_dir / "smoke.jsonl")
    prepared = await prepare_fork(
        source_dir=source_dir,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        after_round=1,
        rounds_after=None,
        knobs=None,
    )
    clone_events = await load_events(log_path=prepared.new_run_dir / "smoke.jsonl")

    for agent_id in (FIRST_AGENT_ID, SECOND_AGENT_ID):
        source_records = recorded_token_ids(events=source_events, agent_id=agent_id)
        clone_responses = [
            event
            for event in clone_events
            if isinstance(event, LLMResponseReceived) and event.agent_id == agent_id
        ]
        clone_records = recorded_token_ids(events=clone_events, agent_id=agent_id)
        assert clone_responses
        assert len(clone_records) == len(clone_responses)
        assert clone_records == source_records[: len(clone_records)]
        assert len(clone_records) < len(source_records)

    await resume_fork(prepared=prepared, monkeypatch=monkeypatch)
    merged_events = await load_events(log_path=prepared.new_run_dir / "smoke.jsonl")

    for agent_id in (FIRST_AGENT_ID, SECOND_AGENT_ID):
        assert recorded_token_ids(events=merged_events, agent_id=agent_id) == recorded_token_ids(
            events=clone_events, agent_id=agent_id
        )


@pytest.mark.parametrize("legacy", [False, True])
async def test_fork_cannot_change_the_recorded_wait_protocol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, legacy: bool
) -> None:
    source = await make_source_run(tmp_path=tmp_path, monkeypatch=monkeypatch)
    requested = "legacy"
    if legacy:
        log = source / "smoke.jsonl"
        header, rest = log.read_bytes().split(b"\n", 1)
        started = orjson.loads(header)
        del started["scenario_config"]["wait_protocol"]
        log.write_bytes(orjson.dumps(started) + b"\n" + rest)
        requested = "event"
    with pytest.raises(ValueError, match="must retain the source wait_protocol"):
        await prepare_fork(
            source_dir=source,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            after_round=1,
            rounds_after=None,
            knobs={"wait_protocol": requested},
        )
    assert not (tmp_path / "runs").exists()
