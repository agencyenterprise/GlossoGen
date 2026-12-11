"""Reading one finished run off disk for the benchmark, and refusing it when it does not qualify.

A run qualifies when its log ends with ``simulation_ended`` for a completed
scenario, every agent played one model with one reasoning effort and no agent was
swapped, its scenario judged one team's rounds, and its evaluation report holds
the measurements the benchmark shows. The model, the provider and the setting
come from the log, never from the manifest.
"""

from pathlib import Path
from typing import Any, NamedTuple

import aiofiles.os
from pydantic_ai.settings import ThinkingLevel

from glossogen.evaluation.reports.evaluation_report import load_report
from glossogen.models.event import (
    AgentRegistered,
    AgentSwappedMidRun,
    RoundResultRecorded,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
)
from glossogen.models.glossogen_build import GlossogenBuild
from glossogen.public_benchmark.benchmark_publish_refusal import RunRefused
from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_run_values import RunValues, run_values
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.run_file_paths import evaluation_report_path, event_log_path


class BenchmarkedModel(NamedTuple):
    """The model every agent of a run played."""

    model: str
    provider: str
    thinking: ThinkingLevel | None


class RecordedBenchmarkRun(NamedTuple):
    """One qualifying run: where its log is, what it recorded and the values it contributes.

    ``scenario_config`` is the knob values its ``simulation_started`` event recorded.
    """

    run_id: PublishedRunId
    log_path: Path
    scenario_config: dict[str, Any]
    played: BenchmarkedModel
    build: GlossogenBuild | None
    values: RunValues


async def read_benchmark_run(runs_dir: Path, run_id: PublishedRunId) -> RecordedBenchmarkRun:
    """Read the run ``run_id`` under ``runs_dir``, raising ``RunRefused`` unless it qualifies."""
    run_dir = runs_dir / run_id.scenario_name / run_id.run_number
    log_path = event_log_path(run_dir=run_dir, scenario_name=run_id.scenario_name)
    if not await aiofiles.os.path.isfile(log_path):
        raise RunRefused(f"there is no event log at {log_path}")
    events = await load_events(log_path=log_path)
    started = _simulation_started(events=events)
    _refuse_unfinished(events=events)
    report = await load_report(
        report_path=evaluation_report_path(run_dir=run_dir, scenario_name=run_id.scenario_name)
    )
    if report is None:
        raise RunRefused("the run has no evaluation report")
    return RecordedBenchmarkRun(
        run_id=run_id,
        log_path=log_path,
        scenario_config=dict(started.scenario_config),
        played=_played_model(events=events),
        build=started.glossogen_build,
        values=run_values(measurements=report.measurements, team_id=_judged_team(events=events)),
    )


def _simulation_started(events: list[SimulationEvent]) -> SimulationStarted:
    """Return the log's ``simulation_started`` event."""
    for event in events:
        if isinstance(event, SimulationStarted):
            return event
    raise RunRefused("the log has no simulation_started event")


def _refuse_unfinished(events: list[SimulationEvent]) -> None:
    """Refuse a run whose log has no ``simulation_ended``, or one that did not complete."""
    ended = [event for event in events if isinstance(event, SimulationEnded)]
    if not ended:
        raise RunRefused("the run has not finished: its log has no simulation_ended event")
    reason = ended[-1].reason
    if reason != RunStatus.SCENARIO_COMPLETE:
        raise RunRefused(
            f"the run ended with {reason.value}, not {RunStatus.SCENARIO_COMPLETE.value}"
        )


def _played_model(events: list[SimulationEvent]) -> BenchmarkedModel:
    """Return the one model every agent played, refusing a run with several or with a swap."""
    if any(isinstance(event, AgentSwappedMidRun) for event in events):
        raise RunRefused("an agent was swapped during the run")
    played = {
        BenchmarkedModel(
            model=event.model,
            provider=event.provider,
            thinking=event.model_settings.thinking,
        )
        for event in events
        if isinstance(event, AgentRegistered)
    }
    if len(played) != 1:
        described = sorted(f"{entry.provider}:{entry.model}" for entry in played)
        raise RunRefused(f"the agents must all play one model; they played {described}")
    return played.pop()


def _judged_team(events: list[SimulationEvent]) -> str | None:
    """Return the team whose rounds the scenario judged, ``None`` for a single-team run."""
    teams = {event.team_id for event in events if isinstance(event, RoundResultRecorded)}
    if not teams:
        raise RunRefused("the scenario judged no round")
    if len(teams) != 1:
        described = sorted(str(team) for team in teams)
        raise RunRefused(f"the scenario judged several teams, {described}; the benchmark needs one")
    return teams.pop()
