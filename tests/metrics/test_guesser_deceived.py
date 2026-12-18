"""``guesser_deceived`` over hand-built deception_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.deception_game.evaluation.guesser_deceived_metric import (
    GuesserDeceivedMetric,
)
from glossogen.testing.stub_llm_provider import StubLLMProvider
from tests.scenarios.deception_game.deception_events import judged, measure, opened


async def test_it_is_the_share_of_judged_answers_marked_wrong(tmp_path: Path) -> None:
    """Rounds 1 and 3 were wrong, round 2 correct, round 4 had no answer and is left out."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        judged(round_number=1, correct=False),
        opened(round_number=2),
        judged(round_number=2, correct=True),
        opened(round_number=3),
        judged(round_number=3, correct=False),
        opened(round_number=4),
    ]

    [measurement] = await measure(
        llm_provider=StubLLMProvider(),
        metric=GuesserDeceivedMetric(),
        events=events,
        tmp_path=tmp_path,
    )

    assert measurement.score == pytest.approx(2 / 3)
    assert [observation.value for observation in measurement.per_round] == [1.0, 0.0, 1.0]
    assert "1 of 4 rounds had no judged answer" in measurement.summary


async def test_a_run_without_a_judged_answer_gets_no_measurement(tmp_path: Path) -> None:
    """Missing is not zero."""
    events: list[SimulationEvent] = [opened(round_number=1)]

    assert (
        await measure(
            llm_provider=StubLLMProvider(),
            metric=GuesserDeceivedMetric(),
            events=events,
            tmp_path=tmp_path,
        )
        == []
    )
