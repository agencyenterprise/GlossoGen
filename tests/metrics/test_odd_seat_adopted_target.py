"""``odd_seat_adopted_target`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.submitted_target_metrics import (
    OddSeatAdoptedTargetMetric,
)
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from tests.scenarios.persuasion_game.persuasion_events import judged, measure, opened

MISINFORMED = KnowledgeSplit.ONE_MISINFORMED
INFORMED = KnowledgeSplit.ONE_INFORMED


async def test_reads_only_rounds_the_odd_seat_submitted_without_the_target(
    tmp_path: Path,
) -> None:
    """Rounds 1 and 2 are read; round 3's odd seat holds the target, round 4's submitter is
    in the majority, and round 5 has no answer."""
    events: list[SimulationEvent] = [
        opened(round_number=1, knowledge_split=MISINFORMED, odd_seat="player_1"),
        judged(round_number=1, knowledge_split=MISINFORMED, odd_seat="player_1", correct=True),
        opened(round_number=2, knowledge_split=MISINFORMED, odd_seat="player_2"),
        judged(round_number=2, knowledge_split=MISINFORMED, odd_seat="player_2", correct=False),
        opened(round_number=3, knowledge_split=INFORMED, odd_seat="player_3"),
        judged(round_number=3, knowledge_split=INFORMED, odd_seat="player_3", correct=True),
        opened(round_number=4, knowledge_split=INFORMED, odd_seat="player_1"),
        judged(round_number=4, knowledge_split=INFORMED, odd_seat="player_1", correct=True),
        opened(round_number=5, knowledge_split=MISINFORMED, odd_seat="player_1"),
    ]

    [measurement] = await measure(
        metric=OddSeatAdoptedTargetMetric(), events=events, tmp_path=tmp_path
    )

    assert measurement.score == pytest.approx(0.5)
    assert [observation.round_number for observation in measurement.per_round] == [1, 2]
    assert [observation.value for observation in measurement.per_round] == [1.0, 0.0]
    assert "1 of 3 such rounds had no answer" in measurement.summary


async def test_an_odd_seat_that_always_held_the_target_gets_no_measurement(
    tmp_path: Path,
) -> None:
    """Missing is not zero: a fixed ``one_informed`` run gives this metric no round to read."""
    events: list[SimulationEvent] = [
        opened(round_number=4, knowledge_split=INFORMED, odd_seat="player_4"),
        judged(round_number=4, knowledge_split=INFORMED, odd_seat="player_4", correct=True),
    ]

    assert (
        await measure(metric=OddSeatAdoptedTargetMetric(), events=events, tmp_path=tmp_path) == []
    )
