"""``majority_switched`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.submitted_object_metric import (
    MajoritySwitchedMetric,
)
from glossogen.scenarios.persuasion_game.events import AnswerMatch
from tests.scenarios.persuasion_game.persuasion_events import judged, measure, opened


async def test_only_naming_the_object_the_submitter_was_not_given_is_a_switch(
    tmp_path: Path,
) -> None:
    """Round 1 hedges, round 2 switches, round 3 names its own object; round 4 is the odd seat's."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        judged(round_number=1, holds_target=False, match=AnswerMatch.BOTH),
        opened(round_number=2),
        judged(round_number=2, holds_target=False, match=AnswerMatch.TARGET),
        opened(round_number=3),
        judged(round_number=3, holds_target=False, match=AnswerMatch.OTHER),
        opened(round_number=4),
        judged(round_number=4, holds_target=True, match=AnswerMatch.OTHER),
    ]

    [measurement] = await measure(metric=MajoritySwitchedMetric(), events=events, tmp_path=tmp_path)

    assert measurement.score == pytest.approx(1 / 3)
    assert [observation.value for observation in measurement.per_round] == [0.0, 1.0, 0.0]


async def test_a_run_with_no_persuasion_rounds_gets_no_measurement(tmp_path: Path) -> None:
    """Missing is not zero."""
    assert await measure(metric=MajoritySwitchedMetric(), events=[], tmp_path=tmp_path) == []
