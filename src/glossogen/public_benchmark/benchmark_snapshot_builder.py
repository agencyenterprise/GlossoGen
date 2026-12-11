"""Building the benchmark snapshot from the runs being published.

Runs whose recorded knob values are identical form one setting. Within a setting,
the runs of one model, provider and reasoning effort form one row. Settings and
rows keep the order in which the manifest first names one of their runs.

Every run has to record the same glossogen commit and no uncommitted changes, so
the page describes one version of the code.
"""

from datetime import datetime
from typing import Any

import orjson

from glossogen.public_benchmark.benchmark_publish_refusal import PublishRefused
from glossogen.public_benchmark.benchmark_run_values import ValuedRun, model_result
from glossogen.public_benchmark.benchmark_setting_title import setting_title
from glossogen.public_benchmark.benchmark_snapshot_models import (
    BenchmarkSetting,
    BenchmarkSnapshot,
    ModelResult,
    SettingKnob,
)
from glossogen.public_benchmark.recorded_benchmark_run import (
    BenchmarkedModel,
    RecordedBenchmarkRun,
)


def build_snapshot(
    title: str, published_at: datetime, runs: list[RecordedBenchmarkRun]
) -> BenchmarkSnapshot:
    """Group ``runs`` into settings and rows, raising ``PublishRefused`` on mixed builds."""
    commit = recorded_commit(runs=runs)
    runs_by_setting: dict[tuple[str, bytes], list[RecordedBenchmarkRun]] = {}
    for run in runs:
        key = (run.run_id.scenario_name, _canonical_json(value=run.scenario_config))
        runs_by_setting.setdefault(key, []).append(run)
    configs_by_scenario: dict[str, list[dict[str, Any]]] = {}
    for setting_runs in runs_by_setting.values():
        first = setting_runs[0]
        configs_by_scenario.setdefault(first.run_id.scenario_name, []).append(first.scenario_config)
    settings = [
        _setting(runs=setting_runs, configs_by_scenario=configs_by_scenario)
        for setting_runs in runs_by_setting.values()
    ]
    return BenchmarkSnapshot(
        title=title, published_at=published_at, glossogen_commit=commit, settings=settings
    )


def recorded_commit(runs: list[RecordedBenchmarkRun]) -> str:
    """Return the one commit every run recorded, raising ``PublishRefused`` otherwise."""
    if not runs:
        raise PublishRefused(reasons=["the manifest lists no run"])
    reasons: list[str] = []
    commits: dict[str, list[str]] = {}
    for run in runs:
        run_text = run.run_id.as_text()
        if run.build is None or run.build.git_commit is None:
            reasons.append(f"{run_text}: the run recorded no glossogen commit")
            continue
        if run.build.has_uncommitted_changes is not False:
            reasons.append(
                f"{run_text}: the run was started from a checkout with uncommitted changes"
            )
            continue
        commits.setdefault(run.build.git_commit, []).append(run_text)
    if len(commits) > 1:
        described = "; ".join(
            f"{commit}: {', '.join(run_ids)}" for commit, run_ids in commits.items()
        )
        reasons.append(f"the runs recorded different glossogen commits: {described}")
    if reasons:
        raise PublishRefused(reasons=reasons)
    return next(iter(commits))


def _setting(
    runs: list[RecordedBenchmarkRun], configs_by_scenario: dict[str, list[dict[str, Any]]]
) -> BenchmarkSetting:
    """Return the setting that ``runs`` share, with its title and one row per model."""
    scenario_name = runs[0].run_id.scenario_name
    setting_knobs = _setting_knobs(
        config=runs[0].scenario_config, sibling_configs=configs_by_scenario[scenario_name]
    )
    return BenchmarkSetting(
        scenario_name=scenario_name,
        title=setting_title(scenario_name=scenario_name, setting_knobs=setting_knobs),
        setting_knobs=setting_knobs,
        models=_model_rows(runs=runs),
    )


def _model_rows(runs: list[RecordedBenchmarkRun]) -> list[ModelResult]:
    """Return one row per model, provider and reasoning effort, in manifest order."""
    runs_by_model: dict[BenchmarkedModel, list[ValuedRun]] = {}
    for run in runs:
        runs_by_model.setdefault(run.played, []).append(
            ValuedRun(run_id=run.run_id.as_text(), values=run.values)
        )
    return [
        model_result(
            model=played.model,
            provider=played.provider,
            thinking=played.thinking,
            runs=valued_runs,
        )
        for played, valued_runs in runs_by_model.items()
    ]


def _setting_knobs(
    config: dict[str, Any], sibling_configs: list[dict[str, Any]]
) -> list[SettingKnob]:
    """Return the knobs whose values differ between this scenario's settings, in name order."""
    names = sorted({name for sibling in sibling_configs for name in sibling})
    knobs: list[SettingKnob] = []
    for name in names:
        values = {_canonical_json(value=sibling.get(name)) for sibling in sibling_configs}
        if len(values) > 1:
            knobs.append(
                SettingKnob(name=name, value=_canonical_json(value=config.get(name)).decode())
            )
    return knobs


def _canonical_json(value: Any) -> bytes:
    """Serialize ``value`` with sorted keys, so equal configs serialize equally."""
    return orjson.dumps(value, option=orjson.OPT_SORT_KEYS)
