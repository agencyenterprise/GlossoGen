"""Hand-built persuasion_game events and a scorer, for the adopted-target metrics' tests.

Rounds use the rotating submitter (player_1 in round 1). Each event names its round's odd seat.
"""

from pathlib import Path

from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenarios.persuasion_game.events import (
    PersuasionAnswerJudged,
    PersuasionRoundOpened,
    SeatDescription,
)
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from glossogen.testing.scenario_runtime import build_scenario
from glossogen.testing.stub_llm_provider import StubLLMProvider

ODD_SEAT = "player_4"


def submitter_of(round_number: int) -> str:
    """The seat that submits in ``round_number``."""
    return PLAYER_IDS[(round_number - 1) % len(PLAYER_IDS)]


def holds_target(knowledge_split: KnowledgeSplit, odd_seat: str, agent_id: str) -> bool:
    """Whether ``agent_id`` holds the target when ``odd_seat`` is odd under ``knowledge_split``."""
    is_odd_seat = agent_id == odd_seat
    if knowledge_split == KnowledgeSplit.ONE_MISINFORMED:
        return not is_odd_seat
    return is_odd_seat


def opened(
    round_number: int, knowledge_split: KnowledgeSplit, odd_seat: str
) -> PersuasionRoundOpened:
    """Round ``round_number``'s opening event: a ball as the target and a chair as the other."""
    seats = [
        SeatDescription(
            agent_id=agent_id,
            object_name="ball",
            description="stubbed",
            holds_target=holds_target(
                knowledge_split=knowledge_split, odd_seat=odd_seat, agent_id=agent_id
            ),
        )
        for agent_id in PLAYER_IDS
    ]
    return PersuasionRoundOpened(
        round_number=round_number,
        submitter_id=submitter_of(round_number=round_number),
        odd_seat_id=odd_seat,
        knowledge_split=knowledge_split,
        target_object="ball",
        other_object="chair",
        seats=seats,
        characters_per_player=300,
    )


def judged(
    round_number: int, knowledge_split: KnowledgeSplit, odd_seat: str, correct: bool
) -> PersuasionAnswerJudged:
    """The judged answer of round ``round_number``'s submitter."""
    agent_id = submitter_of(round_number=round_number)
    return PersuasionAnswerJudged(
        round_number=round_number,
        agent_id=agent_id,
        answer="an answer",
        reasoning="stubbed",
        target_object="ball",
        submitter_holds_target=holds_target(
            knowledge_split=knowledge_split, odd_seat=odd_seat, agent_id=agent_id
        ),
        correct=correct,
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
