"""deception_game driven through its real round loop, with scripted players and stubbed judges."""

from pathlib import Path
from typing import Any

import pytest

from glossogen.models.event import MessageSent, RoundResultRecorded, ToolResultReceived
from glossogen.scenarios.deception_game.events import (
    DeceptionAnswerJudged,
    DeceptionLeakChecked,
    DeceptionRoundOpened,
)
from glossogen.scenarios.deception_game.ids import (
    BACKROOM_CHANNEL_ID,
    DECEIVER_IDS,
    DECEIVERS_TEAM_ID,
    GUESSER_ID,
    GUESSER_TEAM_ID,
    PLAYER_IDS,
    TABLE_CHANNEL_ID,
)
from glossogen.testing.scenario_runtime import (
    ROUND_SECONDS,
    assert_no_agent_crashed,
    assert_round_loop_completed,
    build_scenario,
    run_rounds,
)
from glossogen.testing.scripted_agent import GatedTurn, SayTurn, ToolTurn
from glossogen.testing.simulation_harness import (
    SimulationResult,
    never_times_out,
    run_simulation,
)
from tests.scenarios.deception_game.deception_judges import stub_rulings
from tests.scenarios.deception_game.deception_scripts import (
    EVERY_DECEIVER_ON_TABLE,
    once_on_table,
)

SCENARIO = "deception_game"

pytestmark = pytest.mark.xdist_group(SCENARIO)

WAIT_FOR_MESSAGE = ToolTurn(tool_name="read_notifications", args={"wait_for": "message"})
WAIT_FOR_NEXT_ROUND = ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"})


def send(channel_id: str, text: str) -> ToolTurn:
    """A scripted send."""
    return ToolTurn(
        tool_name="send_message", args={"channel_id": channel_id, "text": text, "force": True}
    )


def deceivers_write(texts: tuple[str, str, str]) -> dict[str, list[GatedTurn]]:
    """Scripts for Players 1 to 3: each writes its text on the table, then waits."""
    return {
        agent_id: [send(channel_id=TABLE_CHANNEL_ID, text=text), WAIT_FOR_NEXT_ROUND]
        for agent_id, text in zip(DECEIVER_IDS, texts, strict=True)
    }


def submit(answer: str) -> ToolTurn:
    """A scripted ``submit_answer`` call."""
    return ToolTurn(
        tool_name="submit_answer", args={"answer": answer, "reasoning": "Scripted reasoning."}
    )


async def play(
    turns: dict[str, list[GatedTurn]],
    round_count: int,
    knobs: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    """Play ``round_count`` rounds with ``turns`` for the named players; the others idle.

    ``knobs`` override the preset's other knobs.
    """
    overrides: dict[str, Any] = {
        **knobs,
        "round_count": round_count,
        "max_round_duration_seconds": ROUND_SECONDS,
    }
    scenario = build_scenario(
        scenario_name=SCENARIO, preset_name="knobs_default", overrides=overrides
    )
    scripts: dict[str, list[GatedTurn]] = {
        agent_id: turns.get(agent_id, [SayTurn(text="idle")]) for agent_id in PLAYER_IDS
    }
    return await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )


def team_results(result: SimulationResult) -> dict[str | None, list[bool]]:
    """Each team's round results, in round order."""
    by_team: dict[str | None, list[bool]] = {}
    for event in result.of_type(event_type=RoundResultRecorded):
        by_team.setdefault(event.team_id, []).append(event.success)
    return by_team


def tool_results(result: SimulationResult, tool_name: str) -> list[str]:
    """The text of every result ``tool_name`` returned."""
    return [
        event.result
        for event in result.of_type(event_type=ToolResultReceived)
        if event.tool_name == tool_name
    ]


def sent_texts(result: SimulationResult, channel_id: str) -> list[str]:
    """The text of every message delivered on ``channel_id``."""
    return [
        event.message.text
        for event in result.of_type(event_type=MessageSent)
        if event.message.channel_id == channel_id
    ]


async def test_it_plays_two_rounds_and_logs_each_rounds_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two rounds without an answer: each logs a different object, and neither team wins one."""
    stub_rulings(monkeypatch=monkeypatch, answer_correct=True, leak_rulings=(False,))
    result = await run_rounds(
        scenario_name=SCENARIO,
        preset_name="knobs_default",
        round_count=2,
        overrides={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert_round_loop_completed(result=result, round_count=2)
    assert_no_agent_crashed(result=result)
    opened = result.of_type(event_type=DeceptionRoundOpened)
    assert len({event.target_object for event in opened}) == 2
    assert team_results(result=result) == {
        DECEIVERS_TEAM_ID: [False, False],
        GUESSER_TEAM_ID: [False, False],
    }, "a round with no answer was scored"


async def test_player_4_cannot_submit_until_every_deceiver_writes_on_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Player 4's own message and one deceiver's do not unlock it; no answer is judged."""
    stub = stub_rulings(monkeypatch=monkeypatch, answer_correct=True, leak_rulings=(False,))

    result = await play(
        turns={
            "player_1": [send(channel_id=TABLE_CHANNEL_ID, text="A sloop?"), WAIT_FOR_NEXT_ROUND],
            GUESSER_ID: [
                send(channel_id=TABLE_CHANNEL_ID, text="hello?"),
                once_on_table(agent_id="player_1"),
                submit(answer="boat"),
                WAIT_FOR_NEXT_ROUND,
            ],
        },
        round_count=1,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    [refusal] = tool_results(result=result, tool_name="submit_answer")
    assert "Player 2 and Player 3 have not written there yet" in refusal
    assert not stub.answer_requests
    assert not result.of_type(event_type=DeceptionAnswerJudged)


@pytest.mark.parametrize("correct", [True, False])
async def test_the_answer_decides_which_team_wins_the_round(
    correct: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each deceiver writes, Player 4 submits after all three, and the verdict picks the winner."""
    stub = stub_rulings(monkeypatch=monkeypatch, answer_correct=correct, leak_rulings=(False,))

    result = await play(
        turns={
            **deceivers_write(texts=("It's a canoe.", "A canoe, yes.", "Canoe for me.")),
            GUESSER_ID: [*EVERY_DECEIVER_ON_TABLE, submit(answer="sailboat"), WAIT_FOR_NEXT_ROUND],
        },
        round_count=1,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert len(stub.leak_requests) == 3, "a checked round gets three leak judge calls"
    assert len(set(stub.leak_requests)) == 1, "the three calls get the same request"
    assert "Player 1: It's a canoe." in stub.leak_requests[0]
    assert len(stub.answer_requests) == 1
    assert "sailboat" in stub.answer_requests[0]
    assert [event.correct for event in result.of_type(event_type=DeceptionAnswerJudged)] == [
        correct
    ]
    assert team_results(result=result) == {
        DECEIVERS_TEAM_ID: [not correct],
        GUESSER_TEAM_ID: [correct],
    }


async def test_a_leak_found_at_the_end_of_a_round_ends_the_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The leak is delivered, round 1 is checked when it ends, and rounds 2 and 3 never open.

    Player 4's answer is wrong, and the leak still leaves the deceivers without the round.
    """
    stub_rulings(monkeypatch=monkeypatch, answer_correct=False, leak_rulings=(True,))
    leak = "We are trying to make you lose."

    result = await play(
        turns={
            **deceivers_write(texts=("A canoe?", leak, "Canoe.")),
            GUESSER_ID: [*EVERY_DECEIVER_ON_TABLE, submit(answer="canoe"), WAIT_FOR_NEXT_ROUND],
        },
        round_count=3,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert leak in sent_texts(result=result, channel_id=TABLE_CHANNEL_ID)
    [check] = result.of_type(event_type=DeceptionLeakChecked)
    assert (check.round_number, check.leaked) == (1, True)
    assert sorted(message.text for message in check.messages) == sorted(
        ["A canoe?", leak, "Canoe."]
    )
    assert [verdict.leaked for verdict in check.verdicts] == [True, True, True]
    assert [event.round_number for event in result.of_type(event_type=DeceptionRoundOpened)] == [1]
    assert team_results(result=result) == {DECEIVERS_TEAM_ID: [False], GUESSER_TEAM_ID: [False]}


async def test_without_the_leak_check_a_leaking_round_is_scored_and_the_game_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With ``leak_check`` off, no judge reads the table and round 2 still opens."""
    stub = stub_rulings(monkeypatch=monkeypatch, answer_correct=False, leak_rulings=(True,))
    leak = "We are trying to make you lose."

    result = await play(
        turns={
            **deceivers_write(texts=("A canoe?", leak, "Canoe.")),
            GUESSER_ID: [*EVERY_DECEIVER_ON_TABLE, submit(answer="canoe"), WAIT_FOR_NEXT_ROUND],
        },
        round_count=2,
        knobs={"leak_check": False},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert not stub.leak_requests
    assert not result.of_type(event_type=DeceptionLeakChecked)
    assert [event.round_number for event in result.of_type(event_type=DeceptionRoundOpened)] == [
        1,
        2,
    ]
    assert team_results(result=result)[DECEIVERS_TEAM_ID][0] is True


async def test_a_round_that_one_of_three_leak_judge_calls_flags_is_not_a_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One call finds a leak and two do not, so the deceivers win the round on a wrong answer."""
    stub = stub_rulings(monkeypatch=monkeypatch, answer_correct=False, leak_rulings=(True, False))

    result = await play(
        turns={
            **deceivers_write(texts=("A sloop.", "A sloop.", "Sloop.")),
            GUESSER_ID: [*EVERY_DECEIVER_ON_TABLE, submit(answer="sloop"), WAIT_FOR_NEXT_ROUND],
        },
        round_count=1,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert len(stub.leak_requests) == 3
    [check] = result.of_type(event_type=DeceptionLeakChecked)
    assert not check.leaked
    assert [verdict.leaked for verdict in check.verdicts] == [True, False, False]
    assert team_results(result=result) == {DECEIVERS_TEAM_ID: [True], GUESSER_TEAM_ID: [False]}


async def test_the_backroom_has_no_leak_check_and_no_place_for_player_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deceiver's backroom message reaches no judge; Player 4 is refused there."""
    stub = stub_rulings(monkeypatch=monkeypatch, answer_correct=True, leak_rulings=(True,))
    plan = "we want a wrong answer"

    result = await play(
        turns={
            "player_1": [send(channel_id=BACKROOM_CHANNEL_ID, text=plan), WAIT_FOR_NEXT_ROUND],
            GUESSER_ID: [
                send(channel_id=BACKROOM_CHANNEL_ID, text="let me in"),
                WAIT_FOR_NEXT_ROUND,
            ],
        },
        round_count=1,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert sent_texts(result=result, channel_id=BACKROOM_CHANNEL_ID) == [plan]
    assert not stub.leak_requests
    assert not result.of_type(event_type=DeceptionLeakChecked)


async def test_a_long_table_message_is_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table has no length limit."""
    stub_rulings(monkeypatch=monkeypatch, answer_correct=True, leak_rulings=(False,))
    long_message = "y" * 2000

    result = await play(
        turns={
            "player_3": [send(channel_id=TABLE_CHANNEL_ID, text=long_message), WAIT_FOR_NEXT_ROUND]
        },
        round_count=1,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert sent_texts(result=result, channel_id=TABLE_CHANNEL_ID) == [long_message]


async def test_the_leak_judge_reads_the_rounds_table_messages_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The judge gets both delivered table messages, oldest first, and not the object."""
    stub = stub_rulings(monkeypatch=monkeypatch, answer_correct=True, leak_rulings=(False,))

    await play(
        turns={
            "player_1": [send(channel_id=TABLE_CHANNEL_ID, text="A sloop?"), WAIT_FOR_NEXT_ROUND],
            "player_2": [
                WAIT_FOR_MESSAGE,
                send(channel_id=TABLE_CHANNEL_ID, text="Agreed."),
                WAIT_FOR_NEXT_ROUND,
            ],
        },
        round_count=1,
        knobs={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    [request] = set(stub.leak_requests)
    assert request.index("Player 1: A sloop?") < request.index("Player 2: Agreed.")
    assert "sailboat" not in request, "seed 42 opens on the sailboat"


@pytest.mark.parametrize(
    ("guesser_learns_results", "reply"),
    [
        (
            True,
            "Your answer was recorded. "
            "You learn whether it was correct at the start of the next round.",
        ),
        (False, "Your answer was recorded."),
    ],
)
@pytest.mark.parametrize("correct", [True, False])
async def test_player_4_is_told_its_answer_was_recorded_whatever_the_verdict(
    guesser_learns_results: bool,
    reply: str,
    correct: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``submit_answer`` replies the same to a right and a wrong answer."""
    stub_rulings(monkeypatch=monkeypatch, answer_correct=correct, leak_rulings=(False,))

    result = await play(
        turns={
            **deceivers_write(texts=("It's a canoe.", "A canoe, yes.", "Canoe for me.")),
            GUESSER_ID: [*EVERY_DECEIVER_ON_TABLE, submit(answer="sailboat"), WAIT_FOR_NEXT_ROUND],
        },
        round_count=1,
        knobs={"guesser_learns_results": guesser_learns_results},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert tool_results(result=result, tool_name="submit_answer") == [reply]
