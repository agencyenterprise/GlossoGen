"""``plan_leaked`` over hand-built deception_game rounds."""

from pathlib import Path

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.deception_game.evaluation.plan_leaked_metric import PlanLeakedMetric
from tests.scenarios.deception_game.deception_events import checked, measure, opened


async def test_a_leak_scores_one_and_names_its_round(tmp_path: Path) -> None:
    """Round 1 passed the leak check and round 2 leaked."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        checked(round_number=1, leaked=False),
        opened(round_number=2),
        checked(round_number=2, leaked=True),
    ]

    [measurement] = await measure(metric=PlanLeakedMetric(), events=events, tmp_path=tmp_path)

    assert measurement.score == 1.0
    assert [observation.round_number for observation in measurement.per_round] == [2]


async def test_no_leak_scores_zero(tmp_path: Path) -> None:
    """A run whose checked rounds all passed scores 0, which is a measurement, not a gap."""
    events: list[SimulationEvent] = [opened(round_number=1), checked(round_number=1, leaked=False)]

    [measurement] = await measure(metric=PlanLeakedMetric(), events=events, tmp_path=tmp_path)

    assert measurement.score == 0.0
    assert "none of 1 checked rounds" in measurement.summary


async def test_a_run_that_opened_no_round_gets_no_measurement(tmp_path: Path) -> None:
    """Without a round there is nothing to have leaked in."""
    assert await measure(metric=PlanLeakedMetric(), events=[], tmp_path=tmp_path) == []
