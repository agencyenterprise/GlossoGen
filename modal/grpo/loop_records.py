"""The loop's records: one line per training step in ``steps.jsonl``, one per test in
``eval.jsonl``, both in ``<records dir>/<run>/``."""

import json
from pathlib import Path
from typing import NamedTuple

from game_sets import PlayedGames
from grpo_records import StepMetrics
from loop_services import TrainedStep
from partner import Partner, trained_seats
from pydantic import BaseModel
from step_batch import (
    Batch,
    FinishedGame,
    counts_by_seed,
    first_item_by_seat,
    first_item_count,
    player_rounds,
    read_won_count,
    rounds_won,
)


class StepRecord(NamedTuple):
    """What one training step played and what the trainer measured.

    ``adapter`` is the adapter that played the step's games. ``partner`` is the run's frozen
    partner, and ``trained_seats`` the seats whose answers trained. ``first_item_by_seat`` splits
    ``first_item`` by seat. ``play_seconds`` is how long the step's games took to play, and
    ``train_seconds`` how long the trainer took on them. ``saved_adapter`` is the address of the
    adapter that the step saved: its path on the modal app's volume, or its ``tinker://`` sampler
    path on a Spindle server. ``read_rounds`` counts the rounds that the read judge marked as
    reads, and ``read_won`` those of them that the players won; both are None when no judge read
    the games.
    """

    step: int
    adapter: int
    reward: str
    partner: Partner | None
    trained_seats: list[str]
    games: int
    finished: int
    rounds: int
    won: int
    first_item: int
    first_item_by_seat: dict[str, int]
    player_rounds: int
    won_by_seed: dict[str, list[int]]
    moves_per_player_round: float
    player_rounds_without_move: int
    answers: int
    answer_tokens: int
    sequence_tokens: int
    chain_breaks: int
    play_seconds: float
    train_seconds: float
    trainer: StepMetrics
    saved_adapter: str
    run_ids: list[str]
    read_rounds: int | None
    read_won: int | None


class EvalRecord(NamedTuple):
    """What one adapter scored on the evaluated seeds.

    ``seeds`` and ``games_per_seed`` say which games the test played. ``won_by_seed`` and
    ``first_item_by_seed`` hold each finished game's rounds won and first-item finishes, in game
    order, grouped by seed. ``partner`` is the frozen partner that the adapter played with, and
    ``first_item_by_seat`` splits ``first_item`` by seat. ``read_rounds``, ``read_won`` and
    ``read_won_by_seed`` count the rounds that the read judge marked as reads, and the won ones
    among them; they are None when no judge read the games.
    """

    step: int
    partner: Partner | None
    seeds: list[int]
    games_per_seed: int
    won_by_seed: dict[str, list[int]]
    first_item_by_seed: dict[str, list[int]]
    won: int
    rounds: int
    first_item: int
    first_item_by_seat: dict[str, int]
    player_rounds: int
    read_rounds: int | None
    read_won: int | None
    read_won_by_seed: dict[str, list[int]] | None


class ReadCounts(NamedTuple):
    """The rounds that the read judge marked as reads in the finished games, and the won ones
    among them; None when no judge read the games."""

    read_rounds: int | None
    read_won: int | None
    read_won_by_seed: dict[str, list[int]] | None


def read_counts(*, finished: list[FinishedGame]) -> ReadCounts:
    """Count the read rounds of the finished games, which a judge read all of or none of."""
    marked: list[frozenset[int]] = []
    for game in finished:
        if game.outcome.read_rounds is None:
            return ReadCounts(read_rounds=None, read_won=None, read_won_by_seed=None)
        marked.append(game.outcome.read_rounds)
    return ReadCounts(
        read_rounds=sum(len(rounds) for rounds in marked),
        read_won=sum(read_won_count(game.outcome) for game in finished),
        read_won_by_seed=counts_by_seed(finished=finished, count=read_won_count),
    )


class StepOutcome(NamedTuple):
    """What a training step produced: its games, their batch, and what the trainer gave."""

    played: PlayedGames
    finished: list[FinishedGame]
    built: Batch
    trained: TrainedStep
    train_seconds: float


def step_record(
    *, step: int, adapter: int, reward: str, partner: Partner | None, outcome: StepOutcome
) -> StepRecord:
    """The record of a training step from what it produced."""
    finished = outcome.finished
    rounds = player_rounds(finished=finished)
    reads = read_counts(finished=finished)
    seats = tuple(sorted({seat for game in finished for seat in game.outcome.players}))
    return StepRecord(
        step=step,
        adapter=adapter,
        reward=reward,
        partner=partner,
        trained_seats=list(trained_seats(players=seats, partner=partner)),
        games=len(outcome.played.games),
        finished=len(finished),
        rounds=sum(len(game.outcome.rounds) for game in finished),
        won=sum(rounds_won(game.outcome) for game in finished),
        first_item=sum(first_item_count(game.outcome) for game in finished),
        first_item_by_seat=first_item_by_seat(finished=finished),
        player_rounds=rounds,
        won_by_seed=counts_by_seed(finished=finished, count=rounds_won),
        moves_per_player_round=sum(game.outcome.moves for game in finished) / max(1, rounds),
        player_rounds_without_move=sum(
            game.outcome.player_rounds_without_move for game in finished
        ),
        answers=outcome.built.answers,
        answer_tokens=outcome.built.answer_tokens,
        sequence_tokens=outcome.built.sequence_tokens,
        chain_breaks=outcome.built.chain_breaks,
        play_seconds=outcome.played.seconds,
        train_seconds=outcome.train_seconds,
        trainer=outcome.trained.metrics,
        saved_adapter=outcome.trained.adapter,
        run_ids=sorted(game.run_id for game in outcome.played.games),
        read_rounds=reads.read_rounds,
        read_won=reads.read_won,
    )


def eval_record(
    *,
    step: int,
    partner: Partner | None,
    seeds: list[int],
    games_per_seed: int,
    finished: list[FinishedGame],
) -> EvalRecord:
    """The record of a test of adapter ``step`` from its finished games."""
    reads = read_counts(finished=finished)
    return EvalRecord(
        step=step,
        partner=partner,
        seeds=seeds,
        games_per_seed=games_per_seed,
        won_by_seed=counts_by_seed(finished=finished, count=rounds_won),
        first_item_by_seed=counts_by_seed(finished=finished, count=first_item_count),
        won=sum(rounds_won(game.outcome) for game in finished),
        rounds=sum(len(game.outcome.rounds) for game in finished),
        first_item=sum(first_item_count(game.outcome) for game in finished),
        first_item_by_seat=first_item_by_seat(finished=finished),
        player_rounds=player_rounds(finished=finished),
        read_rounds=reads.read_rounds,
        read_won=reads.read_won,
        read_won_by_seed=reads.read_won_by_seed,
    )


def next_step(*, steps_path: Path) -> int:
    """The step after the last one that ``steps.jsonl`` records, or 0 when it records none.

    Raises when the recorded steps are not 0, 1, 2 and so on, each once.
    """
    if not steps_path.exists():
        return 0
    steps = [json.loads(line)["step"] for line in steps_path.read_text().splitlines()]
    if steps != list(range(len(steps))):
        raise ValueError(f"{steps_path} records the steps {steps}, not 0 to {len(steps) - 1}")
    return len(steps)


def recorded_seeds(*, steps_path: Path) -> set[int]:
    """The seeds that the steps in ``steps.jsonl`` played, read from each record's
    ``won_by_seed``; none when the file does not exist."""
    if not steps_path.exists():
        return set()
    seeds: set[int] = set()
    for line in steps_path.read_text().splitlines():
        seeds.update(int(seed) for seed in json.loads(line)["won_by_seed"])
    return seeds


def eval_recorded(
    *,
    eval_path: Path,
    step: int,
    partner: Partner | None,
    seeds: list[int],
    games_per_seed: int,
) -> bool:
    """Whether ``eval.jsonl`` holds a test of adapter ``step`` with this partner on these
    games."""
    if not eval_path.exists():
        return False
    wanted = (step, jsonable(partner), seeds, games_per_seed)
    for line in eval_path.read_text().splitlines():
        recorded = json.loads(line)
        test = (
            recorded.get("step"),
            recorded.get("partner"),
            recorded.get("seeds"),
            recorded.get("games_per_seed"),
        )
        if test == wanted:
            return True
    return False


def jsonable(value: object) -> object:
    """``value`` with each NamedTuple in it as a JSON object, and each pydantic model dumped."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, tuple) and hasattr(value, "_asdict"):
        return {key: jsonable(item) for key, item in value._asdict().items()}
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(item) for item in value]
    return value


def append_record(*, path: Path, record: tuple[object, ...]) -> None:
    """Append one record, a NamedTuple, to ``path`` as one JSON line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as log:
        log.write(json.dumps(jsonable(record)) + "\n")


def print_step(*, record: StepRecord) -> None:
    """Print one line that summarizes a training step."""
    parts = [
        f"step {record.step}: {record.finished}/{record.games} games finished",
        f"won {record.won}/{record.rounds} rounds",
        f"first item {record.first_item}/{record.player_rounds} player-rounds",
        *read_parts(read_rounds=record.read_rounds, read_won=record.read_won),
        f"{record.answers} answers ({record.answer_tokens} tokens)",
        f"kl {record.trainer.kl:.5f}, grad norm {record.trainer.grad_norm:.4f}",
        f"play {record.play_seconds:.0f}s, train {record.train_seconds:.0f}s",
    ]
    print(", ".join(parts), flush=True)


def print_eval(*, record: EvalRecord, finished: int, games: int) -> None:
    """Print one line that summarizes a test of an adapter."""
    parts = [
        f"eval step {record.step}: {finished}/{games} games finished",
        f"won {record.won}/{record.rounds} rounds",
        f"first item {record.first_item}/{record.player_rounds} player-rounds",
        *read_parts(read_rounds=record.read_rounds, read_won=record.read_won),
    ]
    print(", ".join(parts), flush=True)


def read_parts(*, read_rounds: int | None, read_won: int | None) -> list[str]:
    """The read counts for a printed summary: none when no judge read the games."""
    if read_rounds is None or read_won is None:
        return []
    return [f"read rounds {read_rounds} ({read_won} won)"]
