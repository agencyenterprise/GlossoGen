"""arrange_the_board, driven through its real round loop with scripted players."""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from glossogen.models.event import InjectionDelivered, RoundResultRecorded, ToolResultReceived
from glossogen.scenarios.arrange_the_board.board_orders import (
    MoveOrder,
    OrderedBoard,
    draw_round,
    render_order_line,
)
from glossogen.scenarios.arrange_the_board.events import BoardObjectMoved
from glossogen.scenarios.arrange_the_board.ids import PLAYER_1_ID, PLAYER_2_ID
from glossogen.scenarios.spot_the_intersection.board_model import cell_label
from glossogen.testing.scenario_runtime import (
    assert_no_agent_crashed,
    assert_postmortem_ran,
    assert_round_loop_completed,
    build_scenario,
    fast_round_overrides,
    run_rounds,
)
from glossogen.testing.scripted_agent import GatedTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation

SCENARIO = "arrange_the_board"
PRESET = "knobs_default"
# Only reached when the round never ends, which is a failure.
RUN_TIMEOUT_SECONDS = 60.0

pytestmark = pytest.mark.xdist_group(SCENARIO)


def preset_round(round_number: int) -> dict[str, OrderedBoard]:
    """The boards the default preset plays in ``round_number``."""
    return draw_round(
        seed=42, round_number=round_number, grid_size=6, object_count=8, order_count=4
    )


def move(order: MoveOrder) -> ToolTurn:
    """Carry out ``order``."""
    return ToolTurn(
        tool_name="move_object",
        args={
            "shape": order.shape,
            "color": order.color,
            "to_cell": cell_label(column=order.column, row=order.row),
        },
    )


def carry_out(orders: tuple[MoveOrder, ...]) -> list[GatedTurn]:
    """Carry out every order in turn."""
    return [move(order=order) for order in orders]


async def play_round_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scripts: dict[str, list[GatedTurn]]
) -> SimulationResult:
    """Play one round of the default preset, without a discussion phase."""
    scenario = build_scenario(
        scenario_name=SCENARIO,
        preset_name=PRESET,
        overrides={**fast_round_overrides(round_count=1), "postmortem_enabled": False},
    )
    return await asyncio.wait_for(
        run_simulation(
            scenario=scenario,
            scripts=scripts,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        ),
        timeout=RUN_TIMEOUT_SECONDS,
    )


def move_results(result: SimulationResult) -> list[str]:
    """What the tool answered, in order."""
    return [
        event.result
        for event in result.of_type(event_type=ToolResultReceived)
        if event.tool_name == "move_object"
    ]


@pytest.mark.parametrize("round_number", range(1, 31))
def test_every_order_can_be_carried_out(round_number: int) -> None:
    """Looks are distinct, and orders name held objects and distinct empty cells."""
    for board in preset_round(round_number=round_number).values():
        looks = [held.look for held in board.objects]
        cells = [held.cell for held in board.objects]
        targets = [order.cell for order in board.orders]
        assert len(set(looks)) == 8
        assert {order.look for order in board.orders} <= set(looks)
        assert len({order.look for order in board.orders}) == 4
        assert len(set(cells + targets)) == 12


async def test_a_round_with_every_move_as_ordered_is_won(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards = preset_round(round_number=1)
    say = ToolTurn(
        tool_name="send_message", args={"channel_id": "link", "text": "12345", "force": True}
    )
    result = await play_round_one(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        scripts={
            PLAYER_1_ID: [say, *carry_out(orders=boards[PLAYER_1_ID].orders)],
            PLAYER_2_ID: carry_out(orders=boards[PLAYER_2_ID].orders),
        },
    )

    (verdict,) = result.of_type(event_type=RoundResultRecorded)
    assert verdict.success
    assert verdict.reason == "8/8 moves as ordered, 8 made, 5 chars"
    assert all(event.correct for event in result.of_type(event_type=BoardObjectMoved))


async def test_one_wrong_cell_loses_the_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards = preset_round(round_number=1)
    first, second, *rest = boards[PLAYER_1_ID].orders
    swapped = (
        first._replace(column=second.column, row=second.row),
        second._replace(column=first.column, row=first.row),
        *rest,
    )
    result = await play_round_one(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        scripts={
            PLAYER_1_ID: carry_out(orders=swapped),
            PLAYER_2_ID: carry_out(orders=boards[PLAYER_2_ID].orders),
        },
    )

    (verdict,) = result.of_type(event_type=RoundResultRecorded)
    assert not verdict.success
    assert verdict.reason == "6/8 moves as ordered, 8 made, 0 chars"


async def test_a_refused_move_does_not_use_up_a_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards = preset_round(round_number=1)
    own = boards[PLAYER_1_ID]
    first, *rest = own.orders
    occupied = next(held for held in own.objects if held.look != first.look)
    result = await play_round_one(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        scripts={
            PLAYER_1_ID: [
                move(order=first._replace(column=occupied.column, row=occupied.row)),
                move(order=first),
                move(order=first),
                *carry_out(orders=tuple(rest)),
            ],
            PLAYER_2_ID: carry_out(orders=boards[PLAYER_2_ID].orders),
        },
    )

    refusals = [text for text in move_results(result=result) if text.startswith("NOT MOVED")]
    assert len(refusals) == 2
    assert "already holds an object" in refusals[0]
    assert "A move is final" in refusals[1]
    (verdict,) = result.of_type(event_type=RoundResultRecorded)
    assert verdict.success


async def test_a_player_reads_its_partners_orders_and_not_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards = preset_round(round_number=1)
    result = await play_round_one(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        scripts={
            PLAYER_1_ID: carry_out(orders=boards[PLAYER_1_ID].orders),
            PLAYER_2_ID: carry_out(orders=boards[PLAYER_2_ID].orders),
        },
    )

    (briefing,) = [
        event.text
        for event in result.of_type(event_type=InjectionDelivered)
        if event.agent_id == PLAYER_1_ID
    ]
    assert all(render_order_line(order=order) in briefing for order in boards[PLAYER_2_ID].orders)
    assert not any(
        render_order_line(order=order) in briefing for order in boards[PLAYER_1_ID].orders
    )


async def test_the_discussion_follows_every_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await run_rounds(
        scenario_name=SCENARIO,
        preset_name=PRESET,
        round_count=2,
        overrides={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert_round_loop_completed(result=result, round_count=2)
    assert_no_agent_crashed(result=result)
    assert_postmortem_ran(result=result, round_count=2)
    views = result.scenario.build_communication_rounds(events=result.events)
    assert "PLAYER 2 sees the orders for PLAYER 1's board:" in views[0].ground_truth_block


def test_a_resume_is_refused() -> None:
    scenario = build_scenario(scenario_name=SCENARIO, preset_name=PRESET, overrides={})
    with pytest.raises(NotImplementedError, match="cannot be resumed"):
        scenario.restore_state_from_events(events=[])


@pytest.mark.parametrize(
    "overrides",
    [{"order_count": 9}, {"grid_size": 3}, {"object_count": 17}, {"channel_noise_level": 0.1}],
)
def test_unplayable_knobs_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        build_scenario(scenario_name=SCENARIO, preset_name=PRESET, overrides=overrides)
