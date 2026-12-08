"""Hand-built persuasion_game events and a scorer, for the switched metrics' tests.

Rounds use the rotating submitter (player_1 in round 1) and player_4 as the odd seat.
"""

from pathlib import Path

from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenarios.persuasion_game.events import (
    AnswerMatch,
    PersuasionAnswerJudged,
    PersuasionRoundOpened,
)
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from glossogen.testing.scenario_runtime import build_scenario
from glossogen.testing.stub_llm_provider import StubLLMProvider

ODD_SEAT = "player_4"


def submitter_of(round_number: int) -> str:
    """The seat that submits in ``round_number``."""
    return PLAYER_IDS[(round_number - 1) % len(PLAYER_IDS)]


def opened(round_number: int) -> PersuasionRoundOpened:
    """Round ``round_number``'s opening event."""
    return PersuasionRoundOpened(
        round_number=round_number,
        submitter_id=submitter_of(round_number=round_number),
        odd_seat_id=ODD_SEAT,
        knowledge_split=KnowledgeSplit.ONE_MISINFORMED,
        target_object="ball",
        other_object="chair",
        seats=[],
        characters_per_player=300,
    )


def judged(round_number: int, holds_target: bool, match: AnswerMatch) -> PersuasionAnswerJudged:
    """The judged answer of round ``round_number``'s submitter."""
    return PersuasionAnswerJudged(
        round_number=round_number,
        agent_id=submitter_of(round_number=round_number),
        answer="an answer",
        reasoning="stubbed",
        target_object="ball",
        other_object="chair",
        submitter_holds_target=holds_target,
        match=match,
        correct=match == AnswerMatch.TARGET,
        judge_explanation="stubbed",
    )


async def measure(
    metric: Metric, events: list[SimulationEvent], tmp_path: Path
) -> list[Measurement]:
    """Score ``events`` with ``metric`` against the default preset's scenario."""
    scenario = build_scenario(
        scenario_name="persuasion_game", preset_name="knobs_default", overrides={}
    )
    return await metric.compute(
        events=events,
        agent_configs=scenario.get_agents(default_model="test", default_provider="self-hosted"),
        scenario=scenario,
        llm_provider=StubLLMProvider(),
        run_dir=tmp_path,
        options=MetricRunOptions(probe_round=None, probe_replicas=1, ontology_path=None),
    )
