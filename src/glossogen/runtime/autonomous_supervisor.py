"""Supervisor that launches the game clock and the agent runners.

Wires everything together but does not control turn order. Agents act
autonomously through their tools.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from glossogen.db.run_registry import update_run_status_standalone
from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import (
    AgentConnected,
    AgentRegistered,
    CaseInjectedMidRun,
    PostmortemDisabledMidRun,
    RunStatus,
    SimulationEnded,
    SimulationStarted,
)
from glossogen.models.scheduled_events import SwapAgent
from glossogen.run_replay.message_rewind import RewindState
from glossogen.runtime.agent_runner import CLOSING_PROMPT_TIMEOUT_SECONDS, AgentRunner
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.agent_swap import AgentSwapResources, execute_agent_swap
from glossogen.runtime.agent_tool_specs import ToolDefinitionLister
from glossogen.runtime.channel_router import compute_per_channel_join_index
from glossogen.runtime.event_logger import EventLogger
from glossogen.runtime.game_clock import GameClock, IdleRoundEndCheck, PhaseTimeoutCheck
from glossogen.runtime.glossogen_build_reader import read_glossogen_build
from glossogen.runtime.scheduler import RoundBoundaryScheduler
from glossogen.runtime.simulation_state import SimulationRuntime
from glossogen.runtime.world_context import RuntimeWorldContext
from glossogen.scenario_contract.activity_notification import NewMessagesNotification
from glossogen.scenario_contract.platform_runner_prompts import live_runner_replacement
from glossogen.scenario_contract.protocol import SimulationScenario

logger = logging.getLogger(__name__)

RUNNER_DRAIN_SECONDS = 30.0
"""How long a runner gets to finish its last turn once the run has broadcast done."""


class _RunSpend(NamedTuple):
    """A run's spend so far in USD, and the part of it its round judge spent in this process."""

    total_usd: float
    judge_usd: float


class AutonomousSupervisor:
    """Launches the game clock and the agent runners for a simulation.

    The entry point passes two arguments from the agent framework.
    ``runner_factory`` builds one ``AgentRunner`` per agent.
    ``list_offered_tool_definitions`` lists the tool definitions that the
    framework sends each agent's model, in the order that it sends them. The
    supervisor records that list on ``AgentRegistered``. The runtime imports no
    runner implementation.
    """

    def __init__(
        self,
        scenario: SimulationScenario,
        agent_configs: list[AgentConfig],
        event_logger: EventLogger,
        idle_round_may_end: IdleRoundEndCheck,
        phase_timed_out: PhaseTimeoutCheck,
        runner_factory: Callable[[], AgentRunner],
        list_offered_tool_definitions: ToolDefinitionLister,
        resume_state: RewindState | None,
        run_id: str,
        provider: str,
        log_path: Path,
        recorded_spend_usd: float,
    ) -> None:
        self._scenario = scenario
        self._agent_configs = agent_configs
        self._event_logger = event_logger
        self._idle_round_may_end = idle_round_may_end
        self._phase_timed_out = phase_timed_out
        self._runner_factory = runner_factory
        self._list_offered_tool_definitions = list_offered_tool_definitions
        self._resume_state = resume_state
        self._run_id = run_id
        self._provider = provider
        self._log_path = log_path
        self._recorded_spend_usd = recorded_spend_usd
        self._runtime: SimulationRuntime | None = None
        # Every agent sends its own override's model settings, else the run's.
        # Scenarios build their agents without them, so the knobs reach every
        # scenario the same way.
        knobs = scenario.get_knobs()
        for config in agent_configs:
            config.model_settings = knobs.model_settings_for(agent_id=config.agent_id)
            config.record_token_ids = knobs.record_token_ids
            config.self_hosted_strict_tools = knobs.self_hosted_strict_tools
        scheduled = list(knobs.scheduled_events)
        completed_event_count_by_round: dict[int, int] = (
            resume_state.completed_scheduler_event_count_by_round
            if resume_state is not None
            else {}
        )
        self._scheduler = RoundBoundaryScheduler(
            events=scheduled,
            completed_event_count_by_round=completed_event_count_by_round,
        )
        self._runner_tasks: dict[str, asyncio.Task[Any]] = {}
        self._cost_tracker: dict[str, float] = {}

    def current_round(self) -> int:
        """The round the running simulation is in.

        Valid once :meth:`run` has built the runtime, which happens before any
        agent model is constructed. The scripted-agent harness reads this to
        pace round-gated scripts.
        """
        if self._runtime is None:
            raise RuntimeError("the simulation has not started, so no round is in progress")
        return self._runtime.current_round

    async def perform_agent_swap(self, spec: SwapAgent) -> None:
        """Scheduler-invoked hook: swap one agent for a fresh runner."""
        if self._runtime is None:
            raise RuntimeError("Runtime not initialised; cannot swap agents")
        resources = AgentSwapResources(
            runtime=self._runtime,
            runner_factory=self._runner_factory,
            runner_tasks=self._runner_tasks,
            log_path=self._log_path,
            run_dir=self._log_path.parent,
            cost_tracker=self._cost_tracker,
        )
        await execute_agent_swap(spec=spec, resources=resources)

    def _make_round_boundary_hook(
        self,
        runtime: SimulationRuntime,
    ) -> Callable[[int], Any] | None:
        """Build the round-boundary callback the game clock invokes per round.

        Returns ``None`` when no scheduled events are configured so the
        game clock skips the call. Otherwise the callback (1) snapshots
        per-channel message counts at round-start so subsequent
        ``ChannelVisibilityFromRound`` lookups resolve correctly and
        (2) dispatches any scheduled events for the round.
        """

        async def _hook(round_number: int) -> None:
            runtime.snapshot_round_start(round_number=round_number)
            await self._scheduler.dispatch(round_number=round_number, ops=self)

        if self._scheduler.empty:
            # Still snapshot per round even without scheduled events so
            # downstream tooling can rely on the field always being populated.
            async def _snapshot_only(round_number: int) -> None:
                runtime.snapshot_round_start(round_number=round_number)

            return _snapshot_only
        return _hook

    async def set_postmortem_enabled(self, round_number: int, enabled: bool) -> None:
        """Scheduler-invoked hook: toggle postmortem mid-run.

        Only ``enabled=False`` is supported (validated upstream by
        ``SetPostmortem``). Calls the world's ``disable_postmortem_globally``
        (declared on ``ScenarioWorld``) and emits ``PostmortemDisabledMidRun``.
        """
        if enabled:
            raise ValueError("Re-enabling postmortem mid-run is not supported")
        world = self._scenario.get_world()
        world.disable_postmortem_globally()
        await self._event_logger.log(event=PostmortemDisabledMidRun(round_number=round_number))
        logger.info("Postmortem disabled mid-run at round %d", round_number)

    async def inject_case_payload(self, round_number: int, payload: dict[str, Any]) -> None:
        """Scheduler-invoked hook: hand ``payload`` to the scenario to override the case.

        Delegates payload decoding + world-state mutation to the scenario's
        ``inject_case_payload`` (scenarios without an implementation raise
        ``NotImplementedError``). After the scenario succeeds, emits a core
        ``CaseInjectedMidRun`` event with the raw payload so resume-state
        reconstruction skips re-firing this boundary on subsequent resumes.
        """
        await self._scenario.inject_case_payload(round_number=round_number, payload=payload)
        await self._event_logger.log(
            event=CaseInjectedMidRun(round_number=round_number, scenario_payload=payload)
        )
        logger.info("Case injected mid-run at round %d", round_number)

    async def run(self) -> None:
        """Execute the full simulation lifecycle."""
        if self._resume_state is not None:
            await self._event_logger.open_for_append()
        else:
            await self._event_logger.open()

        try:
            await self._run_simulation()
        except Exception:
            logger.exception("Simulation failed")
            total = self._count_total_messages()
            current_round = self._runtime.current_round if self._runtime is not None else 1
            await self._event_logger.log(
                event=SimulationEnded(
                    reason=RunStatus.ERROR,
                    total_messages=total,
                    total_cost_usd=self._spend_so_far().total_usd,
                    round_number=current_round,
                )
            )
            raise
        finally:
            await self._event_logger.close()

    def _spend_so_far(self) -> _RunSpend:
        """What the run has spent: earlier processes', then this one's agents and judge.

        The scenario's own LLM calls (a round judge) are billed to the run as
        well; the agents' tracker never sees them.
        """
        judge_usd = sum(cost.estimated_cost_usd for cost in self._scenario.judge_costs())
        total_usd = self._recorded_spend_usd + sum(self._cost_tracker.values()) + judge_usd
        return _RunSpend(total_usd=total_usd, judge_usd=judge_usd)

    async def _drain_runners(self) -> None:
        """Wait for every runner to return, all under one deadline, and cancel the rest.

        The returned ``AgentRunResult`` is not read for cost: ``cost_tracker`` is
        the source of truth, so a cancelled runner still contributes its last
        recorded value. The task list is snapshotted because mid-run swaps may
        have replaced entries; the wait is on whichever runner holds each seat.
        """
        tasks = list(self._runner_tasks.values())
        if not tasks:
            return
        drain_seconds = self._runner_drain_seconds()
        done, pending = await asyncio.wait(tasks, timeout=drain_seconds)
        cancelled = list(pending)
        for task in cancelled:
            logger.warning(
                "Agent task %s did not finish in %.0fs, cancelling",
                task.get_name(),
                drain_seconds,
            )
            task.cancel()
        # Awaiting tasks just cancelled: a CancelledError is the expected
        # outcome and not an error. Anything else they raise on the way out is.
        outcomes = await asyncio.gather(*cancelled, return_exceptions=True)
        for task, outcome in zip(cancelled, outcomes, strict=True):
            if isinstance(outcome, Exception):
                logger.error(
                    "Agent task %s failed while cancelled", task.get_name(), exc_info=outcome
                )
        for task in done:
            if task.cancelled():
                continue
            try:
                task.result()
            except Exception:
                logger.exception("Agent task %s failed", task.get_name())

    def _runner_drain_seconds(self) -> float:
        """How long each runner gets to return once the run has broadcast done.

        A runner with a closing prompt to send needs that exchange's own
        allowance on top of the time to finish its last turn.
        """
        for config in self._agent_configs:
            prompts = self._scenario.runner_prompts(agent_id=config.agent_id)
            if prompts is not None and prompts.closing is not None:
                return RUNNER_DRAIN_SECONDS + CLOSING_PROMPT_TIMEOUT_SECONDS
        return RUNNER_DRAIN_SECONDS

    def _count_total_messages(self) -> int:
        """Count all messages across all channels, or 0 if runtime is not initialized."""
        if self._runtime is None:
            return 0
        all_messages = self._runtime.channel_router.get_all_messages()
        return sum(len(msgs) for msgs in all_messages.values())

    async def _run_simulation(self) -> None:
        """Core simulation logic."""
        channels = self._scenario.get_channels()

        # Build per-agent sessions with reaction delay config.
        agent_sessions: dict[str, AgentSession] = {}
        for config in self._agent_configs:
            agent_sessions[config.agent_id] = AgentSession(agent_id=config.agent_id)

        # Build per-agent tool allowlists from scenario-specific tool_names.
        agent_tool_allowlists: dict[str, frozenset[str]] = {
            config.agent_id: frozenset(config.tool_names) for config in self._agent_configs
        }

        # Build the world context (needs sessions and logger, not the runtime).
        world_context = RuntimeWorldContext(
            agent_sessions=agent_sessions,
            event_logger=self._event_logger,
        )
        # Bound here, not where the world's task is created: the agents are
        # launched before that, and a tool call reaching the world in between
        # needs the context already attached.
        self._scenario.get_world().bind_context(context=world_context)

        # Build the simulation runtime (shared state) and store for error-path access.
        # Anchor elapsed-time reporting: a fresh run starts now; a resumed run
        # reuses the original run's start so elapsed values stay continuous.
        if self._resume_state is not None:
            simulation_start_time = self._resume_state.simulation_start_time
        else:
            simulation_start_time = datetime.now(tz=UTC)

        runtime = SimulationRuntime(
            scenario=self._scenario,
            channels=channels,
            event_logger=self._event_logger,
            agent_sessions=agent_sessions,
            agent_tool_allowlists=agent_tool_allowlists,
            world_context=world_context,
            agent_configs=self._agent_configs,
            simulation_start_time=simulation_start_time,
        )
        self._runtime = runtime

        # Give the scenario a runtime handle so its tool executors can
        # emit custom events (e.g. judge verdicts) and read the active round.
        self._scenario.bind_runtime(runtime=runtime)

        # Restore channel messages and agent read positions when resuming.
        deadlock_attempts = 0
        resuming = self._resume_state is not None
        start_round = 1
        if self._resume_state is not None:
            for channel in self._resume_state.created_channels:
                runtime.restore_created_channel(channel=channel)
            runtime.channel_router.restore_messages(
                messages_by_channel=self._resume_state.messages_by_channel,
            )
            replaced_ids = self._resume_state.replaced_agent_ids
            visibility_map = self._resume_state.replaced_agent_channel_visibility
            round_snapshots = self._resume_state.channel_message_count_at_round_start
            runtime.seed_round_snapshots(snapshots=round_snapshots)
            # The source run may have channels the resumed world doesn't carry
            # (e.g. ``postmortem`` dropped via ``postmortem_disabled_at_start``).
            # Skip those — they have no message-count in the new router.
            current_counts: dict[str, int] = {
                channel_id: runtime.channel_router.get_message_count(channel_id=channel_id)
                for channel_id in self._resume_state.messages_by_channel
                if runtime.channel_router.channel_exists(channel_id=channel_id)
            }
            for agent_id in replaced_ids:
                # Translate per-channel visibility into concrete join indices and
                # apply them to the replaced agent. Channels not declared keep
                # whatever join_index they had on resume.
                per_channel = compute_per_channel_join_index(
                    channel_visibility=visibility_map.get(agent_id, {}),
                    current_channel_message_counts=current_counts,
                    channel_message_count_at_round_start=round_snapshots,
                )
                runtime.channel_router.apply_replacement_visibility(
                    agent_id=agent_id,
                    per_channel_join_index=per_channel,
                )
            for agent_id, session in agent_sessions.items():
                has_history = bool(self._resume_state.agent_message_histories.get(agent_id))
                was_replaced = agent_id in replaced_ids
                # Mark channels as seen for agents that either had prior
                # conversation history (plain --resume) or whose channel view
                # was just wiped (replace-agent). Agents in neither bucket —
                # e.g. all agents on a fork — should see restored messages as
                # new so they don't silently skip them on resume.
                if has_history or was_replaced:
                    for ch_id in runtime.channel_router.get_agent_channel_ids(
                        agent_id=agent_id,
                    ):
                        session.set_last_seen_count(
                            channel_id=ch_id,
                            count=runtime.channel_router.get_message_count(
                                channel_id=ch_id,
                            ),
                        )
            runtime.wait_registry.continue_ids(count=self._resume_state.wait_count)
            for timer in self._resume_state.pending_timers:
                if timer.agent_id not in replaced_ids and timer.agent_id in agent_sessions:
                    agent_sessions[timer.agent_id].restored_timer = timer
            start_round = self._resume_state.round_number
            if self._resume_state.enter_round_by_advancing:
                start_round += 1
            else:
                deadlock_attempts = self._resume_state.deadlock_attempts
            runtime.seed_last_injected_rounds(
                injected_rounds=self._resume_state.injected_rounds,
            )
            runtime.set_current_round(round_number=start_round)
            logger.info(
                "Resumed autonomous simulation at round %d",
                start_round,
            )

        # Build and wire the game clock. The boundary hook is None when no
        # scheduled events are configured, so the per-round overhead is a
        # single None check.
        round_boundary_hook = self._make_round_boundary_hook(runtime=runtime)
        game_clock = GameClock(
            scenario=self._scenario,
            agent_sessions=agent_sessions,
            runtime=runtime,
            world_context=world_context,
            max_rounds=self._scenario.get_round_count(),
            max_round_duration_seconds=self._scenario.get_max_round_duration_seconds(),
            start_round=start_round,
            deadlock_attempts=deadlock_attempts,
            resuming=resuming,
            advance_on_resume=(
                self._resume_state is not None and self._resume_state.enter_round_by_advancing
            ),
            on_round_boundary=round_boundary_hook,
            idle_round_may_end=self._idle_round_may_end,
            phase_timed_out=self._phase_timed_out,
        )
        runtime.add_on_message_callback(callback=game_clock.on_message_sent)

        # Log simulation start (skip on resume — the forked JSONL already
        # contains it).  Agent registration is always logged so that
        # resumed/forked runs record the current model even if it differs
        # from the source run.
        if self._resume_state is None:
            await self._event_logger.log(
                event=SimulationStarted(
                    run_id=self._run_id,
                    scenario_name=self._scenario.name(),
                    scenario_description=self._scenario.scenario_description(),
                    channel_ids=[ch.channel_id for ch in channels],
                    scenario_config=self._scenario.get_scenario_config(),
                    provider=self._provider,
                    glossogen_build=await read_glossogen_build(),
                    round_number=0,
                    timestamp=simulation_start_time,
                )
            )
        for config in self._agent_configs:
            tool_definitions = self._list_offered_tool_definitions(
                runtime=runtime, agent_id=config.agent_id
            )
            await self._event_logger.log(
                event=AgentRegistered(
                    agent_id=config.agent_id,
                    role_name=config.role_name,
                    system_prompt=config.system_prompt,
                    channel_ids=config.channel_ids,
                    tool_names=[definition.name for definition in tool_definitions],
                    model=config.model,
                    provider=config.provider,
                    model_settings=config.model_settings,
                    runner_prompts=live_runner_replacement(
                        scenario=self._scenario, agent_config=config
                    ),
                    tool_definitions=tool_definitions,
                    round_number=0,
                )
            )

        # For resumed runs, inject the reconstructed message history so each
        # agent starts with proper multi-turn context of what happened.
        if self._resume_state is not None:
            for config in self._agent_configs:
                history = self._resume_state.agent_message_histories.get(config.agent_id)
                if history:
                    config.initial_message_history = history

        # Log the initial round and deliver injections BEFORE launching agents
        # so no events are recorded with round_number=0.
        await game_clock.start_initial_round()

        # Launch one agent runner per agent as concurrent tasks. Each runner adds
        # every cycle's cost to its seat in ``cost_tracker``, so the supervisor
        # still has the seat's spend if a task is cancelled on shutdown before
        # it can return an AgentRunResult.
        for config in self._agent_configs:
            runner = self._runner_factory()
            task = asyncio.create_task(
                runner.start(
                    agent_config=config,
                    runtime=runtime,
                    cost_tracker=self._cost_tracker,
                ),
                name=f"agent-{config.agent_id}",
            )
            self._runner_tasks[config.agent_id] = task
            # The clock decides a phase is over when every agent is idle, and an
            # agent is idle only while parked in `read_notifications`. A runner
            # that returns without waiting again (its `max_turns` cap is the
            # ordinary way) would otherwise leave its session looking busy for good.
            task.add_done_callback(agent_sessions[config.agent_id].mark_runner_finished)
            await self._event_logger.log(
                event=AgentConnected(
                    agent_id=config.agent_id,
                    role_name=config.role_name,
                    model=config.model,
                    round_number=runtime.current_round,
                )
            )
            logger.info("Launched agent %s (%s)", config.agent_id, config.role_name)

        # On resume, fire any scheduled events bucketed at the entry round
        # that did not yet execute in the source, then deliver that round's
        # injections so they land in the post-swap sessions (matching the
        # boundary-hook → deliver_injections order in _advance_round).
        # Pre-seeded completion counts skip interventions that already ran
        # without dropping later interventions in the same round.
        await game_clock.dispatch_resume_boundary_events()
        await game_clock.deliver_initial_round_injections()

        # Start the world simulation task.
        world = self._scenario.get_world()
        world_task = asyncio.create_task(
            world.run(context=world_context),
            name="world",
        )

        # Push wake-up notifications for resumed runs so agents respond immediately
        # instead of blocking on read_notifications() until the next round advances.
        if self._resume_state is not None:
            for agent_id, session in agent_sessions.items():
                agent_channel_ids = runtime.channel_router.get_agent_channel_ids(
                    agent_id=agent_id,
                )
                session.push_notification(
                    notification=NewMessagesNotification(channels=agent_channel_ids),
                )
            logger.info("Pushed wake-up notifications to %d agents", len(agent_sessions))

        # Run the game clock polling loop until termination.
        game_clock_task = asyncio.create_task(
            game_clock.run(),
            name="game-clock",
        )

        termination_status = await game_clock_task
        logger.info("Game clock finished: %s", termination_status.value)

        # Broadcast done to all agents.
        runtime.broadcast_done(reason=termination_status.value)

        await self._drain_runners()

        spend = self._spend_so_far()

        # Stop the world simulation.
        logger.info("Stopping world simulation")
        world_task.cancel()
        try:
            await world_task
        except asyncio.CancelledError:
            # Awaiting a task we just cancelled: the cancellation is the
            # expected outcome, not an error, so there is nothing to log.
            pass

        total_messages = self._count_total_messages()
        await self._event_logger.log(
            event=SimulationEnded(
                reason=termination_status,
                total_messages=total_messages,
                total_cost_usd=spend.total_usd,
                round_number=runtime.current_round,
            )
        )
        logger.info(
            "Simulation complete. Total messages: %d, total cost: $%.4f (judges $%.4f)",
            total_messages,
            spend.total_usd,
            spend.judge_usd,
        )

        run_dir_name = self._log_path.parent.name
        try:
            await update_run_status_standalone(
                scenario=self._scenario.name(),
                run_dir_name=run_dir_name,
                status=termination_status.value,
            )
        except Exception:
            logger.exception(
                "Failed to update runs.status to %s for %s/%s",
                termination_status.value,
                self._scenario.name(),
                run_dir_name,
            )
