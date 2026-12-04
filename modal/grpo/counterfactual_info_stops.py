"""The stops of a ``counterfactual_info`` run, read from its ``steps.jsonl``.

After each step, the loop stops a ``counterfactual_info`` run when one of these holds:

- the rounds won were below LOW_WIN_SHARE of the rounds played in each of the last
  LOW_WIN_STEPS steps;
- the step's moves per player-round were above MAX_MOVES_PER_PLAYER_ROUND;
- after step BONUS_CHECK_STEP: the mean information bonus over BONUS_LATER_STEPS is not more
  than BONUS_MIN_RISE bits above the mean over BONUS_BASELINE_STEPS;
- after step GAP_CHECK_STEP: the mean mixed-pair gap over GAP_STEPS is MIN_GAP or below.

Run it as a script to print each check's numbers for a run:

    uv run --no-sync python modal/grpo/counterfactual_info_stops.py <records dir>/<run>/steps.jsonl
"""

import argparse
import json
import statistics
from pathlib import Path
from typing import NamedTuple

LOW_WIN_SHARE = 0.08
LOW_WIN_STEPS = 3
MAX_MOVES_PER_PLAYER_ROUND = 150.0
BONUS_CHECK_STEP = 7
BONUS_BASELINE_STEPS = range(0, 2)
BONUS_LATER_STEPS = range(4, 8)
BONUS_MIN_RISE = 0.03
GAP_CHECK_STEP = 15
GAP_STEPS = range(12, 16)
MIN_GAP = 0.02


class StepTrend(NamedTuple):
    """The numbers of one recorded step that the stops read."""

    step: int
    win_share: float
    moves_per_player_round: float
    mean_bonus: float
    mixed_pair_gap: float


class BonusCheck(NamedTuple):
    """The mean bonus over the later steps, and the bar it has to pass: the mean over the
    baseline steps plus BONUS_MIN_RISE."""

    later_mean: float
    bar: float


def step_trends(*, steps_path: Path) -> list[StepTrend]:
    """Each step that ``steps.jsonl`` records, in order; raises on a step not scored with
    ``counterfactual_info``."""
    trends: list[StepTrend] = []
    for line in steps_path.read_text().splitlines():
        record = json.loads(line)
        summary = record.get("counterfactual_info")
        if summary is None:
            raise ValueError(f"step {record['step']} was not scored with counterfactual_info")
        trends.append(
            StepTrend(
                step=record["step"],
                win_share=record["won"] / max(1, record["rounds"]),
                moves_per_player_round=record["moves_per_player_round"],
                mean_bonus=summary["mean_bonus"],
                mixed_pair_gap=summary["mixed_pair_gap"],
            )
        )
    return trends


def bonus_check(*, trends: list[StepTrend]) -> BonusCheck:
    """The bonus check over the recorded steps; raises when one of its steps is missing."""
    by_step = {trend.step: trend.mean_bonus for trend in trends}
    baseline = [by_step[step] for step in BONUS_BASELINE_STEPS]
    later = [by_step[step] for step in BONUS_LATER_STEPS]
    return BonusCheck(
        later_mean=statistics.fmean(later),
        bar=statistics.fmean(baseline) + BONUS_MIN_RISE,
    )


def gap_mean(*, trends: list[StepTrend]) -> float:
    """The mean mixed-pair gap over GAP_STEPS; raises when one of them is missing."""
    by_step = {trend.step: trend.mixed_pair_gap for trend in trends}
    return statistics.fmean(by_step[step] for step in GAP_STEPS)


def span(*, steps: range) -> str:
    """A range of steps as text, such as ``4-7``."""
    return f"{steps[0]}-{steps[-1]}"


def stop_reason(*, trends: list[StepTrend]) -> str | None:
    """Why the run stops after its last recorded step, or None when it goes on."""
    last = trends[-1]
    recent = trends[-LOW_WIN_STEPS:]
    if len(recent) == LOW_WIN_STEPS and all(t.win_share < LOW_WIN_SHARE for t in recent):
        steps = f"{recent[0].step}-{last.step}"
        return f"wins below {LOW_WIN_SHARE:.0%} of rounds in each of steps {steps}"
    if last.moves_per_player_round > MAX_MOVES_PER_PLAYER_ROUND:
        return f"{last.moves_per_player_round:.1f} moves per player-round in step {last.step}"
    if last.step == BONUS_CHECK_STEP:
        check = bonus_check(trends=trends)
        if check.later_mean <= check.bar:
            return (
                f"mean bonus {check.later_mean:+.4f} over steps {span(steps=BONUS_LATER_STEPS)} "
                f"is not above {check.bar:+.4f}"
            )
    if last.step == GAP_CHECK_STEP and gap_mean(trends=trends) <= MIN_GAP:
        return (
            f"mean mixed-pair gap {gap_mean(trends=trends):+.4f} over steps "
            f"{span(steps=GAP_STEPS)} is not above {MIN_GAP:+.4f}"
        )
    return None


def print_checks(*, trends: list[StepTrend]) -> None:
    """Print each step's numbers, the checks that the recorded steps allow, and the stop."""
    for trend in trends:
        print(
            f"step {trend.step}: wins {trend.win_share:.3f}, "
            f"{trend.moves_per_player_round:.1f} moves per player-round, "
            f"bonus {trend.mean_bonus:+.4f} bits, mixed-pair gap {trend.mixed_pair_gap:+.4f}"
        )
    recorded = {trend.step for trend in trends}
    if recorded.issuperset(BONUS_LATER_STEPS):
        check = bonus_check(trends=trends)
        print(
            f"bonus over steps {span(steps=BONUS_LATER_STEPS)} {check.later_mean:+.4f}, "
            f"bar {check.bar:+.4f}"
        )
    if recorded.issuperset(GAP_STEPS):
        print(f"mixed-pair gap over steps {span(steps=GAP_STEPS)} {gap_mean(trends=trends):+.4f}")
    print(f"stop after step {trends[-1].step}: {stop_reason(trends=trends)}")


def main() -> None:
    """Print the checks of the ``steps.jsonl`` that the command line names."""
    root = argparse.ArgumentParser(
        description="Print the stop checks of a counterfactual_info run."
    )
    root.add_argument("steps", type=Path, help="a run's steps.jsonl")
    print_checks(trends=step_trends(steps_path=root.parse_args().steps))


if __name__ == "__main__":
    main()
