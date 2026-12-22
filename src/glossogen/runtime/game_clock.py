"""Game clock that manages round progression, injection delivery, and termination.

Runs as an asyncio task inside the simulation runtime process. Rounds are an
internal concept. Agents never see "round N started." Instead they receive
new information (injections) as if the world is evolving around them.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from glossogen.models.event import (
    DeadlockRecovery,
    PostmortemEnded,
    RoundAdvanced,
    RoundEnded,
    RoundResultRecorded,
    RunStatus,
)
from glossogen.models.round_end_trigger import PLATFORM_TRIGGER_VALUES, RoundEndTrigger
from glossogen.models.wait_for import WaitFor
from glossogen.runtime.agent_session import AgentSession
from glossogen.runtime.simulation_state import SimulationRuntime
from glossogen.runtime.wait_registry import RegisteredWait
from glossogen.runtime.world_context import RuntimeWorldContext
from glossogen.scenario_contract.platform_runner_prompts import DEADLOCK_NOTICE
from glossogen.scenario_contract.protocol import SimulationScenario

RoundBoundaryHook = Callable[[int], Awaitable[None]]
"""Callback invoked after a ``RoundAdvanced`` is logged and before injections fire.

Receives the new round number. Used to dispatch scheduled in-run
interventions (agent swaps, postmortem toggles) at the start of a
round so the new state is in place before the round's injections
reach any agent.
"""

logger = logging.getLogger(__name__)

IDLE_CHECK_INTERVAL_SECONDS = 0.5
MIN_ROUND_DURATION_SECONDS = 5.0
MAX_DEADLOCK_ATTEMPTS_PER_ROUND = 2

IdleRoundEndCheck = Callable[[float], bool]
"""Given how long since the last message, may a round of idle agents end?

Legacy runs apply a quiet period before deciding whether to end
a phase. Event-driven runs inspect parked agents and pending work directly.
"""

PhaseTimeoutCheck = Callable[[float, float], bool]
"""Given a phase's age and its configured limit, is the phase over on time alone?

A run compares the two. A test answers outright, because waiting for a limit to
fire races the machine the test runs on: a phase that ends early truncates what
the agents said, and what they said is what the run is judged on. See "Tests and
time" in CLAUDE.md.
"""


def minimum_duration_elapsed(round_age: float) -> bool:
    """The run's answer: wait out the floor, then treat idle as finished."""
    return round_age >= MIN_ROUND_DURATION_SECONDS


def wall_clock_phase_timeout(phase_age: float, limit: float) -> bool:
    """The run's answer: the phase is over once it has outrun its limit."""
    return phase_age >= limit


class GameClock:
    """Advances rounds based on agent idle state or timeout, and delivers injections."""

    def __init__(
        self,
        scenario: SimulationScenario,
        agent_sessions: dict[str, AgentSession],
        runtime: SimulationRuntime,
        world_context: RuntimeWorldContext,
        max_rounds: int,
        max_round_duration_seconds: float,
        start_round: int,
        deadlock_attempts: int,
        resuming: bool,
        advance_on_resume: bool,
        on_round_boundary: RoundBoundaryHook | None,
        idle_round_may_end: IdleRoundEndCheck,
        phase_timed_out: PhaseTimeoutCheck,
    ) -> None:
        self._scenario = scenario
        self._agent_sessions = agent_sessions
        self._runtime = runtime
        self._event_logger = runtime.event_logger
        self._world_context = world_context
        self._max_rounds = max_rounds
        self._max_round_duration_seconds = max_round_duration_seconds
        self._start_round = start_round
        self._deadlock_attempts = deadlock_attempts
        self._resuming = resuming
        self._advance_on_resume = advance_on_resume
        self._on_round_boundary = on_round_boundary
        self._idle_round_may_end = idle_round_may_end
        self._phase_timed_out_check = phase_timed_out
        runtime.set_current_round(round_number=start_round)
        self._round_start_time = time.monotonic()
        self._last_message_time = time.monotonic()
        self._in_postmortem = False
        self._postmortem_duration_seconds = scenario.get_max_postmortem_duration_seconds()

    def on_message_sent(self) -> None:
        """Called by the simulation runtime whenever a message is sent."""
        self._last_message_time = time.monotonic()

    async def _handle_idle(self, round_age: float) -> RoundEndTrigger | None:
        """Check every live runner before treating silence as a round boundary.

        An explicit timer protects an active wait. A next-round wait
        declares the agent finished, even if it supplied a timer. Default
        polling timeouts allow the normal quiet-period check.
        """
        waits: list[RegisteredWait] = []
        for session in self._agent_sessions.values():
            if session.runner_finished:
                continue
            wait = self._runtime.wait_registry.pending_wait(agent_id=session.agent_id)
            if wait is None or (wait.explicit_timeout and wait.wait_for is not WaitFor.NEXT_ROUND):
                return None
            waits.append(wait)

        knobs = self._scenario.get_knobs()
        event_driven = knobs.wait_protocol == "event"
        if event_driven and self._scenario.has_pending_world_event():
            return None
        exact = event_driven or (
            not self._in_postmortem
            and self._scenario.ends_round_when_all_agents_waiting()
            and all(
                wait.wait_for is WaitFor.NEXT_ROUND or wait.deadline_s is None for wait in waits
            )
        )
        if not exact and not self._idle_round_may_end(round_age):
            return None
        recover = knobs.deadlock_recovery
        if self._in_postmortem or not (exact or recover):
            return RoundEndTrigger.ALL_AGENTS_IDLE
        agents = [
            wait.agent_id
            for wait in waits
            if wait.wait_for is not WaitFor.NEXT_ROUND
            and (
                (not event_driven and not recover)
                or self._scenario.can_resume_after_deadlock(agent_id=wait.agent_id)
            )
        ]
        if not agents:
            return RoundEndTrigger.ALL_AGENTS_FINISHED
        if not recover or self._deadlock_attempts >= MAX_DEADLOCK_ATTEMPTS_PER_ROUND:
            return RoundEndTrigger.ALL_AGENTS_WAITING

        # Release the whole group before yielding to any one of its runners.
        for agent_id in agents:
            self._runtime.release_wait(agent_id=agent_id, detail=DEADLOCK_NOTICE)
        self._deadlock_attempts += 1
        await self._event_logger.log(
            event=DeadlockRecovery(
                round_number=self._runtime.current_round,
                attempt=self._deadlock_attempts,
                agent_ids=sorted(agents),
            )
        )
        return None

    def _phase_timed_out(self) -> bool:
        """Return True if the current phase has exceeded its wall-clock time limit.

        Uses the postmortem duration when in a postmortem phase, otherwise
        the regular round duration. Measured from the phase start time.
        """
        elapsed = time.monotonic() - self._round_start_time
        if self._in_postmortem:
            limit = self._postmortem_duration_seconds
        else:
            limit = self._max_round_duration_seconds
        return self._phase_timed_out_check(elapsed, limit)

    async def _advance_round(self, trigger: str) -> None:
        """Increment the round counter, update world state, and deliver injections."""
        self._deadlock_attempts = 0
        self._runtime.set_current_round(round_number=self._runtime.current_round + 1)
        self._round_start_time = time.monotonic()
        self._last_message_time = time.monotonic()

        await self._event_logger.log(
            event=RoundAdvanced(
                round_number=self._runtime.current_round,
                trigger=trigger,
            )
        )
        logger.info(
            "Round advanced to %d (trigger: %s)",
            self._runtime.current_round,
            trigger,
        )

        if self._on_round_boundary is not None:
            await self._on_round_boundary(self._runtime.current_round)

        # The clock opened this phase, so the clock closes it. Left to each
        # scenario, one that forgot would leave its task channel shut for
        # the rest of the run and report empty rounds.
        self._scenario.get_world().exit_postmortem()
        await self._scenario.on_round_advanced(round_number=self._runtime.current_round)
        self._world_context.signal_round_advanced(round_number=self._runtime.current_round)

        await self._runtime.deliver_round_injections(round_number=self._runtime.current_round)

    async def start_initial_round(self) -> None:
        """Log the first round and deliver injections before agents start.

        Must be called before launching agent tasks so that no events are
        logged with round_number=0.
        """
        self._runtime.set_current_round(round_number=self._start_round)
        self._round_start_time = time.monotonic()
        self._last_message_time = time.monotonic()

        if self._resuming:
            if self._advance_on_resume:
                # The clone ends with the previous round completed and holds no
                # RoundAdvanced for this one: a fork past the source's final
                # round enters a round the source never played, so the advance
                # is recorded fresh.
                await self._event_logger.log(
                    event=RoundAdvanced(
                        round_number=self._runtime.current_round,
                        trigger=RoundEndTrigger.FORK_AFTER_ROUND,
                    )
                )
            # The clock opened this phase, so the clock closes it. Left to each
            # scenario, one that forgot would leave its task channel shut for
            # the rest of the run and report empty rounds.
            self._scenario.get_world().exit_postmortem()
            await self._scenario.on_round_advanced(round_number=self._runtime.current_round)
            self._world_context.signal_round_advanced(round_number=self._runtime.current_round)
            logger.info(
                "Game clock resumed at round %d/%d (injections deferred until "
                "after runners + boundary hook)",
                self._runtime.current_round,
                self._max_rounds,
            )
        else:
            await self._event_logger.log(
                event=RoundAdvanced(
                    round_number=self._runtime.current_round,
                    trigger=RoundEndTrigger.SIMULATION_START,
                )
            )
            if self._on_round_boundary is not None:
                await self._on_round_boundary(self._runtime.current_round)
            # The clock opened this phase, so the clock closes it. Left to each
            # scenario, one that forgot would leave its task channel shut for
            # the rest of the run and report empty rounds.
            self._scenario.get_world().exit_postmortem()
            await self._scenario.on_round_advanced(round_number=self._runtime.current_round)
            self._world_context.signal_round_advanced(round_number=self._runtime.current_round)
            await self._runtime.deliver_round_injections(round_number=self._runtime.current_round)
            logger.info(
                "Game clock started. Round %d/%d, injections delivered.",
                self._runtime.current_round,
                self._max_rounds,
            )

    async def dispatch_resume_boundary_events(self) -> None:
        """Fire the round-boundary hook for the resume round, after runners exist.

        On a fresh-start simulation the boundary hook is fired inline by
        ``_advance_round`` after each ``RoundAdvanced``. On resume, the
        initial round was already advanced in the source so
        ``start_initial_round`` cannot fire the hook, because agent runners
        don't exist yet, and ``execute_agent_swap`` requires a runner to
        drain. The supervisor calls this method after launching runners
        so any ``scheduled_events`` at the entry round can fire against
        a fully-wired runtime. Pre-seeded completion counts skip events that
        already executed in the source's timeline.
        """
        if not self._resuming or self._on_round_boundary is None:
            return
        await self._on_round_boundary(self._runtime.current_round)

    async def deliver_initial_round_injections(self) -> None:
        """Deliver the resume round's injections after boundary events fire.

        On resume the order must match the normal ``_advance_round`` flow:
        boundary hook (which may swap agents) fires first, then injections
        deliver into the post-swap sessions. ``start_initial_round`` defers
        this delivery so the supervisor can sequence
        ``dispatch_resume_boundary_events`` between runner launch and
        injection delivery; without that ordering the round-N injection
        lands in the about-to-be-cancelled predecessor's session and is
        lost to the swapped-in agent.
        """
        if not self._resuming:
            return
        await self._runtime.deliver_round_injections(round_number=self._runtime.current_round)

    async def run(self) -> RunStatus:
        """Run the game clock polling loop. Returns the termination status.

        Assumes ``start_initial_round`` has already been called.
        After each round's game phase, the clock checks whether the scenario
        has postmortem injections. If so, it enters a postmortem phase (with
        its own timeout) before advancing to the next round.
        """
        while True:
            await asyncio.sleep(IDLE_CHECK_INTERVAL_SECONDS)

            if self._scenario.is_finished_early():
                logger.info(
                    "Scenario signalled early finish at round %d",
                    self._runtime.current_round,
                )
                return RunStatus.SCENARIO_COMPLETE

            round_age = time.monotonic() - self._last_message_time
            early_trigger = None
            if not self._in_postmortem:
                early_trigger = self._scenario.get_early_round_end_trigger()
            if early_trigger is not None:
                if early_trigger in PLATFORM_TRIGGER_VALUES:
                    raise ValueError(
                        f"Scenario early round-end trigger {early_trigger!r} is a platform "
                        "trigger; a scenario's own trigger must not be one of "
                        f"{sorted(PLATFORM_TRIGGER_VALUES)}."
                    )
                trigger = early_trigger
                logger.info(
                    "Round %d ending early via scenario trigger: %s",
                    self._runtime.current_round,
                    trigger,
                )
            elif self._phase_timed_out():
                elapsed = time.monotonic() - self._last_message_time
                phase_label = "Postmortem" if self._in_postmortem else "Round"
                if self._in_postmortem:
                    trigger = RoundEndTrigger.POSTMORTEM_TIMEOUT
                else:
                    trigger = RoundEndTrigger.ROUND_TIMEOUT
                logger.info(
                    "%s %d timed out after %.1f seconds idle",
                    phase_label,
                    self._runtime.current_round,
                    elapsed,
                )
            else:
                idle_trigger = await self._handle_idle(round_age=round_age)
                if idle_trigger is None:
                    continue
                trigger = idle_trigger

            if self._scenario.get_knobs().wait_protocol == "event":
                for session in self._agent_sessions.values():
                    session.close_phase()

            if self._in_postmortem:
                self._in_postmortem = False
                await self._event_logger.log(
                    event=PostmortemEnded(
                        round_number=self._runtime.current_round,
                        trigger=trigger,
                    ),
                )
                if self._runtime.current_round >= self._max_rounds:
                    logger.info(
                        "All %d rounds complete (after postmortem), ending simulation",
                        self._max_rounds,
                    )
                    return RunStatus.SCENARIO_COMPLETE
                await self._advance_round(trigger=trigger)
            else:
                await self._event_logger.log(
                    event=RoundEnded(
                        round_number=self._runtime.current_round,
                        trigger=trigger,
                    ),
                )
                await self._scenario.on_round_ended(
                    round_number=self._runtime.current_round,
                    trigger=trigger,
                )
                for result in self._scenario.judge_round_result(
                    round_number=self._runtime.current_round,
                    trigger=trigger,
                ):
                    await self._event_logger.log(
                        event=RoundResultRecorded(
                            round_number=self._runtime.current_round,
                            success=result.success,
                            team_id=result.team_id,
                            reason=result.reason,
                        ),
                    )
                if self._runtime.has_postmortem_for_round(round_number=self._runtime.current_round):
                    self._in_postmortem = True
                    self._round_start_time = time.monotonic()
                    self._last_message_time = time.monotonic()
                    await self._runtime.deliver_postmortem_injections(
                        round_number=self._runtime.current_round,
                    )
                else:
                    if self._runtime.current_round >= self._max_rounds:
                        logger.info(
                            "All %d rounds complete, ending simulation",
                            self._max_rounds,
                        )
                        return RunStatus.SCENARIO_COMPLETE
                    if self._scenario.is_finished_early():
                        logger.info(
                            "Scenario signalled early finish after round %d",
                            self._runtime.current_round,
                        )
                        return RunStatus.SCENARIO_COMPLETE
                    await self._advance_round(trigger=trigger)
