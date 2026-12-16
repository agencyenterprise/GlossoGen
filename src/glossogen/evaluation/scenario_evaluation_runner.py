"""Runs a scenario's configured metrics against a simulation log and writes the report.

This is platform logic that operates on a :class:`SimulationScenario` rather than
scenario-specific behaviour: it loads the JSONL event log, resolves the requested
metric names against the generic metric registry, runs each metric, and merges the
results (and provider cost) into the on-disk evaluation report.
"""

import logging
from pathlib import Path

from glossogen.evaluation.metric_core.metric_execution_error import MetricExecutionError
from glossogen.evaluation.metric_core.metric_registry import available_metrics
from glossogen.evaluation.reports.evaluation_report import (
    EvaluationReport,
    load_report,
    merge_evaluation_costs,
    merge_measurements,
    write_report,
)
from glossogen.llm.judge_cost import compute_evaluation_cost
from glossogen.llm.pydantic_ai_judge_provider import create_judge_provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.run_storage.event_log_reader import (
    extract_agent_configs,
    extract_simulation_id,
    load_events,
)
from glossogen.scenario_contract.measurement import Measurement, repeated_round_numbers
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenario_contract.protocol import SimulationScenario

logger = logging.getLogger(__name__)


async def run_scenario_evaluation(
    scenario: SimulationScenario,
    log_path: Path,
    metric_names: list[str],
    report_path: Path,
    model: str,
    provider_name: str,
    inference_provider: str | None,
    judge_settings: JudgeModelSettings,
    options: MetricRunOptions,
) -> EvaluationReport:
    """Run the requested metrics against a simulation log and write the report."""
    events = await load_events(log_path=log_path)
    agent_configs = extract_agent_configs(events=events)
    simulation_id = extract_simulation_id(events=events)
    provider = create_judge_provider(
        provider_name=provider_name,
        model=model,
        inference_provider=inference_provider,
        settings=judge_settings,
    )

    registry: dict[str, type[Metric]] = available_metrics(scenario_cls=type(scenario))
    for metric_name in metric_names:
        if metric_name in registry:
            continue
        available = ", ".join(sorted(registry.keys()))
        raise ValueError(f"Unknown metric: '{metric_name}'. Available: {available}")

    new_measurements: list[Measurement] = []
    failed_metrics: list[str] = []
    for metric_name in metric_names:
        metric = registry[metric_name]()
        logger.info("Running metric: %s", metric_name)
        try:
            measurements = await metric.compute(
                events=events,
                agent_configs=agent_configs,
                scenario=scenario,
                llm_provider=provider,
                run_dir=log_path.parent,
                options=options,
            )
            reject_repeated_rounds(measurements=measurements)
        except Exception:
            logger.exception("Metric %s failed; continuing with remaining metrics", metric_name)
            failed_metrics.append(metric_name)
            continue
        for measurement in measurements:
            logger.info(
                "Metric %s finished: %s score=%.3f (%s)",
                metric_name,
                measurement.metric_name,
                measurement.score,
                measurement.score_unit,
            )
        new_measurements.extend(measurements)
    if failed_metrics:
        logger.error(
            "%d metric(s) failed: %s — the report will still be written with "
            "the metrics that succeeded, then evaluation will exit non-zero",
            len(failed_metrics),
            ", ".join(failed_metrics),
        )

    invocation_cost = compute_evaluation_cost(
        usage=provider.get_accumulated_usage(),
        model=model,
        provider_name=provider_name,
        model_settings=judge_settings,
    )

    attempted_metric_names = set(metric_names)
    existing_report = await load_report(report_path=report_path)
    if existing_report is None:
        merged = new_measurements
        cumulative_cost = invocation_cost
    else:
        merged = merge_measurements(
            existing=existing_report.measurements,
            new=new_measurements,
            attempted_metric_names=attempted_metric_names,
        )
        cumulative_cost = merge_evaluation_costs(
            existing=existing_report.evaluation_cost,
            new=invocation_cost,
        )
    report = EvaluationReport(
        simulation_id=simulation_id,
        scenario_name=scenario.name(),
        measurements=merged,
        evaluation_cost=cumulative_cost,
    )
    await write_report(report=report, report_path=report_path)

    # Report first, then fail. Writing the report keeps the results of every
    # metric that did succeed, while raising ensures the process exits non-zero
    # instead of presenting a partial report as a complete one.
    if failed_metrics:
        raise MetricExecutionError(
            failed_metric_names=failed_metrics,
            report_path=str(report_path),
        )
    return report


def reject_repeated_rounds(measurements: list[Measurement]) -> None:
    """Raise when a measurement lists a round more than once in ``per_round``.

    ``per_round`` holds one observation per judged round, so a repeated round
    would count twice in anything that reads its length or sums its values.
    """
    for measurement in measurements:
        repeated = repeated_round_numbers(measurement=measurement)
        if repeated:
            raise ValueError(
                f"{measurement.metric_name} lists rounds {repeated} more than once in per_round"
            )
