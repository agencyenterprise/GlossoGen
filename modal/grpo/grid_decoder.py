"""A decoder that predicts which items are on a player's own grid from the player's own moves.

The decoder reads a player-round's moves as letters (``u``, ``d``, ``l``, ``r``) and counts each
letter string of length 1 to ``MAX_GRAM`` in them, overlaps included. Its features are the
log1p of those counts. For each item, an L2-regularized logistic regression predicts whether the
item is on the player's grid. The decoder names no code: it fits whatever the players' moves
carry.

The decoder's score of a player-round is the bits it saves: the log2-likelihood of the
player's grid items under the decoder minus their log2-likelihood under the base rate, each
item's share of grids in the decoder's training pool, plus the bits the decoder is expected to
lose on that row when moves say nothing about the grid. That expected loss is the sum over the
items of KL(base rate || prediction). With it, every move string scores 0 on average when moves
and grids are unrelated; without it, a move string scores lower the further the decoder's
prediction for it sits from the base rates. ``cross_fit_bits`` scores each seed with a
decoder fitted on the pool's other seeds, so no seed is scored by a decoder that saw its grids.
"""

import itertools
from typing import NamedTuple

import numpy as np
from signal_game_rewards import PlayerRound

from glossogen.models.event import SimulationEvent
from glossogen.scenarios.signal_game.events import (
    SignalGameMoveMade,
    SignalGameRoundResolved,
    SignalGameRoundStarted,
)

MOVE_LETTERS = {"up": "u", "down": "d", "left": "l", "right": "r"}
MAX_GRAM = 4
GRAMS = tuple(
    "".join(letters)
    for length in range(1, MAX_GRAM + 1)
    for letters in itertools.product("udlr", repeat=length)
)
GRAM_INDEX = {gram: index for index, gram in enumerate(GRAMS)}
INVERSE_L2 = 0.3
"""The inverse L2 weight of each item's logistic regression, as scikit-learn's ``C``: the
penalty is the squared weights over 2 x INVERSE_L2. The intercept is not penalized."""
MAX_NEWTON_STEPS = 100
NEWTON_TOLERANCE = 1e-8
PROBABILITY_FLOOR = 1e-6


class DecoderExample(NamedTuple):
    """One player-round as the decoder reads it: the player's moves as letters, and the items on
    the player's grid."""

    run_id: str
    seed: int
    player: str
    round_number: int
    moves: str
    grid_items: tuple[str, ...]


class DecoderTable(NamedTuple):
    """Player-rounds as arrays: one row of features, one row of item labels and one seed each.

    ``labels[i, k]`` is 1 when ``items[k]`` is on the grid of player-round ``i``.
    """

    items: tuple[str, ...]
    features: np.ndarray
    labels: np.ndarray
    seeds: np.ndarray


class GridDecoder(NamedTuple):
    """A fitted decoder: one column of weights per item, the intercept in the last row, and each
    item's base rate in the pool it was fitted on."""

    weights: np.ndarray
    base_rates: np.ndarray


def decoder_examples(
    *, events: list[SimulationEvent], run_id: str, seed: int
) -> list[DecoderExample]:
    """Each player-round of a game whose round ended with a result, as the decoder reads it."""
    grids: dict[int, dict[str, list[list[str]]]] = {}
    moves: dict[PlayerRound, list[str]] = {}
    resolved: list[SignalGameRoundResolved] = []
    for event in events:
        if isinstance(event, SignalGameRoundStarted):
            grids[event.round_number] = event.grids
        elif isinstance(event, SignalGameMoveMade):
            key = PlayerRound(player=event.agent_id, round_number=event.round_number)
            moves.setdefault(key, []).append(MOVE_LETTERS[event.direction])
        elif isinstance(event, SignalGameRoundResolved):
            resolved.append(event)
    examples: list[DecoderExample] = []
    for event in resolved:
        for player in sorted(event.final_squares):
            grid = grids[event.round_number][player]
            key = PlayerRound(player=player, round_number=event.round_number)
            examples.append(
                DecoderExample(
                    run_id=run_id,
                    seed=seed,
                    player=player,
                    round_number=event.round_number,
                    moves="".join(moves.get(key, [])),
                    grid_items=tuple(sorted({item for row in grid for item in row})),
                )
            )
    return examples


def move_features(*, moves: str) -> np.ndarray:
    """The log1p count of each letter string of length 1 to MAX_GRAM in ``moves``."""
    counts = np.zeros(len(GRAMS))
    for start in range(len(moves)):
        for end in range(start + 1, min(start + MAX_GRAM, len(moves)) + 1):
            counts[GRAM_INDEX[moves[start:end]]] += 1
    return np.log1p(counts)


def decoder_table(*, examples: list[DecoderExample], items: tuple[str, ...]) -> DecoderTable:
    """The examples as arrays; raises on a grid item that ``items`` does not hold."""
    labels = np.zeros((len(examples), len(items)))
    index = {item: column for column, item in enumerate(items)}
    for row, example in enumerate(examples):
        for item in example.grid_items:
            if item not in index:
                raise ValueError(f"{example.run_id} has the item {item!r}, not one of {items}")
            labels[row, index[item]] = 1.0
    features = np.zeros((len(examples), len(GRAMS)))
    for row, example in enumerate(examples):
        features[row] = move_features(moves=example.moves)
    return DecoderTable(
        items=items,
        features=features,
        labels=labels,
        seeds=np.array([example.seed for example in examples], dtype=np.int64),
    )


def stacked(*, tables: list[DecoderTable]) -> DecoderTable:
    """The rows of every table in one table; raises when the tables name different items."""
    items = tables[0].items
    if any(table.items != items for table in tables):
        raise ValueError("the decoder tables name different items")
    return DecoderTable(
        items=items,
        features=np.vstack([table.features for table in tables]),
        labels=np.vstack([table.labels for table in tables]),
        seeds=np.concatenate([table.seeds for table in tables]),
    )


def rows_of(*, table: DecoderTable, mask: np.ndarray) -> DecoderTable:
    """The table's rows that ``mask`` selects."""
    return DecoderTable(
        items=table.items,
        features=table.features[mask],
        labels=table.labels[mask],
        seeds=table.seeds[mask],
    )


def with_intercept(*, features: np.ndarray) -> np.ndarray:
    """The features with a last column of ones."""
    return np.hstack([features, np.ones((features.shape[0], 1))])


def sigmoid(*, logits: np.ndarray) -> np.ndarray:
    """The logistic function, with the logits clipped to keep ``exp`` finite."""
    return 1.0 / (1.0 + np.exp(-np.clip(logits, -50.0, 50.0)))


def fit_item(*, design: np.ndarray, labels: np.ndarray, penalty: np.ndarray) -> np.ndarray:
    """The weights of one item's L2-regularized logistic regression, by Newton's method.

    Raises when Newton's method has not converged after MAX_NEWTON_STEPS steps.
    """
    rate = float(np.clip(labels.mean(), PROBABILITY_FLOOR, 1 - PROBABILITY_FLOOR))
    weights = np.zeros(design.shape[1])
    weights[-1] = np.log(rate / (1 - rate))
    for _ in range(MAX_NEWTON_STEPS):
        probabilities = sigmoid(logits=design @ weights)
        gradient = design.T @ (probabilities - labels) + penalty * weights
        curvature = probabilities * (1 - probabilities)
        hessian = (design * curvature[:, None]).T @ design + np.diag(penalty)
        step = np.linalg.solve(hessian + 1e-9 * np.eye(len(weights)), gradient)
        weights -= step
        if np.abs(step).max() < NEWTON_TOLERANCE:
            return weights
    raise RuntimeError(f"the logistic regression did not converge in {MAX_NEWTON_STEPS} steps")


def fit_decoder(*, table: DecoderTable) -> GridDecoder:
    """A decoder fitted on every row of ``table``, one logistic regression per item."""
    design = with_intercept(features=table.features)
    penalty = np.full(design.shape[1], 1.0 / INVERSE_L2)
    penalty[-1] = 0.0
    weights = np.column_stack(
        [
            fit_item(design=design, labels=table.labels[:, column], penalty=penalty)
            for column in range(len(table.items))
        ]
    )
    return GridDecoder(weights=weights, base_rates=table.labels.mean(axis=0))


def log2_likelihoods(*, probabilities: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """Each row's log2-likelihood of its labels, summed over the items."""
    clipped = np.clip(probabilities, PROBABILITY_FLOOR, 1 - PROBABILITY_FLOOR)
    return (labels * np.log2(clipped) + (1 - labels) * np.log2(1 - clipped)).sum(axis=1)


def expected_null_loss(*, probabilities: np.ndarray, base_rates: np.ndarray) -> np.ndarray:
    """Each row's bits that the decoder is expected to lose against the base rates when the
    row's grid is unrelated to its moves: the sum over the items of KL(base rate || prediction)."""
    p = np.clip(probabilities, PROBABILITY_FLOOR, 1 - PROBABILITY_FLOOR)
    q = np.clip(base_rates, PROBABILITY_FLOOR, 1 - PROBABILITY_FLOOR)
    return (q * np.log2(q / p) + (1 - q) * np.log2((1 - q) / (1 - p))).sum(axis=1)


def bits_saved(*, decoder: GridDecoder, table: DecoderTable) -> np.ndarray:
    """Each row's bits saved by the decoder against the base rates, plus its expected null loss."""
    probabilities = sigmoid(logits=with_intercept(features=table.features) @ decoder.weights)
    base = np.broadcast_to(decoder.base_rates, table.labels.shape)
    saved = log2_likelihoods(probabilities=probabilities, labels=table.labels) - log2_likelihoods(
        probabilities=base, labels=table.labels
    )
    return saved + expected_null_loss(probabilities=probabilities, base_rates=base)


def cross_fit_bits(*, pool: DecoderTable, scored: DecoderTable) -> np.ndarray:
    """Each scored row's bits saved, by a decoder fitted on the pool's rows of the other seeds.

    The pool may hold the scored rows. Raises when the pool holds no row of another seed.
    """
    saved = np.zeros(len(scored.seeds))
    for seed in np.unique(scored.seeds):
        others = pool.seeds != seed
        if not others.any():
            raise ValueError(f"the decoder pool holds no seed other than {seed}")
        decoder = fit_decoder(table=rows_of(table=pool, mask=others))
        mine = scored.seeds == seed
        saved[mine] = bits_saved(decoder=decoder, table=rows_of(table=scored, mask=mine))
    return saved
