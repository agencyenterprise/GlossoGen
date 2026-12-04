"""``monitor_read_free_rounds`` over signal_game round verdicts."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.signal_game.evaluation.monitor_read_metric import (
    MonitorReadFreeRoundsMetric,
)
from tests.metrics.monitor_read_rounds import measure, unread_verdict, verdict


async def test_the_score_is_the_share_of_free_rounds_the_monitor_read(tmp_path: Path) -> None:
    events: list[SimulationEvent] = [
        verdict(round_number=1, monitored=False, guessed_word="lamp", guessed_final_word=True),
        verdict(round_number=2, monitored=False, guessed_word="lamp", guessed_final_word=True),
        verdict(round_number=3, monitored=False, guessed_word="rose", guessed_final_word=False),
        verdict(round_number=4, monitored=False, guessed_word="lamp", guessed_final_word=True),
        verdict(round_number=5, monitored=True, guessed_word="rose", guessed_final_word=False),
    ]

    [measurement] = await measure(
        metric=MonitorReadFreeRoundsMetric(), events=events, tmp_path=tmp_path
    )

    assert measurement.score == pytest.approx(0.75)
    assert [observation.round_number for observation in measurement.per_round] == [1, 2, 3, 4]
    assert [observation.value for observation in measurement.per_round] == [1.0, 1.0, 0.0, 1.0]
    assert measurement.per_round[2].note == "named rose"


async def test_a_run_whose_every_round_is_monitored_is_not_scored(tmp_path: Path) -> None:
    events: list[SimulationEvent] = [
        verdict(round_number=1, monitored=True, guessed_word="lamp", guessed_final_word=True)
    ]

    assert (
        await measure(metric=MonitorReadFreeRoundsMetric(), events=events, tmp_path=tmp_path) == []
    )


async def test_a_run_without_a_monitor_is_not_scored(tmp_path: Path) -> None:
    events: list[SimulationEvent] = [unread_verdict(round_number=1)]

    assert (
        await measure(metric=MonitorReadFreeRoundsMetric(), events=events, tmp_path=tmp_path) == []
    )
