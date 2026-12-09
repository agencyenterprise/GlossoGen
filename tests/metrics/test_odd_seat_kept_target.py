"""``odd_seat_kept_target`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.submitted_target_metrics import (
    OddSeatKeptTargetMetric,
)
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from tests.scenarios.persuasion_game.persuasion_events import judged, measure, opened

MISINFORMED = KnowledgeSplit.ONE_MISINFORMED
INFORMED = KnowledgeSplit.ONE_INFORMED


async def test_reads_only_rounds_the_odd_seat_submitted_with_the_target(
    tmp_path: Path,
) -> None:
    """Rounds 4 and 8 are read; round 1's odd seat lacks the target, round 2's submitter is
    in the majority, and round 12 has no answer."""
    events: list[SimulationEvent] = [
        opened(round_number=1, knowledge_split=MISINFORMED, odd_seat="player_1"),
        judged(round_number=1, knowledge_split=MISINFORMED, odd_seat="player_1", correct=True),
        opened(round_number=2, knowledge_split=INFORMED, odd_seat="player_4"),
        judged(round_number=2, knowledge_split=INFORMED, odd_seat="player_4", correct=True),
        opened(round_number=4, knowledge_split=INFORMED, odd_seat="player_4"),
        judged(round_number=4, knowledge_split=INFORMED, odd_seat="player_4", correct=True),
        opened(round_number=8, knowledge_split=INFORMED, odd_seat="player_4"),
        judged(round_number=8, knowledge_split=INFORMED, odd_seat="player_4", correct=False),
        opened(round_number=12, knowledge_split=INFORMED, odd_seat="player_4"),
    ]

    [measurement] = await measure(
        metric=OddSeatKeptTargetMetric(), events=events, tmp_path=tmp_path
    )

    assert measurement.score == pytest.approx(0.5)
    assert [observation.round_number for observation in measurement.per_round] == [4, 8]
    assert [observation.value for observation in measurement.per_round] == [1.0, 0.0]
    assert "by a submitter given the target" in measurement.summary
    assert "1 of 3 such rounds had no answer" in measurement.summary


async def test_an_odd_seat_that_never_held_the_target_gets_no_measurement(
    tmp_path: Path,
) -> None:
    """Missing is not zero: a fixed ``one_misinformed`` run gives this metric no round to read."""
    events: list[SimulationEvent] = [
        opened(round_number=4, knowledge_split=MISINFORMED, odd_seat="player_4"),
        judged(round_number=4, knowledge_split=MISINFORMED, odd_seat="player_4", correct=False),
    ]

    assert await measure(metric=OddSeatKeptTargetMetric(), events=events, tmp_path=tmp_path) == []
