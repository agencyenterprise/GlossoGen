"""Publishing the public benchmark: what it refuses, and the values it computes.

Each test writes finished, evaluated runs into ``tmp_path`` and publishes them to a
filesystem store there, so nothing outside the test's folder is read or written.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from glossogen.models.glossogen_build import GlossogenBuild
from glossogen.public_benchmark.benchmark_manifest import parse_manifest
from glossogen.public_benchmark.benchmark_publication import publish_benchmark
from glossogen.public_benchmark.benchmark_publish_refusal import PublishRefused
from glossogen.public_benchmark.benchmark_run_id import PublishedRunId
from glossogen.public_benchmark.benchmark_setting_title import setting_title
from glossogen.public_benchmark.benchmark_snapshot_models import BenchmarkSnapshot, SettingKnob
from glossogen.public_benchmark.filesystem_benchmark_store import FilesystemBenchmarkStore
from tests.fakes.benchmark_runs import (
    ALL_METRICS,
    COMMIT,
    MEAN_CHARS_PER_MESSAGE,
    BenchmarkRun,
    a_benchmark_run,
    write_benchmark_run,
)

PUBLISHED_AT = datetime(2026, 12, 11, tzinfo=UTC)


async def publish(tmp_path: Path, runs: list[BenchmarkRun]) -> BenchmarkSnapshot:
    """Write ``runs``, list them in a manifest in that order, and publish them."""
    runs_dir = tmp_path / "runs"
    for run in runs:
        write_benchmark_run(runs_dir=runs_dir, run=run)
    manifest_path = tmp_path / "manifest.txt"
    manifest_path.write_text("\n".join(run.run_id() for run in runs) + "\n", encoding="utf-8")
    return await publish_benchmark(
        runs_dir=runs_dir,
        manifest_path=manifest_path,
        title="Benchmark",
        published_at=PUBLISHED_AT,
        store=FilesystemBenchmarkStore(root=tmp_path / "store"),
    )


async def refusal_reasons(tmp_path: Path, runs: list[BenchmarkRun]) -> list[str]:
    """Publish ``runs`` and return the reasons it was refused, failing if it was not."""
    with pytest.raises(PublishRefused) as refusal:
        await publish(tmp_path=tmp_path, runs=runs)
    assert not (tmp_path / "store").exists(), "a refused publish must upload nothing"
    return refusal.value.reasons


async def test_a_model_row_averages_its_runs(tmp_path: Path) -> None:
    first = a_benchmark_run(run_number="100", model="claude-opus-5-5")
    second = first._replace(
        run_number="101", round_wins=[False, False, True], round_chars=[50.0, 50.0, 500.0]
    )

    snapshot = await publish(tmp_path=tmp_path, runs=[first, second])

    assert snapshot.glossogen_commit == COMMIT
    [setting] = snapshot.settings
    [row] = setting.models
    assert (row.model, row.provider, row.thinking) == ("claude-opus-5-5", "anthropic", "low")
    assert (row.display_name, row.maker) == ("Claude Opus 5.5", "Anthropic")
    assert [(run.run_id, run.rounds_solved, run.rounds_judged) for run in row.runs] == [
        ("veyru/100", 2, 3),
        ("veyru/101", 1, 3),
    ]
    assert row.round_success == pytest.approx((2 / 3 + 1 / 3) / 2)
    assert row.mean_chars_per_message == pytest.approx(MEAN_CHARS_PER_MESSAGE)
    assert row.mean_chars_per_round == pytest.approx((700 / 3 + 600 / 3) / 2)
    # The solved rounds of both runs, pooled: 100 and 200 from the first, 500 from the second.
    assert row.chars_per_solved_round == pytest.approx((100 + 200 + 500) / 3)


async def test_a_model_that_won_no_round_has_no_chars_per_solved_round(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="claude-haiku-5-5")._replace(
        round_wins=[False, False, False]
    )

    snapshot = await publish(tmp_path=tmp_path, runs=[run])

    [row] = snapshot.settings[0].models
    assert row.round_success == 0.0
    assert row.chars_per_solved_round is None


async def test_runs_with_different_knob_values_form_separate_settings(tmp_path: Path) -> None:
    short = a_benchmark_run(run_number="100", model="gpt-6.2-sol")
    long = short._replace(
        run_number="101", scenario_config={"round_time_budget_seconds": 300, "seed": 42}
    )
    other_model = short._replace(run_number="102", model="claude-opus-5-5")

    snapshot = await publish(tmp_path=tmp_path, runs=[short, long, other_model])

    assert [
        [(knob.name, knob.value) for knob in setting.setting_knobs] for setting in snapshot.settings
    ] == [[("round_time_budget_seconds", "150")], [("round_time_budget_seconds", "300")]]
    assert [setting.title for setting in snapshot.settings] == [
        "Veyru · Budget: 150 characters per round",
        "Veyru · Budget: 300 characters per round",
    ]
    assert [row.model for row in snapshot.settings[0].models] == ["gpt-6.2-sol", "claude-opus-5-5"]
    assert [row.model for row in snapshot.settings[1].models] == ["gpt-6.2-sol"]


async def test_a_model_missing_from_the_display_name_table_shows_its_id(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="acme/unlisted-1")

    snapshot = await publish(tmp_path=tmp_path, runs=[run])

    [row] = snapshot.settings[0].models
    assert (row.display_name, row.maker) == ("acme/unlisted-1", None)


def test_a_setting_title_names_the_scenario_and_each_knob_in_words() -> None:
    assert setting_title(scenario_name="spot_the_intersection", setting_knobs=[]) == (
        "Spot the intersection"
    )
    assert (
        setting_title(
            scenario_name="veyru",
            setting_knobs=[
                SettingKnob(name="round_time_budget_seconds", value="-1"),
                SettingKnob(name="link_medium", value='"canvas"'),
                SettingKnob(name="easy_round_numbers", value="[1,2]"),
            ],
        )
        == "Veyru · No character budget · link_medium: canvas · easy_round_numbers: [1,2]"
    )


async def test_a_two_team_run_is_read_with_its_judged_teams_metric_names(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="gpt-6.2-sol")._replace(
        scenario_name="spot_the_intersection", team_id="team_a"
    )

    snapshot = await publish(tmp_path=tmp_path, runs=[run])

    [row] = snapshot.settings[0].models
    assert row.runs[0].run_id == "spot_the_intersection/100"
    assert row.round_success == pytest.approx(2 / 3)


async def test_publishing_uploads_every_log_and_the_snapshot(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="gpt-6.2-sol")

    snapshot = await publish(tmp_path=tmp_path, runs=[run])

    store = FilesystemBenchmarkStore(root=tmp_path / "store")
    assert await store.read_snapshot() == snapshot
    stored_log = await store.read_event_log(
        run_id=PublishedRunId(scenario_name="veyru", run_number="100")
    )
    assert stored_log == (tmp_path / "runs" / "veyru" / "100" / "veyru.jsonl").read_bytes()


async def test_an_unfinished_run_is_refused(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="gpt-6.2-sol")._replace(finished=False)

    reasons = await refusal_reasons(tmp_path=tmp_path, runs=[run])

    assert reasons == ["veyru/100: the run has not finished: its log has no simulation_ended event"]


async def test_a_run_without_chars_per_message_counts_in_every_value_but_that_one(
    tmp_path: Path,
) -> None:
    measured = a_benchmark_run(run_number="100", model="gpt-6.2-sol")
    silent = measured._replace(
        run_number="101",
        round_wins=[False, False, False],
        reported_metrics=ALL_METRICS - {"mean_chars_per_message"},
    )

    snapshot = await publish(tmp_path=tmp_path, runs=[measured, silent])

    [row] = snapshot.settings[0].models
    assert row.mean_chars_per_message == pytest.approx(MEAN_CHARS_PER_MESSAGE)
    assert row.round_success == pytest.approx((2 / 3 + 0) / 2)
    assert [run.run_id for run in row.runs] == ["veyru/100", "veyru/101"]


async def test_a_model_with_no_chars_per_message_in_any_run_has_none(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="gpt-6.2-sol")._replace(
        reported_metrics=ALL_METRICS - {"mean_chars_per_message"}
    )

    snapshot = await publish(tmp_path=tmp_path, runs=[run])

    assert snapshot.settings[0].models[0].mean_chars_per_message is None


async def test_a_run_whose_report_lacks_a_metric_is_refused(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="gpt-6.2-sol")._replace(
        reported_metrics=ALL_METRICS - {"mean_chars_per_round"}
    )

    reasons = await refusal_reasons(tmp_path=tmp_path, runs=[run])

    assert reasons == ["veyru/100: the evaluation report has no mean_chars_per_round measurement"]


async def test_runs_recorded_on_different_commits_are_refused(tmp_path: Path) -> None:
    first = a_benchmark_run(run_number="100", model="gpt-6.2-sol")
    second = first._replace(
        run_number="101",
        build=GlossogenBuild(version="0.33.2", git_commit="0" * 40, has_uncommitted_changes=False),
    )

    reasons = await refusal_reasons(tmp_path=tmp_path, runs=[first, second])

    assert len(reasons) == 1
    assert reasons[0].startswith("the runs recorded different glossogen commits")
    assert "veyru/100" in reasons[0] and "veyru/101" in reasons[0]


async def test_a_run_from_a_dirty_checkout_is_refused(tmp_path: Path) -> None:
    run = a_benchmark_run(run_number="100", model="gpt-6.2-sol")._replace(
        build=GlossogenBuild(version="0.33.2", git_commit=COMMIT, has_uncommitted_changes=True)
    )

    reasons = await refusal_reasons(tmp_path=tmp_path, runs=[run])

    assert reasons == ["veyru/100: the run was started from a checkout with uncommitted changes"]


async def test_every_refused_run_is_reported_at_once(tmp_path: Path) -> None:
    unfinished = a_benchmark_run(run_number="100", model="gpt-6.2-sol")._replace(finished=False)
    unevaluated = a_benchmark_run(run_number="101", model="gpt-6.2-sol")._replace(
        reported_metrics=frozenset()
    )

    reasons = await refusal_reasons(tmp_path=tmp_path, runs=[unfinished, unevaluated])

    assert [reason.split(":")[0] for reason in reasons] == ["veyru/100", "veyru/101"]


def test_the_manifest_skips_comments_and_refuses_bad_or_repeated_lines() -> None:
    assert parse_manifest(text="# cohort\n\nveyru/100\n spot_the_intersection/7 \n") == [
        PublishedRunId(scenario_name="veyru", run_number="100"),
        PublishedRunId(scenario_name="spot_the_intersection", run_number="7"),
    ]
    with pytest.raises(PublishRefused) as refusal:
        parse_manifest(text="veyru/100\nveyru/100\n../etc/passwd\nveyru\n")
    assert [reason.split(":")[0] for reason in refusal.value.reasons] == [
        "manifest line 2",
        "manifest line 3",
        "manifest line 4",
    ]
