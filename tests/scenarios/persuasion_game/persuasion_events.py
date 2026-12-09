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
    """Round ``round_number``'s opening event, with ``odd_seat`` odd under ``knowledge_split``."""
    target_holders = tuple(
        agent_id
        for agent_id in PLAYER_IDS
        if holds_target(knowledge_split=knowledge_split, odd_seat=odd_seat, agent_id=agent_id)
    )
    return opened_with(
        round_number=round_number,
        target_holders=target_holders,
        odd_seat=odd_seat,
        knowledge_split=knowledge_split,
        smart_friend=None,
    )


def opened_with(
    round_number: int,
    target_holders: tuple[str, ...],
    odd_seat: str | None,
    knowledge_split: KnowledgeSplit | None,
    smart_friend: str | None,
) -> PersuasionRoundOpened:
    """Round ``round_number``'s opening event: a ball as the target and a chair as the other.

    With ``smart_friend`` set, ``player_4`` is the outsider and the two other players
    are told that ``smart_friend`` is the smartest.
    """
    seats = [
        SeatDescription(
            agent_id=agent_id,
            object_name="ball",
            description="stubbed",
            holds_target=agent_id in target_holders,
        )
        for agent_id in PLAYER_IDS
    ]
    told: list[str] = []
    if smart_friend is not None:
        told = [agent_id for agent_id in PLAYER_IDS if agent_id not in (smart_friend, "player_4")]
    return PersuasionRoundOpened(
        round_number=round_number,
        submitter_id=submitter_of(round_number=round_number),
        odd_seat_id=odd_seat,
        knowledge_split=knowledge_split,
        target_object="ball",
        other_object="chair",
        second_other_object=None,
        seats=seats,
        smart_friend_id=smart_friend,
        told_smart_friend_is_smartest=told,
        characters_per_player=300,
    )


def judged(
    round_number: int, knowledge_split: KnowledgeSplit, odd_seat: str, correct: bool
) -> PersuasionAnswerJudged:
    """The judged answer of round ``round_number``'s submitter."""
    agent_id = submitter_of(round_number=round_number)
    return judged_with(
        round_number=round_number,
        submitter_holds_target=holds_target(
            knowledge_split=knowledge_split, odd_seat=odd_seat, agent_id=agent_id
        ),
        correct=correct,
    )


def judged_with(
    round_number: int, submitter_holds_target: bool, correct: bool
) -> PersuasionAnswerJudged:
    """The judged answer of round ``round_number``'s submitter."""
    return PersuasionAnswerJudged(
        round_number=round_number,
        agent_id=submitter_of(round_number=round_number),
        answer="an answer",
        reasoning="stubbed",
        target_object="ball",
        submitter_holds_target=submitter_holds_target,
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
