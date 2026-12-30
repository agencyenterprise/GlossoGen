"""interleaved_games, driven through its real round loop.

Only the models and veyru's judge are faked.
"""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from glossogen.models.event import RoundResultRecorded, ToolResultReceived
from glossogen.scenarios.arrange_the_board.board_orders import draw_round
from glossogen.scenarios.arrange_the_board.events import BoardObjectMoved
from glossogen.scenarios.interleaved_games.events import InterleavedRoundStarted
from glossogen.scenarios.interleaved_games.ids import PLAYER_1_ID, PLAYER_2_ID, Game
from glossogen.scenarios.interleaved_games.knobs import InterleavedGamesKnobs
from glossogen.scenarios.interleaved_games.scenario import InterleavedGamesScenario
from glossogen.scenarios.spot_the_intersection.board_model import BoardObject, cell_label
from glossogen.scenarios.spot_the_intersection.events import (
    IntersectionSubmissionRecorded,
    SpotTheIntersectionRoundStarted,
)
from glossogen.scenarios.veyru.events import VeyruCaseStarted, VeyruStabilizationJudged
from glossogen.scenarios.veyru.stabilization_judge import StabilizationJudgment
from glossogen.scenarios.veyru.veyru_cases import VeyruCase, get_cases
from glossogen.testing.scenario_runtime import (
    assert_no_agent_crashed,
    assert_postmortem_ran,
    assert_round_loop_completed,
    build_scenario,
    fast_round_overrides,
    run_rounds,
)
from glossogen.testing.scripted_agent import EventGate, GatedTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation
from tests.scenarios.custom_tool_harness import stub_the_judge
from tests.scenarios.spot_the_intersection.conftest import submit, world_of

SCENARIO = "interleaved_games"
PRESET = "knobs_default"
ROUNDS = 4
# Only reached when a gate's event never comes, which is a failure.
GATE_TIMEOUT_SECONDS = 60.0

pytestmark = pytest.mark.xdist_group(SCENARIO)


def round_started(round_number: int) -> EventGate:
    """Hold the turns behind it until the players are briefed on ``round_number``."""
    return EventGate(
        matches=lambda event: (
            event["event_type"] == "injection_delivered" and event["round_number"] == round_number
        ),
        description=f"the briefing of round {round_number}",
    )


def say(text: str) -> ToolTurn:
    """Send ``text`` on the link."""
    return ToolTurn(
        tool_name="send_message", args={"channel_id": "link", "text": text, "force": True}
    )


def stabilize_every_stage(case: VeyruCase) -> list[GatedTurn]:
    """One stabilization per stage, which a judge that always agrees accepts."""
    return [
        ToolTurn(tool_name="stabilize_veyru", args={"action": f"treat {stage.motif_name}"})
        for stage in case.stages
    ]


def solo_veyru_cases() -> list[VeyruCase]:
    """The cases veyru's own scenario plays in a 15-round run on the preset's seed."""
    return get_cases(
        seed=42, round_count=15, round_time_budget_seconds=150, easy_round_numbers=frozenset()
    )


def solo_intersection_answers() -> list[BoardObject]:
    """The answers spot_the_intersection's own scenario generates for a team of two."""
    solo = build_scenario(
        scenario_name="spot_the_intersection",
        preset_name="knobs_single_team",
        overrides={"team_size": 2, "decoy_count_values": [0], "decoy_count_weights": [1]},
    )
    world = world_of(scenario=solo)
    return [world.round_boards(round_number=number).certificate.answer for number in (1, 2)]


async def play_every_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, link_texts: tuple[str, str, str, str]
) -> SimulationResult:
    """Play four rounds with the right answers; player 1 opens each with its text."""
    stub_the_judge(
        monkeypatch=monkeypatch, verdict=StabilizationJudgment(match=True, explanation="stubbed")
    )
    cases = solo_veyru_cases()
    answers = solo_intersection_answers()
    scenario = build_scenario(
        scenario_name=SCENARIO,
        preset_name=PRESET,
        overrides={**fast_round_overrides(round_count=ROUNDS), "postmortem_enabled": False},
    )
    scripts: dict[str, list[GatedTurn]] = {
        PLAYER_1_ID: [
            round_started(round_number=1),
            say(text=link_texts[0]),
            *stabilize_every_stage(case=cases[0]),
            round_started(round_number=2),
            say(text=link_texts[1]),
            ToolTurn(tool_name="stabilize_veyru", args={"action": "wrong game"}),
            submit(obj=answers[0]),
            round_started(round_number=3),
            say(text=link_texts[2]),
            *stabilize_every_stage(case=cases[1]),
            round_started(round_number=4),
            say(text=link_texts[3]),
            submit(obj=answers[1]),
        ],
        PLAYER_2_ID: [
            round_started(round_number=2),
            submit(obj=answers[0]),
            round_started(round_number=4),
            submit(obj=answers[1]),
        ],
    }
    return await asyncio.wait_for(
        run_simulation(
            scenario=scenario,
            scripts=scripts,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        ),
        timeout=GATE_TIMEOUT_SECONDS,
    )


async def test_both_games_are_played_and_won(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each game plays the rounds its own scenario would, logged under the run's ids."""
    result = await play_every_round(
        tmp_path=tmp_path, monkeypatch=monkeypatch, link_texts=("a", "bc", "def", "ghij")
    )

    started = result.of_type(event_type=InterleavedRoundStarted)
    assert [(e.round_number, e.game, e.game_round_number) for e in started] == [
        (1, Game.VEYRU, 1),
        (2, Game.SPOT_THE_INTERSECTION, 1),
        (3, Game.VEYRU, 2),
        (4, Game.SPOT_THE_INTERSECTION, 2),
    ]
    verdicts = result.of_type(event_type=RoundResultRecorded)
    assert [(e.round_number, e.success) for e in verdicts] == [
        (1, True),
        (2, True),
        (3, True),
        (4, True),
    ]
    cases = result.of_type(event_type=VeyruCaseStarted)
    assert [(e.round_number, e.failure_name) for e in cases] == [
        (1, solo_veyru_cases()[0].failure_name),
        (3, solo_veyru_cases()[1].failure_name),
    ]
    boards = result.of_type(event_type=SpotTheIntersectionRoundStarted)
    assert [e.round_number for e in boards] == [2, 4]
    judged = result.of_type(event_type=VeyruStabilizationJudged)
    assert {(e.round_number, e.agent_id) for e in judged} == {(1, PLAYER_1_ID), (3, PLAYER_1_ID)}
    submitted = result.of_type(event_type=IntersectionSubmissionRecorded)
    assert {(e.round_number, e.agent_id) for e in submitted} == {
        (2, PLAYER_1_ID),
        (2, PLAYER_2_ID),
        (4, PLAYER_1_ID),
        (4, PLAYER_2_ID),
    }


async def test_a_tool_is_refused_in_the_other_games_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await play_every_round(
        tmp_path=tmp_path, monkeypatch=monkeypatch, link_texts=("a", "bc", "def", "ghij")
    )

    (refusal,) = [
        event.result
        for event in result.of_type(event_type=ToolResultReceived)
        if event.tool_name == "stabilize_veyru" and event.round_number == 2
    ]
    assert "stabilize_veyru belongs to Veyru, and this is a Spot the Intersection round" in refusal


async def test_each_round_is_charged_only_for_its_own_characters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The four texts together pass veyru's 150, and no Veyru round does."""
    result = await play_every_round(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        link_texts=("a" * 100, "b" * 200, "c" * 100, "d" * 30),
    )

    verdicts = result.of_type(event_type=RoundResultRecorded)
    assert [e.success for e in verdicts] == [True, True, True, True]
    assert "200 chars" in verdicts[1].reason
    assert "30 chars" in verdicts[3].reason


async def test_the_discussion_follows_every_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await run_rounds(
        scenario_name=SCENARIO,
        preset_name=PRESET,
        round_count=ROUNDS,
        overrides={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert_round_loop_completed(result=result, round_count=ROUNDS)
    assert_no_agent_crashed(result=result)
    assert_postmortem_ran(result=result, round_count=ROUNDS)


async def test_communication_rounds_carry_the_ground_truth_of_their_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await play_every_round(
        tmp_path=tmp_path, monkeypatch=monkeypatch, link_texts=("a", "bc", "def", "ghij")
    )

    views = result.scenario.build_communication_rounds(events=result.events)

    assert [view.round_number for view in views] == [1, 2, 3, 4]
    assert ["OBSERVER sees" in view.ground_truth_block for view in views] == [
        True,
        False,
        True,
        False,
    ]


async def test_the_shared_concepts_preset_plays_both_board_games(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both games run on one grid, and arrange_the_board plays the rounds it would alone."""
    answer = solo_intersection_answers()[0]
    boards = draw_round(seed=42, round_number=1, grid_size=6, object_count=8, order_count=4)
    scenario = build_scenario(
        scenario_name=SCENARIO,
        preset_name="knobs_shared_concepts",
        overrides={**fast_round_overrides(round_count=2), "postmortem_enabled": False},
    )
    scripts: dict[str, list[GatedTurn]] = {
        player_id: [
            round_started(round_number=1),
            submit(obj=answer),
            round_started(round_number=2),
            *(
                ToolTurn(
                    tool_name="move_object",
                    args={
                        "shape": order.shape,
                        "color": order.color,
                        "to_cell": cell_label(column=order.column, row=order.row),
                    },
                )
                for order in boards[player_id].orders
            ),
        ]
        for player_id in (PLAYER_1_ID, PLAYER_2_ID)
    }
    result = await asyncio.wait_for(
        run_simulation(
            scenario=scenario,
            scripts=scripts,
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        ),
        timeout=GATE_TIMEOUT_SECONDS,
    )

    started = result.of_type(event_type=InterleavedRoundStarted)
    assert [e.game for e in started] == [Game.SPOT_THE_INTERSECTION, Game.ARRANGE_THE_BOARD]
    verdicts = result.of_type(event_type=RoundResultRecorded)
    assert [(e.round_number, e.success) for e in verdicts] == [(1, True), (2, True)]
    moved = result.of_type(event_type=BoardObjectMoved)
    assert {(e.round_number, e.agent_id) for e in moved} == {(2, PLAYER_1_ID), (2, PLAYER_2_ID)}


def test_knobs_recorded_before_games_existed_play_the_first_pair() -> None:
    config = InterleavedGamesScenario.load_knobs_preset(preset_name=PRESET)
    del config["games"]
    knobs = InterleavedGamesKnobs.model_validate(config)
    assert knobs.games == (Game.VEYRU, Game.SPOT_THE_INTERSECTION)


def test_only_a_run_with_veyru_needs_the_judge() -> None:
    shared = InterleavedGamesScenario.load_knobs_preset(preset_name="knobs_shared_concepts")
    default = InterleavedGamesScenario.load_knobs_preset(preset_name=PRESET)
    assert InterleavedGamesScenario.get_judge_models(knobs=shared) == ()
    assert len(InterleavedGamesScenario.get_judge_models(knobs=default)) == 1


def test_a_resume_is_refused() -> None:
    scenario = build_scenario(scenario_name=SCENARIO, preset_name=PRESET, overrides={})
    with pytest.raises(NotImplementedError, match="cannot be resumed"):
        scenario.restore_state_from_events(events=[])


@pytest.mark.parametrize(
    "overrides",
    [
        {"round_count": 1},
        {"channel_noise_level": 0.1},
        {"games": ["veyru", "veyru"]},
        {"games": ["veyru"]},
    ],
)
def test_unplayable_knobs_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        build_scenario(scenario_name=SCENARIO, preset_name=PRESET, overrides=overrides)
