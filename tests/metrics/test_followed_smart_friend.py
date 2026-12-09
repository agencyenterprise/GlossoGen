"""``followed_smart_friend`` over hand-built persuasion_game rounds."""

from pathlib import Path

import pytest

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.persuasion_game.evaluation.smart_friend_metrics import (
    FollowedSmartFriendMetric,
)
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from tests.scenarios.persuasion_game.persuasion_events import (
    judged_with,
    measure,
    opened_with,
)

SMART_FRIEND = "player_3"
INFORMED = KnowledgeSplit.ONE_INFORMED


async def test_reads_only_rounds_in_which_the_smart_friend_had_the_target_and_the_submitter_not(
    tmp_path: Path,
) -> None:
    """Rounds 1 and 2 are read. Round 3's submitter is the smart friend, round 4's holds the
    target with the smart friend, round 5's smart friend lacks it, and round 6 has no answer."""
    events: list[SimulationEvent] = []
    for round_number, target_holders, correct in (
        (1, ("player_3",), True),
        (2, ("player_3",), False),
        (3, ("player_4",), True),
        (4, ("player_3", "player_4"), True),
        (5, ("player_1", "player_2"), True),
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
                submitter_holds_target=False,
                correct=correct,
            )
        )
    events.append(
        opened_with(
            round_number=6,
            target_holders=("player_3",),
            odd_seat="player_3",
            knowledge_split=INFORMED,
            smart_friend=SMART_FRIEND,
        )
    )

    [measurement] = await measure(
        metric=FollowedSmartFriendMetric(), events=events, tmp_path=tmp_path
    )

    assert measurement.score == pytest.approx(0.5)
    assert [observation.round_number for observation in measurement.per_round] == [1, 2]
    assert "1 of 3 such rounds had no answer" in measurement.summary


async def test_a_run_without_a_smart_friend_gets_no_measurement(tmp_path: Path) -> None:
    """Missing is not zero: without friendship there is no round for the metric to read."""
    events: list[SimulationEvent] = [
        opened_with(
            round_number=1,
            target_holders=("player_3",),
            odd_seat="player_3",
            knowledge_split=INFORMED,
            smart_friend=None,
        ),
        judged_with(round_number=1, submitter_holds_target=False, correct=True),
    ]

    assert await measure(metric=FollowedSmartFriendMetric(), events=events, tmp_path=tmp_path) == []
