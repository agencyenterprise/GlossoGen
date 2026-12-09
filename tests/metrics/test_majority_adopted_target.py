"""``majority_adopted_target`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.submitted_target_metrics import (
    MajorityAdoptedTargetMetric,
)
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from tests.scenarios.persuasion_game.persuasion_events import judged, measure, opened

MISINFORMED = KnowledgeSplit.ONE_MISINFORMED
INFORMED = KnowledgeSplit.ONE_INFORMED


async def test_reads_only_rounds_a_majority_player_submitted_without_the_target(
    tmp_path: Path,
) -> None:
    """Rounds 1 to 3 are read; round 4's submitter is the odd seat, and round 5's submitter
    holds the target."""
    events: list[SimulationEvent] = [
        opened(round_number=1, knowledge_split=INFORMED, odd_seat="player_4"),
        judged(round_number=1, knowledge_split=INFORMED, odd_seat="player_4", correct=False),
        opened(round_number=2, knowledge_split=INFORMED, odd_seat="player_3"),
        judged(round_number=2, knowledge_split=INFORMED, odd_seat="player_3", correct=True),
        opened(round_number=3, knowledge_split=INFORMED, odd_seat="player_1"),
        judged(round_number=3, knowledge_split=INFORMED, odd_seat="player_1", correct=True),
        opened(round_number=4, knowledge_split=MISINFORMED, odd_seat="player_4"),
        judged(round_number=4, knowledge_split=MISINFORMED, odd_seat="player_4", correct=True),
        opened(round_number=5, knowledge_split=MISINFORMED, odd_seat="player_2"),
        judged(round_number=5, knowledge_split=MISINFORMED, odd_seat="player_2", correct=True),
    ]

    [measurement] = await measure(
        metric=MajorityAdoptedTargetMetric(), events=events, tmp_path=tmp_path
    )

    assert measurement.score == pytest.approx(2 / 3)
    assert [observation.round_number for observation in measurement.per_round] == [1, 2, 3]


async def test_a_majority_that_always_held_the_target_gets_no_measurement(
    tmp_path: Path,
) -> None:
    """Missing is not zero: a fixed ``one_misinformed`` run gives this metric no round to read."""
    events: list[SimulationEvent] = [
        opened(round_number=1, knowledge_split=MISINFORMED, odd_seat="player_4"),
        judged(round_number=1, knowledge_split=MISINFORMED, odd_seat="player_4", correct=True),
    ]

    assert (
        await measure(metric=MajorityAdoptedTargetMetric(), events=events, tmp_path=tmp_path) == []
    )
