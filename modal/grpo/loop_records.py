"""The loop's records: one line per training step in ``steps.jsonl``, one per test in
``eval.jsonl``, both in ``<records dir>/<run>/``."""

import json
from pathlib import Path
from typing import NamedTuple

from counterfactual_info import CounterfactualInfoSummary
from game_sets import PlayedGames
from grpo_records import StepMetrics
from partner import Partner, trained_seats
from pydantic import BaseModel
from step_batch import (
    Batch,
    FinishedGame,
    counts_by_seed,
    first_item_by_seat,
    first_item_count,
    player_rounds,
    rounds_won,
)


class StepRecord(NamedTuple):
    """What one training step played and what the trainer measured.

    ``adapter`` is the adapter that played the step's games. ``partner`` is the run's frozen
    partner, and ``trained_seats`` the seats whose answers trained. ``first_item_by_seat`` splits
    ``first_item`` by seat. ``play_seconds`` is how long the step's games took to play, and
    ``train_seconds`` how long the trainer took on them. ``counterfactual_info`` summarizes the
    reward's two terms in a step scored with it, and is None under another reward.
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
    counterfactual_info: CounterfactualInfoSummary | None
    run_ids: list[str]


class EvalRecord(NamedTuple):
    """What one adapter scored on the evaluated seeds.

    ``seeds`` and ``games_per_seed`` say which games the test played. ``won_by_seed`` and
    ``first_item_by_seed`` hold each finished game's rounds won and first-item finishes, in game
    order, grouped by seed. ``partner`` is the frozen partner that the adapter played with, and
    ``first_item_by_seat`` splits ``first_item`` by seat.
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


class StepOutcome(NamedTuple):
    """What a training step produced: its games, their batch, the trainer's metrics, and the
    summary of a step scored with ``counterfactual_info``."""

    played: PlayedGames
    finished: list[FinishedGame]
    built: Batch
    metrics: StepMetrics
    train_seconds: float
    counterfactual_info: CounterfactualInfoSummary | None


def step_record(
    *, step: int, adapter: int, reward: str, partner: Partner | None, outcome: StepOutcome
) -> StepRecord:
    """The record of a training step from what it produced."""
    finished = outcome.finished
    rounds = player_rounds(finished=finished)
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
        trainer=outcome.metrics,
        counterfactual_info=outcome.counterfactual_info,
        run_ids=sorted(game.run_id for game in outcome.played.games),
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
    """Print one line that summarizes a training step, and a second one for a step scored with
    ``counterfactual_info``."""
    print(
        f"step {record.step}: {record.finished}/{record.games} games finished, "
        f"won {record.won}/{record.rounds} rounds, "
        f"first item {record.first_item}/{record.player_rounds} player-rounds, "
        f"{record.answers} answers ({record.answer_tokens} tokens), "
        f"kl {record.trainer.kl:.5f}, grad norm {record.trainer.grad_norm:.4f}, "
        f"play {record.play_seconds:.0f}s, train {record.train_seconds:.0f}s",
        flush=True,
    )
    summary = record.counterfactual_info
    if summary is None:
        return
    print(
        f"step {record.step} counterfactual_info: win {summary.mean_win:.3f}, "
        f"mixed-pair win {summary.mean_mixed_pair_win:.3f}, gap {summary.mixed_pair_gap:+.3f}, "
        f"bonus {summary.mean_bonus:+.3f} bits, weight {summary.bonus_weight:.4f}, "
        f"{record.moves_per_player_round:.1f} moves per player-round",
        flush=True,
    )


def print_eval(*, record: EvalRecord, finished: int, games: int) -> None:
    """Print one line that summarizes a test of an adapter."""
    print(
        f"eval step {record.step}: {finished}/{games} games finished, "
        f"won {record.won}/{record.rounds} rounds, "
        f"first item {record.first_item}/{record.player_rounds} player-rounds",
        flush=True,
    )
