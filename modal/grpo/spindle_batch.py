"""A training step's batch as Tinker data, and what the step measured, for the spindle backend.

Each training sequence (token_sequences.py) becomes one Tinker ``Datum``. The model input is the
sequence without its last token. ``target_tokens``, ``logprobs`` and ``advantages`` are the
sequence's tokens, sampler logprobs and advantages without its first. A sequence whose answer
tokens all have advantage 0 adds no gradient, so it is left out.

Tinker's ``importance_sampling`` loss of a datum is the sum over its target tokens of
``-exp(log p_trainer - log p_sampler) * advantage``. Each advantage is divided by the batch's
answer-token count, the ``marked_tokens`` of every sequence of the batch. The loss is then the
mean over answer tokens that the modal trainer takes (grpo_training.py), without its k3 term.
The loss caps no ratio, so before the trainer's backward pass each answer token's sampler
logprob is raised to at least ``log p_trainer - log RATIO_CAP`` (``capped_datums``), with
``log p_trainer`` from a forward pass at the same weights. The ratio is then at most RATIO_CAP,
the modal trainer's cap.

``logprob_match`` compares that forward pass's logprobs with the sampler's. A match whose mean
absolute difference is above MAX_MEAN_ABSOLUTE_DIFFERENCE, or whose mean difference is beyond
MAX_SIGNED_MEAN_DIFFERENCE either way, stops the step before the backward pass
(``check_logprob_match``).

The step's ``StepMetrics`` come from the trainer's logprobs, which the forward pass computes
before the optimizer step, over the answer tokens of the datums sent. ``kl`` is the mean k3 with
``r = log p_sampler - log p_trainer``, clamped at K3_MAX per token, so its reference is the
adapter that played the games and not the base model. ``ratio_capped_share`` is the share of
those tokens whose ratio, with the sampler's logprob before the cap, is above RATIO_CAP.
"""

import math
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import numpy
from grpo_records import StepMetrics, TrainingSequence
from tinker import types

LOSS = "importance_sampling"
K3_MAX = 10.0
RATIO_CAP = 5.0
MAX_MEAN_ABSOLUTE_DIFFERENCE = 0.2
MAX_SIGNED_MEAN_DIFFERENCE = 0.05


class StepDatums(NamedTuple):
    """The sequences that go to the trainer, as datums in the same order."""

    sequences: list[TrainingSequence]
    datums: list[types.Datum]


class LogprobMatch(NamedTuple):
    """The trainer's log-probabilities of the answer tokens with a non-zero advantage, against
    the sampler's: how many tokens, the mean, median, 99.9th percentile and largest absolute
    difference, the share of differences above 1, and the mean of trainer minus sampler."""

    tokens: int
    mean_absolute_difference: float
    median_absolute_difference: float
    p999_absolute_difference: float
    max_absolute_difference: float
    share_above_one: float
    mean_trainer_minus_sampler: float


class LogprobGapTooLarge(Exception):
    """The trainer's logprobs differ from the sampler's by more than the step allows."""


class TokenTotals(NamedTuple):
    """Sums over the answer tokens of the datums sent: the importance_sampling loss, k3, the
    ratio, and the counts of the tokens, of the clamped k3 and of the ratios above
    RATIO_CAP."""

    loss: float
    k3: float
    ratio: float
    ratio_max: float
    tokens: int
    clamped: int
    above_level: int


def marked_tokens(*, sequences: Sequence[TrainingSequence]) -> int:
    """The answer tokens of the sequences, past each sequence's first token."""
    return sum(sum(sequence.kl_mask[1:]) for sequence in sequences)


def has_advantage(*, sequence: TrainingSequence) -> bool:
    """Whether any token of the sequence has a non-zero advantage."""
    return any(value != 0.0 for value in sequence.advantages)


def sequence_datum(*, sequence: TrainingSequence, advantage_scale: float) -> types.Datum:
    """The sequence as a Tinker datum: next-token targets, sampler logprobs and advantages."""
    tokens = sequence.input_ids
    return types.Datum(
        model_input=types.ModelInput.from_ints(tokens=tokens[:-1]),
        loss_fn_inputs={
            "target_tokens": tokens[1:],
            "logprobs": sequence.sampler_logprobs[1:],
            "advantages": [value * advantage_scale for value in sequence.advantages[1:]],
        },
    )


def step_datums(*, sequences: list[TrainingSequence]) -> StepDatums:
    """The datums of the sequences with a non-zero advantage, each advantage divided by the
    batch's answer tokens. Raises when no sequence has a non-zero advantage."""
    kept = [sequence for sequence in sequences if has_advantage(sequence=sequence)]
    if not kept:
        raise ValueError("no answer token of the batch has a non-zero advantage; nothing to train")
    scale = 1.0 / marked_tokens(sequences=sequences)
    return StepDatums(
        sequences=kept,
        datums=[sequence_datum(sequence=sequence, advantage_scale=scale) for sequence in kept],
    )


def chunks(*, datums: list[types.Datum], size: int) -> list[list[types.Datum]]:
    """The datums in consecutive lists of at most ``size``."""
    return [datums[start : start + size] for start in range(0, len(datums), size)]


def datum_values(*, datum: types.Datum, key: str) -> list[float]:
    """One of the datum's loss inputs as a list."""
    return datum.loss_fn_inputs[key].tolist()


def logprob_match(*, sent: StepDatums, trainer_logprobs: list[list[float]]) -> LogprobMatch:
    """Compare the sampler's and the trainer's log-probabilities on each token with a non-zero
    advantage."""
    differences: list[float] = []
    for datum, trainer in zip(sent.datums, trainer_logprobs, strict=True):
        sampler = datum_values(datum=datum, key="logprobs")
        advantages = datum_values(datum=datum, key="advantages")
        for sampled, trained, advantage in zip(sampler, trainer, advantages, strict=True):
            if advantage != 0.0:
                differences.append(trained - sampled)
    absolute = [abs(value) for value in differences]
    return LogprobMatch(
        tokens=len(differences),
        mean_absolute_difference=sum(absolute) / len(absolute),
        median_absolute_difference=statistics.median(absolute),
        p999_absolute_difference=float(numpy.quantile(absolute, 0.999)),
        max_absolute_difference=max(absolute),
        share_above_one=sum(1 for value in absolute if value > 1.0) / len(absolute),
        mean_trainer_minus_sampler=sum(differences) / len(differences),
    )


def k3(*, sampler: float, trainer: float) -> float:
    """``exp(r) - r - 1`` with ``r = sampler - trainer``, before the clamp."""
    r = sampler - trainer
    return math.exp(r) - r - 1.0


def token_totals(*, sent: StepDatums, trainer_logprobs: list[list[float]]) -> TokenTotals:
    """The loss, k3 and ratio sums and counts over the answer tokens of the datums sent."""
    loss = k3_sum = ratio_sum = ratio_max = 0.0
    tokens = clamped = above_level = 0
    for sequence, datum, trainer in zip(sent.sequences, sent.datums, trainer_logprobs, strict=True):
        sampler = datum_values(datum=datum, key="logprobs")
        advantages = datum_values(datum=datum, key="advantages")
        for index, marked in enumerate(sequence.kl_mask[1:]):
            if not marked:
                continue
            ratio = math.exp(trainer[index] - sampler[index])
            estimate = k3(sampler=sampler[index], trainer=trainer[index])
            loss -= ratio * advantages[index]
            k3_sum += min(estimate, K3_MAX)
            ratio_sum += ratio
            ratio_max = max(ratio_max, ratio)
            tokens += 1
            clamped += int(estimate > K3_MAX)
            above_level += int(ratio > RATIO_CAP)
    return TokenTotals(
        loss=loss,
        k3=k3_sum,
        ratio=ratio_sum,
        ratio_max=ratio_max,
        tokens=tokens,
        clamped=clamped,
        above_level=above_level,
    )


def step_metrics(
    *,
    sequences: list[TrainingSequence],
    sent: StepDatums,
    trainer_logprobs: list[list[float]],
    grad_norm: float,
    seconds: float,
) -> StepMetrics:
    """The step's metrics, from the batch, the trainer's logprobs and the optimizer's gradient
    norm. The spindle backend measures no GPU memory."""
    totals = token_totals(sent=sent, trainer_logprobs=trainer_logprobs)
    return StepMetrics(
        policy_loss=totals.loss,
        kl=totals.k3 / totals.tokens,
        marked_tokens=marked_tokens(sequences=sequences),
        advantaged_tokens=sum(
            1
            for sequence in sequences
            for index, value in enumerate(sequence.kl_mask)
            if value and sequence.advantages[index]
        ),
        tokens=sum(len(sequence.input_ids) for sequence in sequences),
        grad_norm=grad_norm,
        clamped_tokens=totals.clamped,
        ratio_mean=totals.ratio / totals.tokens,
        ratio_max=totals.ratio_max,
        ratio_capped_share=totals.above_level / totals.tokens,
        seconds=seconds,
        peak_memory_gb=None,
    )


def check_logprob_match(*, match: LogprobMatch) -> None:
    """Raise when the mean absolute difference or the mean difference is past its limit."""
    if match.mean_absolute_difference > MAX_MEAN_ABSOLUTE_DIFFERENCE:
        raise LogprobGapTooLarge(
            f"mean absolute logprob difference {match.mean_absolute_difference:.4f} is above "
            f"{MAX_MEAN_ABSOLUTE_DIFFERENCE}"
        )
    if abs(match.mean_trainer_minus_sampler) > MAX_SIGNED_MEAN_DIFFERENCE:
        raise LogprobGapTooLarge(
            f"mean logprob difference {match.mean_trainer_minus_sampler:.4f} is beyond "
            f"{MAX_SIGNED_MEAN_DIFFERENCE} either way"
        )


def capped_datums(*, sent: StepDatums, trainer_logprobs: list[list[float]]) -> StepDatums:
    """The datums with each answer token's sampler logprob raised to at least the trainer's
    minus ``log RATIO_CAP``, so that no ratio is above RATIO_CAP."""
    floor = math.log(RATIO_CAP)
    datums: list[types.Datum] = []
    for sequence, datum, trainer in zip(sent.sequences, sent.datums, trainer_logprobs, strict=True):
        sampler = datum_values(datum=datum, key="logprobs")
        capped = [
            max(sampled, trained - floor) if marked else sampled
            for sampled, trained, marked in zip(sampler, trainer, sequence.kl_mask[1:], strict=True)
        ]
        datums.append(
            types.Datum(
                model_input=datum.model_input,
                loss_fn_inputs={**datum.loss_fn_inputs, "logprobs": capped},
            )
        )
    return StepDatums(sequences=sent.sequences, datums=datums)


def write_token_logprobs(
    *, path: Path, sent: StepDatums, trainer_logprobs: list[list[float]]
) -> None:
    """Save each answer token's datum index, position, sampler and trainer logprob and
    advantage, as arrays of the same length in a compressed ``.npz`` file."""
    rows: list[tuple[int, int, float, float, float]] = []
    for index, (sequence, datum, trainer) in enumerate(
        zip(sent.sequences, sent.datums, trainer_logprobs, strict=True)
    ):
        sampler = datum_values(datum=datum, key="logprobs")
        advantages = datum_values(datum=datum, key="advantages")
        for position, marked in enumerate(sequence.kl_mask[1:]):
            if marked:
                rows.append(
                    (index, position, sampler[position], trainer[position], advantages[position])
                )
    columns = list(zip(*rows, strict=True))
    path.parent.mkdir(parents=True, exist_ok=True)
    numpy.savez_compressed(
        path,
        datum=numpy.array(columns[0], dtype=numpy.int32),
        position=numpy.array(columns[1], dtype=numpy.int32),
        sampler=numpy.array(columns[2], dtype=numpy.float32),
        trainer=numpy.array(columns[3], dtype=numpy.float32),
        advantage=numpy.array(columns[4], dtype=numpy.float32),
    )
