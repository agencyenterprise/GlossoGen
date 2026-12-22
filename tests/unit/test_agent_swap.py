"""What `execute_agent_swap` hands the agent it swaps in.

`tests/integration/test_scheduled_agent_swap.py` runs a swap end to end and checks
what the successor can read. These call the swap directly, with a runner that only
records what it was started with, to check the rest of what the successor inherits:
the config it runs under, the channels a world has closed, and the runner it gets.

The successor's `AgentConfig` is rebuilt field by field from the predecessor's. A
field the rebuild leaves out falls back to its default without an error, and the run
goes on under a setting the experiment did not ask for: `record_token_ids` off means
the swapped-in model's token ids are never logged, and nothing says so.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import pytest

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.channel_visibility import ChannelVisibilityNone
from glossogen.models.compaction_config import CompactionConfig
from glossogen.models.event import AgentRegistered, AgentSwappedMidRun, SimulationStarted
from glossogen.models.message import SimulationMessage
from glossogen.models.scheduled_events import SwapAgent
from glossogen.run_storage.event_log_reader import load_events
from glossogen.runtime.agent_run_result import AgentRunResult
from glossogen.runtime.agent_runner import AgentRunner
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.agent_swap import AgentSwapResources, execute_agent_swap
from glossogen.runtime.event_bus import EventBus
from glossogen.runtime.event_logger import EventLogger
from glossogen.runtime.simulation_state import SimulationRuntime
from glossogen.runtime.virtual_clock import VirtualClock, VirtualClockConfig
from glossogen.runtime.world_context import RuntimeWorldContext
from glossogen.scenario_contract.activity_notification import (
    DoneNotification,
    NewMessagesNotification,
)
from glossogen.scenario_contract.event_types import loggable_event_types
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    LINK_CHANNEL_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)

SWAP_ROUND = 2
SUCCESSOR_MODEL = "successor-model"

# The fields a swap exists to change. Every other field is the seat's, not the
# model's, and follows the seat into its successor.
FIELDS_THE_SWAP_SETS = frozenset({"model", "provider", "system_prompt", "initial_message_history"})

# A value unlike its default for every inherited field that has one, so a rebuild
# that drops the field shows up as a difference. `compaction` has no default, so
# dropping it fails validation; it is set off the scenario's value all the same.
PREDECESSOR_SETTINGS = AgentModelSettings(max_tokens=1234, temperature=0.3, seed=7)
PREDECESSOR_COMPACTION = CompactionConfig(enabled=True, token_threshold=60_000)


class RecordingRunner(AgentRunner):
    """A runner that records the config it was started with and returns at once."""

    def __init__(self, started_with: list[AgentConfig]) -> None:
        self._started_with = started_with

    async def start(
        self,
        agent_config: AgentConfig,
        runtime: SimulationRuntime,
        cost_tracker: dict[str, float],
    ) -> AgentRunResult:
        del runtime, cost_tracker
        self._started_with.append(agent_config)
        return AgentRunResult(agent_id=agent_config.agent_id, total_cost_usd=0.0, total_turns=0)


class SwapRig(NamedTuple):
    """A runtime mid-run with one live runner per agent, ready to swap `FIRST_AGENT_ID`.

    `started_with` collects the config of every runner the swap's factory builds.
    `predecessor_session` is the session the outgoing runner listens on.
    """

    runtime: SimulationRuntime
    resources: AgentSwapResources
    started_with: list[AgentConfig]
    predecessor: AgentConfig
    predecessor_session: AgentSession
    predecessor_task: asyncio.Task[None]
    log_path: Path


async def runs_until_told_to_stop(session: AgentSession, stopped: asyncio.Event) -> None:
    """Stand in for a runner parked in `read_notifications`: return on a done notification."""
    while not session.terminated:
        await stopped.wait()
        stopped.clear()


async def build_rig(tmp_path: Path) -> SwapRig:
    """Build the smoke scenario's runtime with the first agent's config set off its defaults."""
    scenario = SmokeScenario(
        knobs=SmokeKnobs(
            round_count=3,
            max_round_duration_seconds=45,
            model_overrides={},
            scheduled_events=[],
            agent_model_settings=AgentModelSettings(),
        )
    )
    agents = scenario.get_agents(default_model="predecessor-model", default_provider="anthropic")
    for config in agents:
        if config.agent_id == FIRST_AGENT_ID:
            config.model_settings = PREDECESSOR_SETTINGS
            config.compaction = PREDECESSOR_COMPACTION
            config.record_token_ids = True
            config.self_hosted_strict_tools = False
    predecessor = next(config for config in agents if config.agent_id == FIRST_AGENT_ID)

    log_path = tmp_path / "smoke.jsonl"
    event_logger = EventLogger(
        log_path=log_path,
        event_bus=EventBus(max_queue_size=64),
        allowed_event_types=loggable_event_types(scenario_cls=SmokeScenario),
    )
    await event_logger.open()
    await event_logger.log(
        event=SimulationStarted(
            round_number=0,
            run_id="smoke/1",
            scenario_name=SmokeScenario.name(),
            scenario_description="",
            channel_ids=[LINK_CHANNEL_ID],
            scenario_config={},
            provider="anthropic",
        )
    )
    for config in agents:
        await event_logger.log(
            event=AgentRegistered(
                round_number=1,
                agent_id=config.agent_id,
                role_name=config.role_name,
                system_prompt=config.system_prompt,
                channel_ids=config.channel_ids,
                tool_names=config.tool_names,
                model=config.model,
                provider=config.provider.value,
                model_settings=config.model_settings,
            )
        )

    sessions = {config.agent_id: AgentSession(agent_id=config.agent_id) for config in agents}
    runtime = SimulationRuntime(
        scenario=scenario,
        channels=scenario.get_channels(),
        event_logger=event_logger,
        agent_sessions=sessions,
        agent_tool_allowlists={config.agent_id: frozenset(config.tool_names) for config in agents},
        world_context=RuntimeWorldContext(agent_sessions=sessions, event_logger=event_logger),
        agent_configs=agents,
        simulation_start_time=datetime.now(tz=UTC),
    )
    scenario.bind_runtime(runtime=runtime)
    runtime.snapshot_round_start(round_number=1)
    runtime.set_current_round(round_number=SWAP_ROUND)
    runtime.snapshot_round_start(round_number=SWAP_ROUND)

    predecessor_session = sessions[FIRST_AGENT_ID]
    stopped = asyncio.Event()
    predecessor_session.set_notification_listener(listener=stopped.set)
    predecessor_task = asyncio.create_task(
        runs_until_told_to_stop(session=predecessor_session, stopped=stopped)
    )

    started_with: list[AgentConfig] = []
    resources = AgentSwapResources(
        runtime=runtime,
        runner_factory=lambda: RecordingRunner(started_with=started_with),
        runner_tasks={FIRST_AGENT_ID: predecessor_task},
        log_path=log_path,
        run_dir=tmp_path,
        cost_tracker={},
    )
    return SwapRig(
        runtime=runtime,
        resources=resources,
        started_with=started_with,
        predecessor=predecessor,
        predecessor_session=predecessor_session,
        predecessor_task=predecessor_task,
        log_path=log_path,
    )


def swap_spec(system_prompt: str | None) -> SwapAgent:
    """Swap the first agent at `SWAP_ROUND` to `SUCCESSOR_MODEL` on a self-hosted server.

    No channel is listed, so every channel stays at full history unless the world has
    closed it.
    """
    return SwapAgent(
        at_round=SWAP_ROUND,
        agent_id=FIRST_AGENT_ID,
        model=SUCCESSOR_MODEL,
        provider=Provider.SELF_HOSTED,
        system_prompt=system_prompt,
    )


async def finish(rig: SwapRig) -> list[AgentSwappedMidRun]:
    """Let the successor's runner return, close the log and read back the swap events."""
    await rig.resources.runner_tasks[FIRST_AGENT_ID]
    await rig.runtime.event_logger.close()
    events = await load_events(log_path=rig.log_path)
    return [event for event in events if isinstance(event, AgentSwappedMidRun)]


async def test_the_successor_keeps_every_setting_of_the_seat(tmp_path: Path) -> None:
    """Only the model, provider, prompt and history change; the rest is the predecessor's.

    Driven off `AgentConfig.model_fields`, so a field added later is checked without
    editing this test. The guard fails if such a field still holds its default here,
    since a dropped field and a kept one look the same at the default. A required field
    needs no guard: leaving it out of the rebuild fails validation.
    """
    rig = await build_rig(tmp_path=tmp_path)
    inherited = set(AgentConfig.model_fields) - FIELDS_THE_SWAP_SETS

    await execute_agent_swap(spec=swap_spec(system_prompt=None), resources=rig.resources)
    await finish(rig=rig)

    for name in inherited:
        field = AgentConfig.model_fields[name]
        if not field.is_required():
            assert getattr(rig.predecessor, name) != field.get_default(
                call_default_factory=True
            ), f"set {name} off its default in build_rig, or this test cannot see it dropped"
    successor = rig.runtime.get_agent_config(agent_id=FIRST_AGENT_ID)
    for name in sorted(inherited):
        assert getattr(successor, name) == getattr(rig.predecessor, name), name
    assert successor.model == SUCCESSOR_MODEL
    assert successor.provider == Provider.SELF_HOSTED
    assert successor.record_token_ids
    # The runner gets the same config the runtime holds.
    assert rig.started_with == [successor]


async def test_the_successor_runs_on_a_new_runner_and_the_old_one_is_drained(
    tmp_path: Path,
) -> None:
    """The outgoing runner is told to stop and has returned before its seat is replaced.

    The successor's runner is started anew. The runner creates its token-id log in each
    call to `start`, so the successor's `token_ids_index` begins at 0, which
    `recorded_token_ids` reads as a prompt with no shared prefix.
    """
    rig = await build_rig(tmp_path=tmp_path)

    await execute_agent_swap(spec=swap_spec(system_prompt=None), resources=rig.resources)

    assert rig.predecessor_task.done()
    assert rig.predecessor_session.done_reason == "agent_swap"
    assert rig.runtime.agent_sessions[FIRST_AGENT_ID] is not rig.predecessor_session
    assert rig.resources.runner_tasks[FIRST_AGENT_ID] is not rig.predecessor_task

    swapped = await finish(rig=rig)
    assert len(rig.started_with) == 1
    assert len(swapped) == 1
    assert swapped[0].new_model == SUCCESSOR_MODEL
    assert swapped[0].round_number == SWAP_ROUND


async def test_a_channel_the_world_closed_stays_closed_to_the_successor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A globally disabled channel is hidden even when the swap leaves it at full history.

    This is veyru's postmortem after a `set_postmortem` swap: the channel holds the
    predecessor's debrief, and the successor must neither read it nor be woken for it.
    """
    rig = await build_rig(tmp_path=tmp_path)
    rig.runtime.channel_router.append_message(
        message=SimulationMessage(
            message_id="m1",
            channel_id=LINK_CHANNEL_ID,
            sender_agent_id=FIRST_AGENT_ID,
            sender_display_name=FIRST_AGENT_ID,
            text="written before the channel closed",
            timestamp=datetime.now(tz=UTC),
            round_number=1,
        )
    )
    world = rig.runtime.scenario.get_world()
    monkeypatch.setattr(
        world, "get_globally_disabled_channels", lambda: frozenset({LINK_CHANNEL_ID})
    )

    await execute_agent_swap(spec=swap_spec(system_prompt=None), resources=rig.resources)

    successor_session = rig.runtime.agent_sessions[FIRST_AGENT_ID]
    wakes = [
        notification
        for notification in successor_session.pending_notifications()
        if isinstance(notification, NewMessagesNotification)
    ]
    assert [notification.channels for notification in wakes] == [[]]
    assert not any(
        isinstance(notification, DoneNotification)
        for notification in successor_session.pending_notifications()
    )
    assert (
        rig.runtime.channel_router.get_visible_history(
            channel_id=LINK_CHANNEL_ID, agent_id=FIRST_AGENT_ID
        )
        == []
    )

    swapped = await finish(rig=rig)
    assert swapped[0].channel_visibility == {LINK_CHANNEL_ID: ChannelVisibilityNone()}


async def test_a_swap_prompt_replaces_the_registered_one(tmp_path: Path) -> None:
    """`SwapAgent.system_prompt` is the successor's base prompt; the event logs it bare.

    The runner gets the base prompt with the platform's communication protocol
    appended, and the event records the base prompt alone, as `AgentRegistered` does.
    """
    rig = await build_rig(tmp_path=tmp_path)
    new_prompt = "You are the second generation. Coordinate on #link."

    await execute_agent_swap(spec=swap_spec(system_prompt=new_prompt), resources=rig.resources)
    swapped = await finish(rig=rig)

    successor = rig.runtime.get_agent_config(agent_id=FIRST_AGENT_ID)
    assert successor.system_prompt.startswith(new_prompt)
    assert rig.predecessor.system_prompt not in successor.system_prompt
    assert swapped[0].system_prompt == new_prompt


async def test_a_swap_drains_a_virtual_response_while_a_peer_is_held_at_the_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = await build_rig(tmp_path=tmp_path)
    clock = VirtualClock(
        config=VirtualClockConfig(base_latency_s=1, output_tokens_per_second=10),
        agent_ids=[FIRST_AGENT_ID, SECOND_AGENT_ID],
    )
    retired: list[str] = []

    def retire(agent_id: str) -> None:
        retired.append(agent_id)
        clock.retire(agent_id=agent_id)

    monkeypatch.setattr(rig.runtime.scenario, "on_agent_retired", retire)
    monkeypatch.setattr(rig.runtime.scenario, "on_agent_enlisted", clock.enlist)
    # The peer owns the execution slot and cannot start another request until
    # the boundary hook finishes. The outgoing response is already pending.
    await clock.complete_inference(agent_id=SECOND_AGENT_ID, output_tokens=0)
    rig.runtime.agent_sessions[SECOND_AGENT_ID].close_phase()
    pending = asyncio.Event()
    released = asyncio.Event()

    async def outgoing() -> None:
        pending.set()
        await clock.complete_inference(agent_id=FIRST_AGENT_ID, output_tokens=10)
        released.set()
        await rig.predecessor_task
        rig.runtime.retire_agent(agent_id=FIRST_AGENT_ID)

    task = asyncio.create_task(outgoing())
    rig.resources.runner_tasks[FIRST_AGENT_ID] = task
    await pending.wait()
    assert not released.is_set()
    await execute_agent_swap(spec=swap_spec(system_prompt=None), resources=rig.resources)
    await finish(rig=rig)
    assert released.is_set() and not task.cancelled()
    assert retired == [FIRST_AGENT_ID]
    rig.runtime.retire_agent(agent_id=FIRST_AGENT_ID)
    assert retired == [FIRST_AGENT_ID, FIRST_AGENT_ID]
