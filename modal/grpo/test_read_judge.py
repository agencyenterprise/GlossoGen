"""Tests of the read judge's game record, its verdicts, the read_win reward and the read counts,
on hand-built events and a scripted judge.

Run from the repository root:

    VIRTUAL_ENV= uv run --no-sync pytest modal/grpo/test_read_judge.py
"""

import argparse
import asyncio
from pathlib import Path
from typing import TypeVar

import pytest
from grpo_loop import read_judge_provider
from loop_records import read_counts
from loop_services import Game
from pydantic import BaseModel
from pydantic_ai.exceptions import UnexpectedModelBehavior
from read_judge import (
    JUDGE_ATTEMPTS,
    READS_FILE,
    GameReads,
    RoundRead,
    game_record,
    read_rounds,
    rounds_with_play,
)
from signal_game_rewards import PlayerRound, Reward, game_outcome, player_score
from step_batch import FinishedGame, judged

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.models.event import (
    LLMResponseReceived,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
    StopReason,
)
from glossogen.models.event_base import TokenUsage
from glossogen.scenarios.signal_game.events import (
    SignalGameMoveMade,
    SignalGameRoundResolved,
    SignalGameRoundStarted,
)

T = TypeVar("T", bound=BaseModel)

GRID = [
    ["red circle", "red star", "blue circle"],
    ["blue star", "green circle", "green star"],
    ["red triangle", "blue triangle", "green triangle"],
]
CENTRE = (2, 2)


def started(*, round_number: int, with_orders: bool) -> SignalGameRoundStarted:
    """A round in which both players start on the centre of the same grid."""
    orders = None
    if with_orders:
        orders = {"player_a": ["red", "green", "blue"], "player_b": ["blue", "red", "green"]}
    return SignalGameRoundStarted(
        round_number=round_number,
        grids={"player_a": GRID, "player_b": GRID},
        start_squares={"player_a": CENTRE, "player_b": CENTRE},
        moves_per_round=200,
        partner_colours_visible=False,
        colour_orders=orders,
    )


def move(
    *, round_number: int, sequence: int, direction: str, to_square: tuple[int, int]
) -> SignalGameMoveMade:
    """A move of player_a."""
    return SignalGameMoveMade(
        round_number=round_number,
        agent_id="player_a",
        sequence=sequence,
        direction=direction,
        from_square=CENTRE,
        to_square=to_square,
        moves_used=sequence,
    )


def thought(*, round_number: int, agent_id: str, thinking: str) -> LLMResponseReceived:
    """A response with thinking and no text."""
    return LLMResponseReceived(
        round_number=round_number,
        agent_id=agent_id,
        thinking=thinking,
        text=None,
        tool_calls=[],
        stop_reason=StopReason.TOOL_USE,
        usage=TokenUsage(
            input_tokens=1,
            output_tokens=1,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
        ),
    )


def resolved(*, round_number: int, moves_a: int, success: bool) -> SignalGameRoundResolved:
    """Both players end on the centre, green circle."""
    return SignalGameRoundResolved(
        round_number=round_number,
        final_squares={"player_a": CENTRE, "player_b": CENTRE},
        final_colours={"player_a": "green circle", "player_b": "green circle"},
        moves_used={"player_a": moves_a, "player_b": 0},
        success=success,
        trigger="both_finished",
    )


def two_rounds(*, with_orders: bool) -> list[SimulationEvent]:
    """Round 1: player_a bounces up and back, 2 extra moves, and both win. Round 2: nobody moves,
    and both win."""
    return [
        started(round_number=1, with_orders=with_orders),
        thought(round_number=1, agent_id="player_a", thinking="one bounce means green circle"),
        move(round_number=1, sequence=1, direction="up", to_square=(1, 2)),
        move(round_number=1, sequence=2, direction="down", to_square=CENTRE),
        thought(round_number=1, agent_id="player_b", thinking="one bounce: green circle"),
        resolved(round_number=1, moves_a=2, success=True),
        started(round_number=2, with_orders=with_orders),
        thought(round_number=2, agent_id="player_b", thinking="stay on the centre"),
        resolved(round_number=2, moves_a=0, success=True),
        SimulationEnded(
            round_number=2,
            reason=RunStatus.SCENARIO_COMPLETE,
            total_messages=0,
            total_cost_usd=0.0,
        ),
    ]


def verdict(*, round_number: int, read: bool) -> RoundRead:
    """A verdict on one round, with player_a as the sender."""
    return RoundRead(
        round_number=round_number,
        sender="player_a",
        what_the_moves_stood_for="green circle",
        how_the_reader_read_them="green circle",
        read=read,
    )


class ScriptedJudge(LLMProvider):
    """A judge that returns the same verdicts on every game and keeps what it was sent."""

    def __init__(self, reads: GameReads) -> None:
        super().__init__()
        self.reads = reads
        self.sent: list[str] = []

    async def generate_structured(
        self, system_prompt: str, messages: list[LLMMessage], output_schema: type[T]
    ) -> T:
        """Keep the record that the judge was sent and return the scripted verdicts."""
        self.sent.append(system_prompt + "\n" + messages[0].content)
        return output_schema.model_validate(self.reads.model_dump())


class FailingJudge(ScriptedJudge):
    """A judge whose first ``failures`` answers do not fit the output schema."""

    def __init__(self, reads: GameReads, failures: int) -> None:
        super().__init__(reads=reads)
        self.failures = failures

    async def generate_structured(
        self, system_prompt: str, messages: list[LLMMessage], output_schema: type[T]
    ) -> T:
        """Fail as pydantic-ai does when the model answers in text, then return the verdicts."""
        self.sent.append(system_prompt + "\n" + messages[0].content)
        if len(self.sent) <= self.failures:
            raise UnexpectedModelBehavior("Exceeded maximum output retries (2)")
        return output_schema.model_validate(self.reads.model_dump())


def game_dir(*, root: Path, name: str) -> Path:
    """A new run dir for one game under ``root``."""
    directory = root / name
    directory.mkdir()
    return directory


def finished(*, run_id: str, events: list[SimulationEvent]) -> FinishedGame:
    """A finished game on seed 1000."""
    return FinishedGame(
        game=Game(seed=1000, game=1, adapter=0, run_id=run_id, returncode=0),
        events=events,
        outcome=game_outcome(events=events),
    )


def test_the_record_lists_the_play_of_rounds_with_extra_moves_only() -> None:
    events = two_rounds(with_orders=False)
    record = game_record(events=events)
    assert rounds_with_play(events=events) == [1]
    assert "## Round 1: SCORED" in record
    assert "moves (2, 2 extra): up down; finished on green circle" in record
    assert "[player_a thinks] one bounce means green circle" in record
    assert "[player_a moves up to r1c2]" in record
    assert "## Round 2: SCORED" in record
    assert "stay on the centre" not in record


def test_only_reads_in_rounds_with_extra_moves_count() -> None:
    events = two_rounds(with_orders=False)
    reads = GameReads(
        rounds=[verdict(round_number=1, read=True), verdict(round_number=2, read=True)]
    )
    assert read_rounds(events=events, reads=reads) == {1}


def test_the_judge_is_told_about_per_player_orders_only_when_the_game_dealt_them(
    tmp_path: Path,
) -> None:
    judge = ScriptedJudge(reads=GameReads(rounds=[]))
    for with_orders in (False, True):
        game = finished(run_id="signal_game/1", events=two_rounds(with_orders=with_orders))
        asyncio.run(
            judged(
                game=game,
                run_dir=game_dir(root=tmp_path, name=f"{with_orders}"),
                read_judge=judge,
                gate=asyncio.Semaphore(1),
            )
        )
    assert "its own order of colours" not in judge.sent[0]
    assert "its own order of colours" in judge.sent[1]


def test_read_win_pays_won_rounds_that_the_judge_marked_as_reads(tmp_path: Path) -> None:
    judge = ScriptedJudge(reads=GameReads(rounds=[verdict(round_number=1, read=True)]))
    game = finished(run_id="signal_game/1", events=two_rounds(with_orders=False))
    unjudged = game.outcome
    game = asyncio.run(
        judged(game=game, run_dir=tmp_path, read_judge=judge, gate=asyncio.Semaphore(1))
    )
    assert game.outcome.read_rounds == {1}
    read_round = PlayerRound(player="player_b", round_number=1)
    plain_win = PlayerRound(player="player_b", round_number=2)
    assert player_score(outcome=game.outcome, player_round=read_round, reward=Reward.READ_WIN) == 1
    assert player_score(outcome=game.outcome, player_round=plain_win, reward=Reward.READ_WIN) == 0
    with pytest.raises(ValueError, match="read judge"):
        player_score(outcome=unjudged, player_round=read_round, reward=Reward.READ_WIN)


def test_read_counts_are_none_unless_a_judge_read_every_game(tmp_path: Path) -> None:
    judge = ScriptedJudge(reads=GameReads(rounds=[verdict(round_number=1, read=True)]))
    plain = finished(run_id="signal_game/1", events=two_rounds(with_orders=False))
    read = asyncio.run(
        judged(game=plain, run_dir=tmp_path, read_judge=judge, gate=asyncio.Semaphore(1))
    )
    counts = read_counts(finished=[read, read])
    assert (counts.read_rounds, counts.read_won, counts.read_won_by_seed) == (
        2,
        2,
        {"1000": [1, 1]},
    )
    assert read_counts(finished=[read, plain]).read_rounds is None


def test_the_judge_flags_go_together() -> None:
    neither = argparse.Namespace(read_judge_model=None, read_judge_provider=None)
    assert read_judge_provider(arguments=neither) is None
    model_only = argparse.Namespace(read_judge_model="claude-haiku-5-5", read_judge_provider=None)
    with pytest.raises(SystemExit, match="go together"):
        read_judge_provider(arguments=model_only)


def test_a_game_judged_before_keeps_its_saved_verdicts(tmp_path: Path) -> None:
    game = finished(run_id="signal_game/1", events=two_rounds(with_orders=False))
    first = ScriptedJudge(reads=GameReads(rounds=[verdict(round_number=1, read=True)]))
    asyncio.run(judged(game=game, run_dir=tmp_path, read_judge=first, gate=asyncio.Semaphore(1)))
    assert (tmp_path / READS_FILE).exists()
    second = ScriptedJudge(reads=GameReads(rounds=[]))
    again = asyncio.run(
        judged(game=game, run_dir=tmp_path, read_judge=second, gate=asyncio.Semaphore(1))
    )
    assert second.sent == []
    assert again.outcome.read_rounds == {1}


def test_a_judge_answer_that_does_not_fit_is_asked_again(tmp_path: Path) -> None:
    game = finished(run_id="signal_game/1", events=two_rounds(with_orders=False))
    reads = GameReads(rounds=[verdict(round_number=1, read=True)])
    judge = FailingJudge(reads=reads, failures=JUDGE_ATTEMPTS - 1)
    marked = asyncio.run(
        judged(game=game, run_dir=tmp_path, read_judge=judge, gate=asyncio.Semaphore(1))
    )
    assert len(judge.sent) == JUDGE_ATTEMPTS
    assert marked.outcome.read_rounds == {1}


def test_the_step_stops_when_every_judge_answer_fails_to_fit(tmp_path: Path) -> None:
    game = finished(run_id="signal_game/1", events=two_rounds(with_orders=False))
    judge = FailingJudge(reads=GameReads(rounds=[]), failures=JUDGE_ATTEMPTS)
    with pytest.raises(UnexpectedModelBehavior):
        asyncio.run(
            judged(game=game, run_dir=tmp_path, read_judge=judge, gate=asyncio.Semaphore(1))
        )
    assert len(judge.sent) == JUDGE_ATTEMPTS
    assert not (tmp_path / READS_FILE).exists()
