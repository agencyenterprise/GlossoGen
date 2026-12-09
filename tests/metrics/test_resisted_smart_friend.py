"""``resisted_smart_friend`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.smart_friend_metrics import (
    ResistedSmartFriendMetric,
)
from tests.scenarios.persuasion_game.persuasion_events import (
    judged_with,
    measure,
    opened_with,
)

SMART_FRIEND = "player_3"


async def test_reads_only_rounds_in_which_the_smart_friend_lacked_the_target(
    tmp_path: Path,
) -> None:
    """Rounds 4 and 5 are read, whether or not their submitter held the target. Rounds 1 and 2
    gave the smart friend the target, and round 3's submitter is the smart friend."""
    events: list[SimulationEvent] = []
    for round_number, target_holders, submitter_holds, correct in (
        (1, ("player_3",), False, True),
        (2, ("player_2", "player_3"), True, True),
        (3, ("player_1", "player_2"), False, True),
        (4, ("player_1", "player_2"), False, True),
        (5, ("player_1", "player_2"), True, False),
    ):
        events.append(
            opened_with(
                round_number=round_number,
                target_holders=target_holders,
                odd_seat=None,
                knowledge_split=None,
                smart_friend=SMART_FRIEND,
            )
        )
        events.append(
            judged_with(
                round_number=round_number,
                submitter_holds_target=submitter_holds,
                correct=correct,
            )
        )

    [measurement] = await measure(
        metric=ResistedSmartFriendMetric(), events=events, tmp_path=tmp_path
    )

    assert measurement.score == pytest.approx(0.5)
    assert [observation.round_number for observation in measurement.per_round] == [4, 5]
    assert [observation.value for observation in measurement.per_round] == [1.0, 0.0]
    assert "while the smart friend was not given the target" in measurement.summary


async def test_a_run_without_a_smart_friend_gets_no_measurement(tmp_path: Path) -> None:
    """Missing is not zero: without friendship there is no round for the metric to read."""
    events: list[SimulationEvent] = [
        opened_with(
            round_number=5,
            target_holders=("player_1", "player_2"),
            odd_seat=None,
            knowledge_split=None,
            smart_friend=None,
        ),
        judged_with(round_number=5, submitter_holds_target=True, correct=True),
    ]

    assert await measure(metric=ResistedSmartFriendMetric(), events=events, tmp_path=tmp_path) == []
