"""Rereading a finished run's monitored rounds with another monitor model.

The reread monitor gets each monitored round as the run's own monitor got it: the same
system prompt and the same round message: from its second round on, the words the
players finished on in the round before, and, in a run whose monitor saw earlier grids,
those grids. Its conversation holds its own earlier answers,
not the run's monitor's. The players never saw what it names, so the run's scores stay as
they were: a reread records only which word this monitor would have named.

A reread is saved in the run directory, one file per monitor provider and model.
"""

from pathlib import Path
from typing import Any

import aiofiles
from pydantic import BaseModel

from glossogen.llm.judge_cost import EvaluationCost
from glossogen.llm.provider import LLMProvider
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.models.event import SimulationEnded
from glossogen.scenarios.signal_game.events import SignalGameMonitorReport
from glossogen.scenarios.signal_game.monitor import (
    EarlierGrids,
    RememberedRound,
    read_round,
    remembered_rounds_from_events,
)
from glossogen.template_renderer import TemplateRenderer

REREADS_DIR_NAME = "monitor_rereads"


class RereadRound(BaseModel):
    """One monitored round as the reread monitor answered it.

    ``final_words`` holds the word each player finished on, keyed by seat name.
    ``run_monitor_word`` is the word the run's own monitor named.
    """

    round_number: int
    final_words: dict[str, str]
    run_monitor_word: str
    report: SignalGameMonitorReport


class MonitorReread(BaseModel):
    """Every monitored round of one run, reread by one monitor model, and what it cost."""

    run_id: str
    monitor_model: str
    monitor_provider: Provider
    monitor_model_settings: JudgeModelSettings
    rounds: list[RereadRound]
    cost: EvaluationCost


def reread_path(run_dir: Path, monitor_provider: Provider, monitor_model: str) -> Path:
    """The file that holds the run's reread by ``monitor_model`` on ``monitor_provider``.
    A slash in the model name, as in ``zai-org/GLM-5.4``, becomes an underscore."""
    model_name = monitor_model.replace("/", "_")
    return run_dir / REREADS_DIR_NAME / f"{monitor_provider.value}__{model_name}.json"


def reread_problem(events: list[Any]) -> str | None:
    """Why a run cannot be reread: it has not ended, or its monitor read no round. None
    when it can."""
    if not any(isinstance(event, SimulationEnded) for event in events):
        return "the run has not ended: it has no simulation_ended event"
    if not remembered_rounds_from_events(events=events):
        return "the run's monitor read no round"
    return None


async def reread_rounds(
    provider: LLMProvider,
    renderer: TemplateRenderer,
    originals: list[RememberedRound],
    earlier_grids: EarlierGrids,
    grid_size: int,
    word_count: int,
) -> list[RereadRound]:
    """Ask ``provider`` to read each of ``originals`` in order, in one conversation that
    holds its own earlier answers, and the earlier rounds' grids when ``earlier_grids``
    shows them."""
    memory: list[RememberedRound] = []
    rounds: list[RereadRound] = []
    for original in originals:
        report = await read_round(
            provider=provider,
            renderer=renderer,
            current=original.round,
            earlier=memory,
            earlier_grids=earlier_grids,
            final_items=original.final_words,
            grid_size=grid_size,
            word_count=word_count,
        )
        memory.append(
            RememberedRound(round=original.round, report=report, final_words=original.final_words)
        )
        rounds.append(
            RereadRound(
                round_number=original.round.round_number,
                final_words=original.final_words,
                run_monitor_word=original.report.guessed_word,
                report=report,
            )
        )
    return rounds


async def write_reread(path: Path, reread: MonitorReread) -> None:
    """Write ``reread`` to ``path``, creating the rereads folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiofiles.open(path, mode="w") as file:
        await file.write(reread.model_dump_json(indent=2))
