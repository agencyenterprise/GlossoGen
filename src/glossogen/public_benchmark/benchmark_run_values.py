"""The values one run contributes to the benchmark, and their average over a model's runs.

A run's values come from its evaluation report: the ``round_success``,
``mean_chars_per_message`` and ``mean_chars_per_round`` measurements of the team
its scenario judged, named with that team's suffix when the run has teams. The
characters sent in each round the team solved come from the ``mean_chars_per_round``
per-round values of the rounds whose ``round_success`` per-round value is 1.

``mean_chars_per_message`` has no measurement when the team's channel carried no
message, so a run may lack it. A model's characters per message averages only the
runs that have one.
"""

from statistics import fmean
from typing import NamedTuple

from pydantic_ai.settings import ThinkingLevel

from glossogen.evaluation.metrics.mcm_metric import MCMMetric
from glossogen.evaluation.metrics.mcr_metric import MCRMetric
from glossogen.evaluation.metrics.round_success_metric import RoundSuccessMetric
from glossogen.model_catalog.model_display_names import model_display_name
from glossogen.public_benchmark.benchmark_publish_refusal import RunRefused
from glossogen.public_benchmark.benchmark_snapshot_models import ModelResult, PublishedRun
from glossogen.scenario_contract.measurement import Measurement
from glossogen.scenario_contract.team_metric_name import team_metric_name

SOLVED_ROUND_VALUE = 1.0
"""The ``round_success`` per-round value of a round the scenario recorded as a success."""


class RunValues(NamedTuple):
    """What one run contributes to its model's row.

    ``solved_round_chars`` holds the characters sent in each round the team solved.
    ``mean_chars_per_message`` is ``None`` when the report has no such measurement.
    """

    round_success: float
    mean_chars_per_message: float | None
    mean_chars_per_round: float
    solved_round_chars: list[float]
    rounds_solved: int
    rounds_judged: int


class ValuedRun(NamedTuple):
    """A run's id and the values it contributes."""

    run_id: str
    values: RunValues


def run_values(measurements: list[Measurement], team_id: str | None) -> RunValues:
    """Read a run's values from its report's measurements for the team ``team_id``.

    Raises ``RunRefused`` when the round success or characters-per-round
    measurement is missing, or when a round the team solved has no
    characters-per-round value.
    """
    by_name = {measurement.metric_name: measurement for measurement in measurements}
    round_success = _required(
        by_name=by_name, name=team_metric_name(base=RoundSuccessMetric.name, team_id=team_id)
    )
    chars_per_message = by_name.get(team_metric_name(base=MCMMetric.name, team_id=team_id))
    chars_per_round = _required(
        by_name=by_name, name=team_metric_name(base=MCRMetric.name, team_id=team_id)
    )
    solved_rounds = [
        observation.round_number
        for observation in round_success.per_round
        if observation.value == SOLVED_ROUND_VALUE
    ]
    chars_by_round = {
        observation.round_number: observation.value for observation in chars_per_round.per_round
    }
    unmeasured = [
        round_number for round_number in solved_rounds if round_number not in chars_by_round
    ]
    if unmeasured:
        raise RunRefused(
            f"{chars_per_round.metric_name} has no value for the solved rounds {unmeasured}"
        )
    return RunValues(
        round_success=round_success.score,
        mean_chars_per_message=_score_or_none(measurement=chars_per_message),
        mean_chars_per_round=chars_per_round.score,
        solved_round_chars=[chars_by_round[round_number] for round_number in solved_rounds],
        rounds_solved=len(solved_rounds),
        rounds_judged=len(round_success.per_round),
    )


def _score_or_none(measurement: Measurement | None) -> float | None:
    """Return the measurement's score, or ``None`` when there is no measurement."""
    if measurement is None:
        return None
    return measurement.score


def _required(by_name: dict[str, Measurement], name: str) -> Measurement:
    """Return the measurement called ``name``, raising ``RunRefused`` when the report lacks it."""
    measurement = by_name.get(name)
    if measurement is None:
        raise RunRefused(f"the evaluation report has no {name} measurement")
    return measurement


def model_result(
    model: str, provider: str, thinking: ThinkingLevel | None, runs: list[ValuedRun]
) -> ModelResult:
    """Average a model's runs in one setting into its row on the page."""
    solved_round_chars = [chars for run in runs for chars in run.values.solved_round_chars]
    names = model_display_name(model=model)
    return ModelResult(
        model=model,
        provider=provider,
        display_name=names.display_name,
        maker=names.maker,
        thinking=thinking,
        runs=[
            PublishedRun(
                run_id=run.run_id,
                rounds_solved=run.values.rounds_solved,
                rounds_judged=run.values.rounds_judged,
            )
            for run in runs
        ],
        round_success=mean_or_none(values=[run.values.round_success for run in runs]),
        mean_chars_per_message=mean_or_none(
            values=[
                run.values.mean_chars_per_message
                for run in runs
                if run.values.mean_chars_per_message is not None
            ]
        ),
        mean_chars_per_round=mean_or_none(values=[run.values.mean_chars_per_round for run in runs]),
        chars_per_solved_round=mean_or_none(values=solved_round_chars),
    )


def mean_or_none(values: list[float]) -> float | None:
    """Return the mean of ``values``, or ``None`` when there are none."""
    if not values:
        return None
    return fmean(values)
