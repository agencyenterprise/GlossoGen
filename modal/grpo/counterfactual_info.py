"""The ``counterfactual_info`` reward, which scores a player-round from all its step's games.

A player-round's score is its counterfactual win plus ``bonus_weight`` times its information
bonus:

- The counterfactual win is the round's win, 1 or 0, minus the player's mixed-pair win. The
  mixed-pair win is the share of the other finished games on the same seed in which the
  player's final item equals the final item of that game's other player in the same round. The
  games of a seed share their grids, so the mixed-pair win is the win that the player would get
  with a partner that did not see its moves.
- The information bonus is the bits that the grid decoder (grid_decoder.py) saves on the
  player's own grid items, read from the player's own moves. The decoder that scores a seed is
  fitted on the other seeds of its pool: the base pool (decoder_pool.py), the finished games of
  the DECODER_WINDOW_STEPS - 1 steps before this one, and this step's finished games.

At step 0, ``bonus_weight`` is the standard deviation of the counterfactual win over the step's
scored player-rounds divided by that of the information bonus, so both terms spread equally.
The step's line in ``steps.jsonl`` records it, and every later step reads it from there.

A player-round is scored when at least one other finished game on its seed resolved the same
round. The step's advantages (step_batch.py) give an unscored player-round 0.
"""

import json
from pathlib import Path
from typing import NamedTuple

import numpy as np
from grid_decoder import (
    DecoderExample,
    DecoderTable,
    cross_fit_bits,
    decoder_examples,
    decoder_table,
    stacked,
)
from signal_game_rewards import PlayerRound
from step_batch import FinishedGame, ScoreKey, game_player_rounds, games_by_seed

DECODER_WINDOW_STEPS = 4
"""The steps whose games the decoder of a step is fitted on, besides the base pool: the step
itself and the steps before it."""


class MixedPairWin(NamedTuple):
    """A player-round's win, 1 or 0, and its mixed-pair win."""

    win: float
    mixed_pair_win: float


class CounterfactualInfoSummary(NamedTuple):
    """A step's two reward terms over its scored player-rounds, for ``steps.jsonl``.

    ``mixed_pair_gap`` is ``mean_win`` minus ``mean_mixed_pair_win``, the mean counterfactual
    win. ``decoder_pool_player_rounds`` counts the pool's player-rounds before a seed is left
    out, and ``window_steps`` lists the steps whose games are in it.
    """

    bonus_weight: float
    scored_player_rounds: int
    mean_win: float
    mean_mixed_pair_win: float
    mixed_pair_gap: float
    mean_bonus: float
    counterfactual_win_sd: float
    bonus_sd: float
    decoder_pool_player_rounds: int
    window_steps: list[int]


class InformationBonus(NamedTuple):
    """The bits saved on each player-round of a step, and the player-rounds in the decoder pool
    before a seed is left out."""

    bits: dict[ScoreKey, float]
    pool_player_rounds: int


class StepScoring(NamedTuple):
    """Each scored player-round's score, and the summary of a ``counterfactual_info`` step, None
    under another reward."""

    scores: dict[ScoreKey, float]
    summary: CounterfactualInfoSummary | None


def window_steps(*, step: int) -> list[int]:
    """The steps whose games are in the decoder pool of ``step``, ``step`` last."""
    return list(range(max(0, step - DECODER_WINDOW_STEPS + 1), step + 1))


def partner_of(*, players: tuple[str, ...], player: str) -> str:
    """The other player of a two-player game."""
    if len(players) != 2:
        raise ValueError(f"counterfactual_info needs two players, not {players}")
    if players[0] == player:
        return players[1]
    return players[0]


def mixed_pair_wins(*, group: list[FinishedGame]) -> dict[ScoreKey, MixedPairWin]:
    """The win and mixed-pair win of each player-round of a seed's games that another game of
    the seed also resolved."""
    wins: dict[ScoreKey, MixedPairWin] = {}
    for game in group:
        outcome = game.outcome
        for player_round in game_player_rounds(outcome=outcome):
            partner = PlayerRound(
                player=partner_of(players=outcome.players, player=player_round.player),
                round_number=player_round.round_number,
            )
            partners = [
                other.outcome.final_items[partner]
                for other in group
                if other is not game and partner in other.outcome.final_items
            ]
            if not partners:
                continue
            final = outcome.final_items[player_round]
            wins[ScoreKey(run_id=game.game.run_id, player_round=player_round)] = MixedPairWin(
                win=float(player_round.round_number in outcome.won_rounds),
                mixed_pair_win=sum(item == final for item in partners) / len(partners),
            )
    return wins


def step_mixed_pair_wins(*, finished: list[FinishedGame]) -> dict[ScoreKey, MixedPairWin]:
    """The wins and mixed-pair wins of every finished game, each against its seed's games."""
    wins: dict[ScoreKey, MixedPairWin] = {}
    for group in games_by_seed(finished=finished).values():
        wins.update(mixed_pair_wins(group=group))
    return wins


def games_examples(*, games: list[FinishedGame]) -> list[DecoderExample]:
    """The decoder examples of each game's player-rounds."""
    return [
        example
        for game in games
        for example in decoder_examples(
            events=game.events, run_id=game.game.run_id, seed=game.game.seed
        )
    ]


def information_bonus(
    *, finished: list[FinishedGame], window: list[FinishedGame], base_pool: DecoderTable
) -> InformationBonus:
    """The bits that the cross-fitted decoder saves on each player-round of the step's games."""
    scored = games_examples(games=finished)
    scored_table = decoder_table(examples=scored, items=base_pool.items)
    window_table = decoder_table(examples=games_examples(games=window), items=base_pool.items)
    pool = stacked(tables=[base_pool, window_table, scored_table])
    saved = cross_fit_bits(pool=pool, scored=scored_table)
    bits = {
        ScoreKey(
            run_id=example.run_id,
            player_round=PlayerRound(player=example.player, round_number=example.round_number),
        ): float(value)
        for example, value in zip(scored, saved, strict=True)
    }
    return InformationBonus(bits=bits, pool_player_rounds=len(pool.seeds))


def equal_spread_weight(*, counterfactual_wins: np.ndarray, bonuses: np.ndarray) -> float:
    """The weight that gives the bonus the standard deviation of the counterfactual win."""
    spread = float(np.std(bonuses))
    if spread == 0.0 or float(np.std(counterfactual_wins)) == 0.0:
        raise ValueError("a reward term does not vary over step 0's player-rounds")
    return float(np.std(counterfactual_wins)) / spread


def recorded_bonus_weight(*, steps_path: Path) -> float:
    """The ``bonus_weight`` that step 0's line in ``steps.jsonl`` records."""
    for line in steps_path.read_text().splitlines():
        record = json.loads(line)
        if record["step"] != 0:
            continue
        summary = record.get("counterfactual_info")
        if summary is None:
            raise ValueError(f"step 0 in {steps_path} was not scored with counterfactual_info")
        return float(summary["bonus_weight"])
    raise ValueError(f"{steps_path} records no step 0")


def counterfactual_info_scoring(
    *,
    finished: list[FinishedGame],
    window: list[FinishedGame],
    base_pool: DecoderTable,
    bonus_weight: float | None,
    steps: list[int],
) -> StepScoring:
    """The step's scores and summary.

    ``window`` holds the finished games of the steps before this one in ``steps``. With
    ``bonus_weight`` None, as at step 0, the weight is set from this step's player-rounds.
    """
    wins = step_mixed_pair_wins(finished=finished)
    if not wins:
        raise ValueError("no seed of the step has two finished games that resolved a round")
    bonus = information_bonus(finished=finished, window=window, base_pool=base_pool)
    keys = sorted(wins)
    counterfactual = np.array([wins[key].win - wins[key].mixed_pair_win for key in keys])
    bonuses = np.array([bonus.bits[key] for key in keys])
    weight = bonus_weight
    if weight is None:
        weight = equal_spread_weight(counterfactual_wins=counterfactual, bonuses=bonuses)
    scores = {
        key: float(value + weight * bits)
        for key, value, bits in zip(keys, counterfactual, bonuses, strict=True)
    }
    summary = CounterfactualInfoSummary(
        bonus_weight=weight,
        scored_player_rounds=len(keys),
        mean_win=float(np.mean([wins[key].win for key in keys])),
        mean_mixed_pair_win=float(np.mean([wins[key].mixed_pair_win for key in keys])),
        mixed_pair_gap=float(np.mean(counterfactual)),
        mean_bonus=float(np.mean(bonuses)),
        counterfactual_win_sd=float(np.std(counterfactual)),
        bonus_sd=float(np.std(bonuses)),
        decoder_pool_player_rounds=bonus.pool_player_rounds,
        window_steps=steps,
    )
    return StepScoring(scores=scores, summary=summary)
