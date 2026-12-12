"""Tests of the spindle backend's datums, loss scaling and step metrics, on hand-built sequences.

Run from the repository root:

    VIRTUAL_ENV= uv run --no-sync pytest modal/grpo/test_spindle_batch.py
"""

import math
from pathlib import Path
from typing import NamedTuple

import numpy
import pytest
from grpo_records import TrainingSequence
from spindle_batch import (
    K3_MAX,
    RATIO_CAP,
    LogprobGapTooLarge,
    StepDatums,
    capped_datums,
    check_logprob_match,
    chunks,
    datum_values,
    has_advantage,
    logprob_match,
    sequence_datum,
    step_datums,
    step_metrics,
    write_token_logprobs,
)


def sequence() -> TrainingSequence:
    """A prompt of 3 tokens, an answer of 2 with advantage 0.5, a tail of 1, an answer of 1 with
    advantage -1."""
    return TrainingSequence(
        input_ids=[1, 2, 3, 10, 11, 4, 12],
        kl_mask=[0, 0, 0, 1, 1, 0, 1],
        advantages=[0.0, 0.0, 0.0, 0.5, 0.5, 0.0, -1.0],
        sampler_logprobs=[0.0, 0.0, 0.0, -0.5, -0.25, 0.0, -1.0],
    )


def without_advantage() -> TrainingSequence:
    """A prompt of 2 tokens and an answer of 2 with advantage 0."""
    return TrainingSequence(
        input_ids=[1, 2, 20, 21],
        kl_mask=[0, 0, 1, 1],
        advantages=[0.0, 0.0, 0.0, 0.0],
        sampler_logprobs=[0.0, 0.0, -0.5, -0.5],
    )


def test_a_datum_predicts_each_next_token_with_its_logprob_and_scaled_advantage() -> None:
    datum = sequence_datum(sequence=sequence(), advantage_scale=0.5)

    assert datum.model_input.to_ints() == [1, 2, 3, 10, 11, 4]
    inputs = datum.loss_fn_inputs
    assert inputs["target_tokens"].tolist() == [2, 3, 10, 11, 4, 12]
    assert inputs["logprobs"].tolist() == pytest.approx([0.0, 0.0, -0.5, -0.25, 0.0, -1.0])
    assert inputs["advantages"].tolist() == pytest.approx([0.0, 0.0, 0.25, 0.25, 0.0, -0.5])


def test_a_sequence_with_only_zero_advantages_has_none() -> None:
    assert not has_advantage(sequence=without_advantage())
    assert has_advantage(sequence=sequence())


def test_chunks_keep_order_and_size() -> None:
    datums = [sequence_datum(sequence=sequence(), advantage_scale=1.0) for _ in range(5)]

    sizes = [len(chunk) for chunk in chunks(datums=datums, size=2)]

    assert sizes == [2, 2, 1]


def test_the_step_sends_only_advantaged_sequences_scaled_by_every_answer_token() -> None:
    """3 answer tokens in ``sequence`` and 2 in ``without_advantage``: each advantage is divided
    by 5, so the summed loss is the mean over all of the batch's answer tokens."""
    sent = step_datums(sequences=[without_advantage(), sequence()])

    assert sent.sequences == [sequence()]
    [datum] = sent.datums
    assert datum.loss_fn_inputs["advantages"].tolist() == pytest.approx(
        [0.0, 0.0, 0.1, 0.1, 0.0, -0.2]
    )


def test_a_batch_without_any_advantage_is_refused() -> None:
    with pytest.raises(ValueError, match="no answer token of the batch has a non-zero advantage"):
        step_datums(sequences=[without_advantage()])


class SentStep(NamedTuple):
    """The datums that a step sent, and the trainer's logprobs of their target tokens."""

    sent: StepDatums
    trainer: list[list[float]]


def sent_step() -> SentStep:
    """The datums of ``sequence`` and ``without_advantage``, and trainer logprobs that equal the
    sampler's on the first answer token, exceed it by log 2 on the second, and fall 1 below it
    on the third."""
    return SentStep(
        sent=step_datums(sequences=[without_advantage(), sequence()]),
        trainer=[[0.0, 0.0, -0.5, -0.25 + math.log(2.0), 0.0, -2.0]],
    )


def test_the_metrics_follow_the_importance_sampling_loss_and_k3_against_the_sampler() -> None:
    step = sent_step()

    metrics = step_metrics(
        sequences=[without_advantage(), sequence()],
        sent=step.sent,
        trainer_logprobs=step.trainer,
        grad_norm=0.5,
        seconds=3.0,
    )

    ratios = [1.0, 2.0, math.exp(-1.0)]
    scaled = [0.1, 0.1, -0.2]
    k3 = [0.0, math.log(2.0) - 0.5, math.exp(1.0) - 2.0]
    assert metrics.policy_loss == pytest.approx(
        -sum(ratio * advantage for ratio, advantage in zip(ratios, scaled, strict=True))
    )
    assert metrics.kl == pytest.approx(sum(k3) / 3)
    assert metrics.ratio_mean == pytest.approx(sum(ratios) / 3)
    assert metrics.ratio_max == pytest.approx(2.0)
    assert (metrics.ratio_capped_share, metrics.clamped_tokens) == (0.0, 0)
    assert (metrics.marked_tokens, metrics.advantaged_tokens, metrics.tokens) == (5, 3, 11)
    assert (metrics.grad_norm, metrics.seconds, metrics.peak_memory_gb) == (0.5, 3.0, None)


def test_a_k3_above_the_clamp_is_clamped_and_counted() -> None:
    far = [[0.0, 0.0, -20.0, -0.25, 0.0, -1.0]]

    metrics = step_metrics(
        sequences=[sequence()],
        sent=sent_step().sent,
        trainer_logprobs=far,
        grad_norm=0.5,
        seconds=1.0,
    )

    assert metrics.clamped_tokens == 1
    assert metrics.kl == pytest.approx(K3_MAX / 3)


def test_the_logprob_match_compares_only_tokens_with_an_advantage() -> None:
    step = sent_step()

    match = logprob_match(sent=step.sent, trainer_logprobs=step.trainer)

    assert match.tokens == 3
    assert match.mean_absolute_difference == pytest.approx((math.log(2.0) + 1.0) / 3)
    assert match.median_absolute_difference == pytest.approx(math.log(2.0))
    assert match.share_above_one == 0.0
    assert match.mean_trainer_minus_sampler == pytest.approx((math.log(2.0) - 1.0) / 3)
    assert match.max_absolute_difference == pytest.approx(1.0)
    assert math.log(2.0) < match.p999_absolute_difference <= 1.0


def test_a_match_past_a_limit_stops_the_step_and_an_equal_one_does_not() -> None:
    step = sent_step()
    sampler = datum_values(datum=step.sent.datums[0], key="logprobs")

    with pytest.raises(LogprobGapTooLarge, match="mean absolute"):
        check_logprob_match(match=logprob_match(sent=step.sent, trainer_logprobs=step.trainer))
    check_logprob_match(match=logprob_match(sent=step.sent, trainer_logprobs=[sampler]))


def test_the_cap_raises_only_answer_sampler_logprobs_more_than_log_cap_below_the_trainer() -> None:
    sent = sent_step().sent
    trainer = [[0.0, 0.0, -0.5, -0.25 + math.log(10.0), 5.0, -1.0]]

    capped = capped_datums(sent=sent, trainer_logprobs=trainer)

    raised = -0.25 + math.log(10.0) - math.log(RATIO_CAP)
    assert datum_values(datum=capped.datums[0], key="logprobs") == pytest.approx(
        [0.0, 0.0, -0.5, raised, 0.0, -1.0]
    )
    assert capped.sequences == sent.sequences


def test_the_token_file_holds_each_answer_tokens_logprobs_and_advantage(tmp_path: Path) -> None:
    step = sent_step()
    path = tmp_path / "token_logprobs.npz"

    write_token_logprobs(path=path, sent=step.sent, trainer_logprobs=step.trainer)

    saved = numpy.load(path)
    assert saved["datum"].tolist() == [0, 0, 0]
    assert saved["position"].tolist() == [2, 3, 5]
    assert saved["sampler"].tolist() == pytest.approx([-0.5, -0.25, -1.0])
    assert saved["trainer"].tolist() == pytest.approx([-0.5, -0.25 + math.log(2.0), -2.0])
    assert saved["advantage"].tolist() == pytest.approx([0.1, 0.1, -0.2])
