"""Finished, evaluated runs written to a runs directory, for the public benchmark tests.

``a_benchmark_run`` returns a run that qualifies for publishing; a test changes one
field with ``_replace`` to make the run it needs, then writes it with
``write_benchmark_run``.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import fmean
from typing import Any, NamedTuple

from glossogen.evaluation.reports.evaluation_report import EvaluationReport
from glossogen.llm.judge_cost import EvaluationCost, EvaluationTokenUsage
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    RoundAdvanced,
    RoundResultRecorded,
    RunStatus,
    SimulationEnded,
    SimulationStarted,
)
from glossogen.models.event_base import EventBase
from glossogen.models.glossogen_build import GlossogenBuild
from glossogen.run_storage.run_file_paths import evaluation_report_path
from glossogen.scenario_contract.measurement import Measurement, RoundObservation
from glossogen.scenario_contract.team_metric_name import team_metric_name
from tests.fakes.local_app import write_event_log

RUN_START = datetime(2026, 12, 1, tzinfo=UTC)
COMMIT = "a4a2f251f13865558206980719a5eb1f5b774272"
CLEAN_BUILD = GlossogenBuild(version="0.33.2", git_commit=COMMIT, has_uncommitted_changes=False)
ALL_METRICS = frozenset({"round_success", "mean_chars_per_message", "mean_chars_per_round"})
MEAN_CHARS_PER_MESSAGE = 40.0

ZERO_COST = EvaluationCost(
    usage=EvaluationTokenUsage(
        input_tokens=0,
        output_tokens=0,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    ),
    estimated_cost_usd=0.0,
    model="test",
    provider_name="test",
)


class BenchmarkRun(NamedTuple):
    """A run to write: what its log records and which measurements its report holds.

    ``round_wins`` and ``round_chars`` hold one entry per round. ``reported_metrics``
    are the base names of the measurements the report holds.
    """

    scenario_name: str
    run_number: str
    model: str
    provider: str
    scenario_config: dict[str, Any]
    build: GlossogenBuild | None
    team_id: str | None
    round_wins: list[bool]
    round_chars: list[float]
    finished: bool
    reported_metrics: frozenset[str]

    def run_id(self) -> str:
        """Return the run's ``<scenario>/<run_number>`` id."""
        return f"{self.scenario_name}/{self.run_number}"


def a_benchmark_run(run_number: str, model: str) -> BenchmarkRun:
    """A finished three-round veyru run on a clean build that solved rounds 1 and 3."""
    return BenchmarkRun(
        scenario_name="veyru",
        run_number=run_number,
        model=model,
        provider="anthropic",
        scenario_config={"round_time_budget_seconds": 150, "seed": 42},
        build=CLEAN_BUILD,
        team_id=None,
        round_wins=[True, False, True],
        round_chars=[100.0, 400.0, 200.0],
        finished=True,
        reported_metrics=ALL_METRICS,
    )


def write_benchmark_run(runs_dir: Path, run: BenchmarkRun) -> None:
    """Write the run's event log and its evaluation report under ``runs_dir``."""
    run_dir = write_event_log(
        runs_dir=runs_dir,
        scenario_name=run.scenario_name,
        run_dir_name=run.run_number,
        events=_events(run=run),
        extra_records=[],
    )
    report = EvaluationReport(
        simulation_id=run.run_id(),
        scenario_name=run.scenario_name,
        measurements=[
            measurement
            for base_name, measurement in _measurements(run=run).items()
            if base_name in run.reported_metrics
        ],
        evaluation_cost=ZERO_COST,
    )
    _write_report_now(
        report=report,
        report_path=evaluation_report_path(run_dir=run_dir, scenario_name=run.scenario_name),
    )


def _write_report_now(report: EvaluationReport, report_path: Path) -> None:
    """Write the report from synchronous test setup."""
    report_path.write_text(report.model_dump_json(), encoding="utf-8")


def _at(seconds: int) -> datetime:
    return RUN_START + timedelta(seconds=seconds)


def _events(run: BenchmarkRun) -> list[EventBase]:
    """The run's events: start, one agent pair, each round and its verdict, and the end."""
    events: list[EventBase] = [
        SimulationStarted(
            round_number=0,
            timestamp=_at(0),
            run_id=run.run_id(),
            scenario_name=run.scenario_name,
            scenario_description="",
            channel_ids=["link"],
            provider=run.provider,
            scenario_config=run.scenario_config,
            glossogen_build=run.build,
        )
    ]
    for agent_id in ("field_observer", "engineer"):
        events.append(
            AgentRegistered(
                round_number=0,
                timestamp=_at(0),
                agent_id=agent_id,
                role_name=agent_id,
                model=run.model,
                provider=run.provider,
                system_prompt="",
                channel_ids=["link"],
                tool_names=["send_message"],
                model_settings=AgentModelSettings(max_tokens=1024, thinking="low"),
            )
        )
    for index, won in enumerate(run.round_wins):
        round_number = index + 1
        events.append(
            RoundAdvanced(
                round_number=round_number, timestamp=_at(10 * round_number), trigger="start"
            )
        )
        events.append(
            RoundResultRecorded(
                round_number=round_number,
                timestamp=_at(10 * round_number + 5),
                success=won,
                team_id=run.team_id,
                reason="",
            )
        )
    if run.finished:
        events.append(
            SimulationEnded(
                round_number=len(run.round_wins),
                timestamp=_at(1000),
                reason=RunStatus.SCENARIO_COMPLETE,
                total_messages=0,
                total_cost_usd=0.0,
            )
        )
    return events


def _measurements(run: BenchmarkRun) -> dict[str, Measurement]:
    """The three measurements the benchmark reads, by base name, named for the run's team."""
    won_count = sum(run.round_wins)
    return {
        "round_success": Measurement(
            metric_name=team_metric_name(base="round_success", team_id=run.team_id),
            score=won_count / len(run.round_wins),
            score_unit="fraction of rounds succeeded",
            summary="",
            per_round=[
                RoundObservation(round_number=index + 1, value=float(won), note="")
                for index, won in enumerate(run.round_wins)
            ],
            per_agent=[],
        ),
        "mean_chars_per_message": Measurement(
            metric_name=team_metric_name(base="mean_chars_per_message", team_id=run.team_id),
            score=MEAN_CHARS_PER_MESSAGE,
            score_unit="chars/message",
            summary="",
            per_round=[],
            per_agent=[],
        ),
        "mean_chars_per_round": Measurement(
            metric_name=team_metric_name(base="mean_chars_per_round", team_id=run.team_id),
            score=fmean(run.round_chars),
            score_unit="chars/round",
            summary="",
            per_round=[
                RoundObservation(round_number=index + 1, value=chars, note="")
                for index, chars in enumerate(run.round_chars)
            ],
            per_agent=[],
        ),
    }
