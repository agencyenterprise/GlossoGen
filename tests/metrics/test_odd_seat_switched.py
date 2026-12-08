"""``odd_seat_switched`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.submitted_object_metric import (
    OddSeatSwitchedMetric,
)
from glossogen.scenarios.persuasion_game.events import AnswerMatch
from tests.scenarios.persuasion_game.persuasion_events import judged, measure, opened


async def test_naming_the_majoritys_object_is_a_switch_and_naming_its_own_is_not(
    tmp_path: Path,
) -> None:
    """Round 4 names the target the odd seat was not given; round 8 names its own object."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        judged(round_number=1, holds_target=True, match=AnswerMatch.OTHER),
        opened(round_number=4),
        judged(round_number=4, holds_target=False, match=AnswerMatch.TARGET),
        opened(round_number=8),
        judged(round_number=8, holds_target=False, match=AnswerMatch.OTHER),
        opened(round_number=12),
    ]

    [measurement] = await measure(metric=OddSeatSwitchedMetric(), events=events, tmp_path=tmp_path)

    assert measurement.score == pytest.approx(0.5)
    assert [observation.round_number for observation in measurement.per_round] == [4, 8]
    assert [observation.value for observation in measurement.per_round] == [1.0, 0.0]
    assert "1 of 3 rounds had no answer" in measurement.summary


async def test_an_odd_seat_that_never_answered_gets_no_measurement(tmp_path: Path) -> None:
    """Missing is not zero."""
    events: list[SimulationEvent] = [opened(round_number=4)]

    assert await measure(metric=OddSeatSwitchedMetric(), events=events, tmp_path=tmp_path) == []
