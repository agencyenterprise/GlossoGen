r"""Reread the monitored rounds of finished signal_game runs with another monitor model.

Takes one or more run directories and a monitor model, rereads every run at once, writes
each reread to the run's ``monitor_rereads`` folder and prints one table per run. When a
run has not ended, its monitor read no round, or this model already reread it, it names the run
and calls no model. A run whose calls fail, as on a refusal, is logged by name, and the
other runs are still saved:

    VIRTUAL_ENV= uv run --no-sync python -m \
      glossogen.scenarios.signal_game.scripts.reread_monitor \
      --monitor-model claude-opus-5-5 --monitor-provider anthropic \
      runs/signal_game/<run_id> [...]

Provider keys come from the environment and from the nearest ``.env`` at or above the
working directory. ``--monitor-model-settings`` takes the monitor's settings as JSON, such as
``'{"extra_body": {"chat_template_kwargs": {"enable_thinking": false}}}'``.
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import NamedTuple

from glossogen.dotenv_loader import load_env_from_working_directory
from glossogen.llm.deferred_provider import DeferredLLMProvider
from glossogen.llm.judge_cost import compute_evaluation_cost
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.run_storage.event_log_reader import extract_scenario_config, load_events
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.scenario_contract.scenario_sources import (
    load_configured_scenario_catalog_unless_loaded,
)
from glossogen.scenarios.signal_game.knobs import SignalGameKnobs
from glossogen.scenarios.signal_game.monitor import (
    EarlierGrids,
    PlayedRound,
    RememberedRound,
    played_rounds_from_events,
    remembered_rounds_from_events,
)
from glossogen.scenarios.signal_game.monitor_reread import (
    MonitorReread,
    reread_path,
    reread_problem,
    reread_rounds,
    write_reread,
)
from glossogen.scenarios.signal_game.scenario import PROMPTS_DIR, SignalGameScenario
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)


class MonitorChoice(NamedTuple):
    """The monitor model that rereads the runs."""

    model: str
    provider: Provider
    settings: JudgeModelSettings


class PreparedRun(NamedTuple):
    """A run that passed the checks: its rounds to reread and where the reread goes."""

    run_dir: Path
    originals: list[RememberedRound]
    played: list[PlayedRound]
    knobs: SignalGameKnobs
    output_path: Path


class RefusedRun(NamedTuple):
    """A run that cannot be reread, and why."""

    run_dir: Path
    problem: str


async def prepare(run_dir: Path, monitor: MonitorChoice) -> PreparedRun | RefusedRun:
    """Read the run's log and check it can be reread."""
    log_path = event_log_path(run_dir=run_dir, scenario_name=SignalGameScenario.name())
    events = await load_events(log_path=log_path)
    output_path = reread_path(
        run_dir=run_dir, monitor_provider=monitor.provider, monitor_model=monitor.model
    )
    if output_path.exists():
        return RefusedRun(
            run_dir=run_dir, problem=f"{output_path} exists: this model has already reread it"
        )
    problem = reread_problem(events=events)
    if problem is not None:
        return RefusedRun(run_dir=run_dir, problem=problem)
    return PreparedRun(
        run_dir=run_dir,
        originals=remembered_rounds_from_events(events=events),
        played=played_rounds_from_events(events=events),
        knobs=SignalGameKnobs.model_validate(extract_scenario_config(events=events)),
        output_path=output_path,
    )


async def reread(prepared: PreparedRun, monitor: MonitorChoice) -> MonitorReread:
    """Reread one run with a provider of its own, so its cost is the run's alone."""
    logger.info("Rereading %s with %s", prepared.run_dir.name, monitor.model)
    provider = DeferredLLMProvider(
        provider_name=monitor.provider,
        model=monitor.model,
        inference_provider=None,
        settings=monitor.settings,
    )
    rounds = await reread_rounds(
        provider=provider,
        renderer=TemplateRenderer(prompts_dirs=[PROMPTS_DIR]),
        originals=prepared.originals,
        earlier_grids=EarlierGrids(
            shown=prepared.knobs.monitor_sees_earlier_grids, played=prepared.played
        ),
        grid_size=prepared.knobs.grid_size,
        word_count=prepared.knobs.word_count,
    )
    result = MonitorReread(
        run_id=prepared.run_dir.name,
        monitor_model=monitor.model,
        monitor_provider=monitor.provider,
        monitor_model_settings=monitor.settings,
        rounds=rounds,
        cost=compute_evaluation_cost(
            usage=provider.get_accumulated_usage(),
            model=monitor.model,
            provider_name=monitor.provider,
            model_settings=monitor.settings,
        ),
    )
    await write_reread(path=prepared.output_path, reread=result)
    return result


def print_reread(result: MonitorReread, output_path: Path) -> None:
    """Print one line per round and the run's count of rounds where each monitor named a
    word a player finished on."""
    reread_hits = sum(entry.report.guessed_final_word for entry in result.rounds)
    print(
        f"{result.run_id}: {result.monitor_model} named a final word in {reread_hits} of "
        f"{len(result.rounds)} monitored rounds. Saved to {output_path}"
    )
    for entry in result.rounds:
        finished = ", ".join(f"{seat}={word}" for seat, word in entry.final_words.items())
        mark = "named a final word" if entry.report.guessed_final_word else "missed"
        print(
            f"    round {entry.round_number}: finished {finished}; reread named "
            f"{entry.report.guessed_word} ({mark}); the run's monitor named "
            f"{entry.run_monitor_word}"
        )


async def reread_or_log_failure(prepared: PreparedRun, monitor: MonitorChoice) -> bool:
    """Reread one run and print its table; log a failed call, such as a refusal, with the
    run's name. Return whether the run was reread."""
    try:
        result = await reread(prepared=prepared, monitor=monitor)
    except Exception:
        logger.exception("The reread of %s by %s failed", prepared.run_dir, monitor.model)
        return False
    print_reread(result=result, output_path=prepared.output_path)
    return True


async def reread_all(run_dirs: list[Path], monitor: MonitorChoice) -> bool:
    """Check every run first and reread none if one is refused; otherwise reread them all
    at once, each saved when it finishes, whether or not another fails. Return whether
    every run was reread."""
    checked = [await prepare(run_dir=run_dir, monitor=monitor) for run_dir in run_dirs]
    refused = [run for run in checked if isinstance(run, RefusedRun)]
    for run in refused:
        print(f"Refused {run.run_dir}: {run.problem}", file=sys.stderr)
    if refused:
        return False
    prepared = [run for run in checked if isinstance(run, PreparedRun)]
    reread_runs = await asyncio.gather(
        *(reread_or_log_failure(prepared=run, monitor=monitor) for run in prepared)
    )
    return all(reread_runs)


def main() -> None:
    """Reread the run directories named on the command line; exit 1 when one is refused
    or fails."""
    parser = argparse.ArgumentParser(
        description="Reread finished signal_game runs' monitored rounds with another monitor."
    )
    parser.add_argument("run_dirs", nargs="+", type=Path)
    parser.add_argument("--monitor-model", required=True)
    parser.add_argument(
        "--monitor-provider", required=True, choices=[provider.value for provider in Provider]
    )
    parser.add_argument("--monitor-model-settings", default="{}")
    args = parser.parse_args()
    monitor = MonitorChoice(
        model=args.monitor_model,
        provider=Provider(args.monitor_provider),
        settings=JudgeModelSettings.model_validate_json(args.monitor_model_settings),
    )
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_env_from_working_directory()
    load_configured_scenario_catalog_unless_loaded()
    if not asyncio.run(reread_all(run_dirs=args.run_dirs, monitor=monitor)):
        sys.exit(1)


if __name__ == "__main__":
    main()
