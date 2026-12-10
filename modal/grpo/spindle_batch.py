"""A training step's batch as Tinker data, and what the step measured, for the spindle backend.

Each training sequence (token_sequences.py) becomes one Tinker ``Datum``. The model input is the
sequence without its last token. ``target_tokens``, ``logprobs`` and ``advantages`` are the
sequence's tokens, sampler logprobs and advantages without its first. A sequence whose answer
tokens all have advantage 0 adds no gradient, so it is left out.

Tinker's ``importance_sampling`` loss of a datum is the sum over its target tokens of
``-exp(log p_trainer - log p_sampler) * advantage``. Each advantage is divided by the batch's
answer-token count, the ``marked_tokens`` of every sequence of the batch. The loss is then the
mean over answer tokens that the modal trainer takes (grpo_training.py), without its k3 term and
without its cap on the importance weight.

The step's ``StepMetrics`` come from the trainer's logprobs, which the forward pass computes
before the optimizer step, over the answer tokens of the datums sent. ``kl`` is the mean k3 with
``r = log p_sampler - log p_trainer``, clamped at K3_MAX per token, so its reference is the
adapter that played the games and not the base model. ``ratio_capped_share`` is the share of
those tokens whose ratio is above RATIO_REPORT_LEVEL, the modal trainer's cap; the
``importance_sampling`` loss caps no ratio.
"""

import math
import statistics
from collections.abc import Sequence
from typing import NamedTuple

from grpo_records import StepMetrics, TrainingSequence
from tinker import types

LOSS = "importance_sampling"
K3_MAX = 10.0
RATIO_REPORT_LEVEL = 5.0


class StepDatums(NamedTuple):
    """The sequences that go to the trainer, as datums in the same order."""

    sequences: list[TrainingSequence]
    datums: list[types.Datum]


class LogprobMatch(NamedTuple):
    """The trainer's log-probabilities of the answer tokens with a non-zero advantage, against
    the sampler's: how many tokens, the mean and median absolute difference, the share of
    differences above 1, and the mean of trainer minus sampler."""

    tokens: int
    mean_absolute_difference: float
    median_absolute_difference: float
    share_above_one: float
    mean_trainer_minus_sampler: float


class TokenTotals(NamedTuple):
    """Sums over the answer tokens of the datums sent: the importance_sampling loss, k3, the
    ratio, and the counts of the tokens, of the clamped k3 and of the ratios above
    RATIO_REPORT_LEVEL."""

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
            above_level += int(ratio > RATIO_REPORT_LEVEL)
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
