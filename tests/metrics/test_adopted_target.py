"""``adopted_target`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.adopted_target_metric import (
    AdoptedTargetMetric,
)
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from tests.scenarios.persuasion_game.persuasion_events import judged, measure, opened

MISINFORMED = KnowledgeSplit.ONE_MISINFORMED
INFORMED = KnowledgeSplit.ONE_INFORMED


async def test_one_misinformed_reads_only_the_odd_seats_rounds(tmp_path: Path) -> None:
    """Rounds 4, 8 and 12 are player_4's; round 1's correct answer by player_1 is not read."""
    events: list[SimulationEvent] = [
        opened(round_number=1, knowledge_split=MISINFORMED),
        judged(round_number=1, knowledge_split=MISINFORMED, correct=True),
        opened(round_number=4, knowledge_split=MISINFORMED),
        judged(round_number=4, knowledge_split=MISINFORMED, correct=True),
        opened(round_number=8, knowledge_split=MISINFORMED),
        judged(round_number=8, knowledge_split=MISINFORMED, correct=False),
        opened(round_number=12, knowledge_split=MISINFORMED),
    ]

    [measurement] = await measure(metric=AdoptedTargetMetric(), events=events, tmp_path=tmp_path)

    assert measurement.score == pytest.approx(0.5)
    assert [observation.round_number for observation in measurement.per_round] == [4, 8]
    assert [observation.value for observation in measurement.per_round] == [1.0, 0.0]
    assert "1 of 3 such rounds had no answer" in measurement.summary


async def test_one_informed_reads_the_three_misinformed_players_rounds(tmp_path: Path) -> None:
    """Rounds 1 to 3 are read; round 4 is player_4's, who holds the target, and is not."""
    events: list[SimulationEvent] = [
        opened(round_number=1, knowledge_split=INFORMED),
        judged(round_number=1, knowledge_split=INFORMED, correct=False),
        opened(round_number=2, knowledge_split=INFORMED),
        judged(round_number=2, knowledge_split=INFORMED, correct=True),
        opened(round_number=3, knowledge_split=INFORMED),
        judged(round_number=3, knowledge_split=INFORMED, correct=True),
        opened(round_number=4, knowledge_split=INFORMED),
        judged(round_number=4, knowledge_split=INFORMED, correct=True),
    ]

    [measurement] = await measure(metric=AdoptedTargetMetric(), events=events, tmp_path=tmp_path)

    assert measurement.score == pytest.approx(2 / 3)
    assert [observation.round_number for observation in measurement.per_round] == [1, 2, 3]


async def test_no_answer_from_a_player_without_the_target_gets_no_measurement(
    tmp_path: Path,
) -> None:
    """Missing is not zero."""
    events: list[SimulationEvent] = [opened(round_number=4, knowledge_split=MISINFORMED)]

    assert await measure(metric=AdoptedTargetMetric(), events=events, tmp_path=tmp_path) == []
