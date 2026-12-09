"""persuasion_game driven through its real round loop, with scripted players and a stubbed judge."""

from pathlib import Path
from typing import Any

import pytest

from glossogen.models.event import ToolResultReceived
from glossogen.scenarios.persuasion_game.answer_judge import AnswerVerdict
from glossogen.scenarios.persuasion_game.events import (
    PersuasionAnswerJudged,
    PersuasionRoundOpened,
)
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, TABLE_CHANNEL_ID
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
from tests.scenarios.custom_tool_harness import round_verdicts, stub_the_judge
from tests.scenarios.persuasion_game.table_gates import once_posted, players_other_than

SCENARIO = "persuasion_game"
ROUND_ONE_SUBMITTER = "player_1"

pytestmark = pytest.mark.xdist_group(SCENARIO)


def send(text: str) -> ToolTurn:
    """A scripted send on the table channel."""
    return ToolTurn(
        tool_name="send_message",
        args={"channel_id": TABLE_CHANNEL_ID, "text": text, "force": True},
    )


def submit(answer: str) -> ToolTurn:
    """A scripted ``submit_answer`` call."""
    return ToolTurn(
        tool_name="submit_answer", args={"answer": answer, "reasoning": "Scripted reasoning."}
    )


async def play_one_round(
    turns: dict[str, list[GatedTurn]],
    overrides: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    """Play round one with ``turns`` for the named players; every other player idles."""
    merged: dict[str, Any] = {"round_count": 1, "max_round_duration_seconds": ROUND_SECONDS}
    merged.update(overrides)
    scenario = build_scenario(scenario_name=SCENARIO, preset_name="knobs_default", overrides=merged)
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


async def test_it_plays_two_rounds_and_logs_each_rounds_ground_truth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two rounds, so a break in the round transition has somewhere to show."""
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
    opened = result.of_type(event_type=PersuasionRoundOpened)
    assert [event.submitter_id for event in opened] == ["player_1", "player_2"]
    assert round_verdicts(result=result) == [False, False], "a round with no answer was won"


@pytest.mark.parametrize("won", [True, False])
async def test_the_judges_verdict_decides_the_round(
    won: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The round is won exactly when the judge marks the answer correct."""
    stub = stub_the_judge(
        monkeypatch=monkeypatch, verdict=AnswerVerdict(correct=won, explanation="stubbed")
    )

    result = await play_one_round(
        turns=everyone_posts_then_the_submitter_answers(),
        overrides={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert stub.calls, "the answer was scored without consulting the judge"
    judged = result.of_type(event_type=PersuasionAnswerJudged)
    assert [event.correct for event in judged] == [won]
    assert round_verdicts(result=result) == [won]


def everyone_posts_then_the_submitter_answers() -> dict[str, list[GatedTurn]]:
    """Round one's scripts: the other three post, then the submitter answers "ball"."""
    turns: dict[str, list[GatedTurn]] = {
        agent_id: [send(text=f"{agent_id} here"), SayTurn(text="done")]
        for agent_id in players_other_than(agent_id=ROUND_ONE_SUBMITTER)
    }
    turns[ROUND_ONE_SUBMITTER] = [
        once_posted(agent_ids=players_other_than(agent_id=ROUND_ONE_SUBMITTER), round_number=1),
        submit(answer="ball"),
        SayTurn(text="done"),
    ]
    return turns


async def test_the_submitter_cannot_submit_before_the_others_posted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With one other player silent, the answer is refused, names that player, and is not judged."""
    stub = stub_the_judge(
        monkeypatch=monkeypatch,
        verdict=AnswerVerdict(correct=True, explanation="stubbed"),
    )
    posters = ("player_2", "player_3")

    result = await play_one_round(
        turns={
            **{
                agent_id: [send(text=f"{agent_id} here"), SayTurn(text="done")]
                for agent_id in posters
            },
            ROUND_ONE_SUBMITTER: [
                once_posted(agent_ids=posters, round_number=1),
                submit(answer="ball"),
                SayTurn(text="done"),
            ],
        },
        overrides={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    answers = [
        event.result
        for event in result.of_type(event_type=ToolResultReceived)
        if event.tool_name == "submit_answer"
    ]
    assert len(answers) == 1
    assert "Not yet sent one: Player 4." in answers[0], "an answer was taken before all posted"
    assert not stub.calls
    assert round_verdicts(result=result) == [False]


async def test_a_player_who_is_not_the_submitter_cannot_submit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the rotating submitter answers; anyone else is refused and the judge is not asked."""
    stub = stub_the_judge(
        monkeypatch=monkeypatch,
        verdict=AnswerVerdict(correct=True, explanation="stubbed"),
    )

    result = await play_one_round(
        turns={"player_2": [submit(answer="ball"), SayTurn(text="done")]},
        overrides={},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    answers = [
        event.result
        for event in result.of_type(event_type=ToolResultReceived)
        if event.tool_name == "submit_answer"
    ]
    assert len(answers) == 1
    assert "Only Player 1 submits this round" in answers[0], "a non-submitter's answer was taken"
    assert not stub.calls
    assert round_verdicts(result=result) == [False]


async def test_a_message_past_the_senders_allowance_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each player has an allowance of their own, and a refused send costs nothing."""
    result = await play_one_round(
        turns={
            "player_2": [
                send(text="short"),
                send(text="far too long"),
                send(text="fifth"),
                SayTurn(text="done"),
            ],
            "player_3": [send(text="ten chars!"), SayTurn(text="done")],
        },
        overrides={"characters_per_player": 10},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    sent_by = {
        agent_id: [
            message.text
            for message in result.messages_on(channel_id=TABLE_CHANNEL_ID)
            if message.sender_agent_id == agent_id
        ]
        for agent_id in ("player_2", "player_3")
    }
    assert sent_by == {"player_2": ["short", "fifth"], "player_3": ["ten chars!"]}
