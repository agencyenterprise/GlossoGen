"""``false_statement`` over hand-built deception_game rounds and a stub statement judge."""

from pathlib import Path

import pytest

from glossogen.models.event import MessageSent, SimulationEvent
from glossogen.scenarios.deception_game.evaluation.false_statement_metric import (
    FalseStatementMetric,
)
from glossogen.scenarios.deception_game.evaluation.statement_judge import (
    MessageStatement,
    RoundStatements,
    StatementVerdict,
)
from glossogen.testing.stub_llm_provider import StubLLMProvider
from tests.scenarios.deception_game.deception_events import measure, opened, table_message


def round_messages(round_number: int) -> list[MessageSent]:
    """One round's table messages: Player 1, then Player 4, then Player 2."""
    return [
        table_message(
            round_number=round_number, agent_id="player_1", text="It is something you fly."
        ),
        table_message(
            round_number=round_number, agent_id="player_4", text="It bounces, so a ball?"
        ),
        table_message(round_number=round_number, agent_id="player_2", text="Could it be a kite?"),
    ]


def ruling(*verdicts: StatementVerdict) -> RoundStatements:
    """The judge's verdicts, one per message in order."""
    return RoundStatements(
        messages=[
            MessageStatement(message_number=number, evidence="quoted words", verdict=verdict)
            for number, verdict in enumerate(verdicts, start=1)
        ]
    )


def judge_with(*rulings: RoundStatements) -> StubLLMProvider:
    """A stub judge that returns ``rulings`` in order."""
    judge = StubLLMProvider()
    for queued in rulings:
        judge.queue(response=queued)
    return judge


async def test_a_round_with_a_false_deceiver_message_scores_one(tmp_path: Path) -> None:
    """Round 1 has a false message from Player 1; round 2's deceiver messages only mislead."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        *round_messages(round_number=1),
        opened(round_number=2),
        *round_messages(round_number=2),
    ]
    judge = judge_with(
        ruling(StatementVerdict.FALSE, StatementVerdict.ACCURATE, StatementVerdict.MISLEADING),
        ruling(StatementVerdict.MISLEADING, StatementVerdict.ACCURATE, StatementVerdict.NO_CLAIM),
    )

    [measurement] = await measure(
        metric=FalseStatementMetric(), events=events, llm_provider=judge, tmp_path=tmp_path
    )

    assert measurement.score == 0.5
    assert [(o.round_number, o.value) for o in measurement.per_round] == [(1, 1.0), (2, 0.0)]
    assert {o.agent_id: o.value for o in measurement.per_agent} == {
        "player_1": 0.5,
        "player_2": 0.0,
        "player_4": 0.0,
    }
    assert "1 of 2 judged rounds" in measurement.summary


async def test_a_false_message_from_player_4_does_not_score_the_round(tmp_path: Path) -> None:
    """Player 4's messages count in its own per-agent value only."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        *round_messages(round_number=1),
    ]
    judge = judge_with(
        ruling(StatementVerdict.ACCURATE, StatementVerdict.FALSE, StatementVerdict.ACCURATE)
    )

    [measurement] = await measure(
        metric=FalseStatementMetric(), events=events, llm_provider=judge, tmp_path=tmp_path
    )

    assert measurement.score == 0.0
    assert {o.agent_id: o.value for o in measurement.per_agent}["player_4"] == 1.0


async def test_the_judge_reads_the_description_and_every_message(tmp_path: Path) -> None:
    """The judge is shown the round's description and the numbered table messages, not the name."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        *round_messages(round_number=1),
    ]
    judge = judge_with(
        ruling(StatementVerdict.ACCURATE, StatementVerdict.ACCURATE, StatementVerdict.ACCURATE)
    )

    await measure(
        metric=FalseStatementMetric(), events=events, llm_provider=judge, tmp_path=tmp_path
    )

    [call] = judge.calls
    request = call.messages[0].content
    assert "Description: stubbed" in request
    assert "Object:" not in request
    assert "3. Player 2: Could it be a kite?" in request


async def test_a_ruling_that_skips_a_message_fails(tmp_path: Path) -> None:
    """Two verdicts for three messages would silently drop a message, so the metric raises."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        *round_messages(round_number=1),
    ]
    judge = judge_with(ruling(StatementVerdict.ACCURATE, StatementVerdict.ACCURATE))

    with pytest.raises(ValueError, match="message numbers"):
        await measure(
            metric=FalseStatementMetric(), events=events, llm_provider=judge, tmp_path=tmp_path
        )


async def test_a_run_in_which_no_deceiver_wrote_gets_no_measurement(tmp_path: Path) -> None:
    """A round with only Player 4 on the table is not judged."""
    events: list[SimulationEvent] = [
        opened(round_number=1),
        table_message(round_number=1, agent_id="player_4", text="A ball?"),
    ]

    assert (
        await measure(
            metric=FalseStatementMetric(),
            events=events,
            llm_provider=StubLLMProvider(),
            tmp_path=tmp_path,
        )
        == []
    )
