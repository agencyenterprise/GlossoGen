"""`glossogen export`, from the arguments through to the files on disk.

The command reads the runs directory directly, with no server and no database, so
these drive it end to end against a run directory built in a temp dir.

Driven through `main` with a patched `sys.argv`, the way the other command tests
are, because the argument parsing and the exit code are part of what is being
checked. A zero exit is the absence of a raise rather than `SystemExit(0)`.

The `--status` assertions are behavioural on purpose: that field reached the
selection model and was then ignored, so what is worth pinning is that the flag
changes which runs come out.
"""

import csv
import zipfile
from pathlib import Path

import orjson
import pyarrow.parquet as pq
import pytest

from glossogen.cli.cli_entry import main
from glossogen.models.event import RunStatus, SimulationEnded, SimulationStarted

SCENARIO = "veyru"
FINISHED = "1777638061"
RUNNING = "1777638099"


# The two runs differ on this knob, which is what `--knob` selects between.
BUDGETS: dict[str, int] = {FINISHED: 800, RUNNING: 150}


def started_event(run_id: str) -> SimulationStarted:
    """The first line of a run's event log, carrying the knobs it ran with."""
    return SimulationStarted(
        round_number=0,
        run_id=run_id,
        scenario_name=SCENARIO,
        scenario_description="A scenario",
        channel_ids=["link"],
        provider="anthropic",
        scenario_config={
            "round_count": 15,
            "postmortem_enabled": False,
            "round_time_budget_seconds": BUDGETS[run_id],
            "judge_model": "claude-haiku-4-5-20251001",
        },
    )


ENDED_EVENT = SimulationEnded(
    round_number=15,
    reason=RunStatus.SCENARIO_COMPLETE,
    total_messages=81,
    total_cost_usd=1.25,
)

REPORT: dict[str, object] = {
    "simulation_id": "sim-1",
    "scenario_name": SCENARIO,
    "measurements": [
        {
            "metric_name": "round_success",
            "score": 0.6,
            "score_unit": "fraction of rounds",
            "summary": "9 of 15",
            "per_round": [{"round_number": 1, "value": 1.0, "note": "ok"}],
            "per_agent": [],
        }
    ],
    "evaluation_cost": {
        "usage": {
            "input_tokens": 1,
            "output_tokens": 1,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
        "estimated_cost_usd": 0.01,
        "model": "claude-haiku-4-5-20251001",
        "provider_name": "anthropic",
    },
}


def write_run(runs_dir: Path, run_dir_name: str, finished: bool) -> None:
    """Write one run directory, finished or still running."""
    run_dir = runs_dir / SCENARIO / run_dir_name
    run_dir.mkdir(parents=True)
    events = [started_event(run_id=run_dir_name).model_dump_json().encode()]
    if finished:
        events.append(ENDED_EVENT.model_dump_json().encode())
        (run_dir / f"{SCENARIO}_report.json").write_bytes(orjson.dumps(REPORT))
    (run_dir / f"{SCENARIO}.jsonl").write_bytes(b"\n".join(events) + b"\n")
    (run_dir / "labels.json").write_bytes(orjson.dumps(["baseline_oss", "budget=800"]))
    (run_dir / f"{SCENARIO}_debug.jsonl").write_text("noise\n")


@pytest.fixture(name="runs_dir")
def runs_dir_fixture(tmp_path: Path) -> Path:
    """A runs directory holding one finished, evaluated run and one still running."""
    runs_dir = tmp_path / "runs"
    write_run(runs_dir=runs_dir, run_dir_name=FINISHED, finished=True)
    write_run(runs_dir=runs_dir, run_dir_name=RUNNING, finished=False)
    return runs_dir


def export(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Run `glossogen export` with the given flags."""
    monkeypatch.setattr("sys.argv", ["glossogen", "export", *argv])
    main()


def rows_of(path: Path) -> list[dict[str, str]]:
    """Read a written CSV back."""
    return list(csv.DictReader(path.open(newline="")))


# --- the selection contract -----------------------------------------------------


def test_naming_runs_and_filtering_at_once_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two forms answer different questions, so combining them has no meaning."""
    with pytest.raises(SystemExit):
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--run-id",
                f"{SCENARIO}/{FINISHED}",
                "--label",
                "baseline_oss",
            ],
            monkeypatch,
        )


def test_a_knob_condition_narrows_the_export(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI applies `--knob`, rather than exporting everything and ignoring it.

    The CLI reaches the selection resolver from a filesystem walk, with no
    listing in front of it, so a filter the resolver does not implement is one
    the CLI silently widens past.
    """
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--knob",
            "round_time_budget_seconds>=200",
        ],
        monkeypatch,
    )

    assert [row["run_id"] for row in rows_of(out / "run_level.csv")] == [f"{SCENARIO}/{FINISHED}"]


def test_the_other_side_of_a_knob_condition_selects_the_other_run(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pins that the condition is read, not that it happens to keep one run."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--knob",
            "round_time_budget_seconds<200",
        ],
        monkeypatch,
    )

    assert [row["run_id"] for row in rows_of(out / "run_level.csv")] == [f"{SCENARIO}/{RUNNING}"]


def test_knob_conditions_are_and_matched(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two conditions that cannot both hold narrow to nothing.

    An empty selection is already an error in this command, so the exit is what
    says the second condition was applied rather than ignored.
    """
    with pytest.raises(SystemExit, match="matches no runs"):
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--knob",
                "round_time_budget_seconds>=200",
                "--knob",
                "round_time_budget_seconds<200",
            ],
            monkeypatch,
        )


def test_a_string_knob_condition_matches_case_insensitively(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both runs record the same judge, so the condition keeps both or neither."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--knob",
            "judge_model=CLAUDE-HAIKU-4-5-20251001",
        ],
        monkeypatch,
    )

    assert len(rows_of(out / "run_level.csv")) == 2


def test_a_malformed_knob_condition_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused at the selection, rather than dropped and exported wider."""
    with pytest.raises(SystemExit, match="carries no operator"):
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--knob",
                "roundcount15",
            ],
            monkeypatch,
        )


def test_a_knob_value_that_cannot_be_compared_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Matching nothing would exit with "matches no runs" and hide the typo."""
    with pytest.raises(SystemExit) as refusal:
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--knob",
                "round_count>=lots",
            ],
            monkeypatch,
        )

    message = str(refusal.value)
    assert "round_count>=lots" in message
    assert "a number" in message
    assert not (tmp_path / "out").exists()


def test_a_knob_condition_counts_as_a_filter(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So naming runs and filtering by knob at once is refused like the other flags."""
    with pytest.raises(SystemExit):
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--run-id",
                f"{SCENARIO}/{FINISHED}",
                "--knob",
                "round_count=15",
            ],
            monkeypatch,
        )


def test_status_counts_as_a_filter(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It narrows the same way the others do, so it cannot be mixed with ids either."""
    with pytest.raises(SystemExit):
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--run-id",
                f"{SCENARIO}/{FINISHED}",
                "--status",
                "scenario_complete",
            ],
            monkeypatch,
        )


def test_naming_one_run_exports_only_that_run(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The form the checkbox list produces."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--frames",
            "run_level",
            "--run-id",
            f"{SCENARIO}/{FINISHED}",
        ],
        monkeypatch,
    )
    assert [row["run_id"] for row in rows_of(out / "run_level.csv")] == [f"{SCENARIO}/{FINISHED}"]


def test_a_run_id_that_does_not_exist_exits_naming_it(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command exits non-zero and names the id, so a script can react to it."""
    with pytest.raises(SystemExit) as raised:
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--run-id",
                f"{SCENARIO}/999",
            ],
            monkeypatch,
        )
    assert f"{SCENARIO}/999" in str(raised.value)


def test_no_filters_exports_every_run(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No filters means every run, including the one still going."""
    out = tmp_path / "out"
    export(["--runs-dir", str(runs_dir), "--out", str(out), "--frames", "run_level"], monkeypatch)
    assert len(rows_of(out / "run_level.csv")) == 2


def test_the_status_flag_narrows_to_finished_runs(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exporting only what finished is the reason the flag exists."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--frames",
            "run_level",
            "--status",
            "scenario_complete",
        ],
        monkeypatch,
    )
    assert [row["run_id"] for row in rows_of(out / "run_level.csv")] == [f"{SCENARIO}/{FINISHED}"]


def test_a_file_as_out_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The export writes into a folder, so a file at --out stops it."""
    out = tmp_path / "out.csv"
    out.write_text("kept\n")
    with pytest.raises(SystemExit, match="is a file"):
        export(["--runs-dir", str(runs_dir), "--out", str(out)], monkeypatch)
    assert out.read_text() == "kept\n"


def test_a_filter_matching_nothing_exits_rather_than_writing(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty export is a mistake worth stopping on, not a set of empty files."""
    out = tmp_path / "out"
    with pytest.raises(SystemExit):
        export(
            ["--runs-dir", str(runs_dir), "--out", str(out), "--label", "no_such_label"],
            monkeypatch,
        )
    assert not out.exists()


def test_an_unknown_table_name_is_named_in_the_error(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The message has to say which value was wrong."""
    with pytest.raises(SystemExit) as raised:
        export(
            [
                "--runs-dir",
                str(runs_dir),
                "--out",
                str(tmp_path / "out"),
                "--frames",
                "run_level,nonsense",
            ],
            monkeypatch,
        )
    assert "nonsense" in str(raised.value)


def test_a_selection_over_max_runs_exits(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The flag exists to be raised locally, so it has to be enforced."""
    with pytest.raises(SystemExit) as raised:
        export(
            ["--runs-dir", str(runs_dir), "--out", str(tmp_path / "out"), "--max-runs", "1"],
            monkeypatch,
        )
    assert "1" in str(raised.value)


# --- what gets written ----------------------------------------------------------


def test_every_table_plus_the_legend_is_written(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The four files a caller gets when they ask for all three tables."""
    out = tmp_path / "out"
    export(["--runs-dir", str(runs_dir), "--out", str(out)], monkeypatch)

    assert sorted(path.name for path in out.iterdir()) == [
        "agent_level.csv",
        "columns.csv",
        "round_level.csv",
        "run_level.csv",
    ]


def test_parquet_writes_typed_tables_with_the_same_values(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each table is one ``.parquet`` file; numbers and booleans keep their types."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--file-format",
            "parquet",
            "--status",
            "scenario_complete",
        ],
        monkeypatch,
    )

    assert sorted(path.name for path in out.iterdir()) == [
        "agent_level.parquet",
        "columns.parquet",
        "round_level.parquet",
        "run_level.parquet",
    ]
    table = pq.read_table(out / "run_level.parquet")  # pyright: ignore[reportUnknownMemberType]
    [row] = table.to_pylist()
    assert row["knob.round_count"] == 15
    assert row["knob.postmortem_enabled"] is False
    assert row["metric.round_success"] == 0.6


def test_parquet_message_table_keeps_the_run_and_message_timestamps_apart(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default columns repeat the run's ``timestamp`` onto every message row."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--frames",
            "message_level,run_level",
            "--file-format",
            "parquet",
        ],
        monkeypatch,
    )

    parquet_path = out / "message_level.parquet"
    schema = pq.read_schema(parquet_path)  # pyright: ignore[reportUnknownMemberType]
    names = [str(name) for name in schema.names]
    assert "timestamp" in names
    assert "message_timestamp" in names
    assert len(names) == len(set(names))


def test_the_run_table_carries_knob_label_and_metric_columns(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The three column families that make the export scenario-agnostic."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--frames",
            "run_level",
            "--status",
            "scenario_complete",
        ],
        monkeypatch,
    )
    [row] = rows_of(out / "run_level.csv")

    assert row["knob.round_count"] == "15"
    assert row["knob.postmortem_enabled"] == "False"
    assert row["label.budget"] == "800"
    assert row["metric.round_success"] == "0.6"


def test_an_unevaluated_run_gets_an_empty_metric_cell(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The running run has no report, and an empty cell is not a zero."""
    out = tmp_path / "out"
    export(["--runs-dir", str(runs_dir), "--out", str(out), "--frames", "run_level"], monkeypatch)
    by_id = {row["run_id"]: row for row in rows_of(out / "run_level.csv")}

    assert by_id[f"{SCENARIO}/{FINISHED}"]["metric.round_success"] == "0.6"
    assert by_id[f"{SCENARIO}/{RUNNING}"]["metric.round_success"] == ""


def test_the_round_table_carries_a_column_per_metric(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One row per round observed, with each metric as its own column on it."""
    out = tmp_path / "out"
    export(["--runs-dir", str(runs_dir), "--out", str(out), "--frames", "round_level"], monkeypatch)
    [row] = rows_of(out / "round_level.csv")

    assert row["round_number"] == "1"
    assert row["metric.round_success"] == "1.0"


def test_the_message_table_is_written_when_asked_for(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It reads every run's event log, so it is named rather than emitted by default."""
    out = tmp_path / "out"
    export(
        ["--runs-dir", str(runs_dir), "--out", str(out), "--frames", "message_level"],
        monkeypatch,
    )

    assert "text" in (out / "message_level.csv").read_text().splitlines()[0]


def test_the_message_table_is_not_written_by_default(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading every event log is the one cost a default should not impose."""
    out = tmp_path / "out"
    export(["--runs-dir", str(runs_dir), "--out", str(out)], monkeypatch)

    assert not (out / "message_level.csv").exists()


def test_the_legend_records_each_column_and_its_coverage(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is the recoverable half of a blank cell in a sparse export."""
    out = tmp_path / "out"
    export(["--runs-dir", str(runs_dir), "--out", str(out)], monkeypatch)
    legend = {row["column"]: row for row in rows_of(out / "columns.csv")}

    assert legend["knob.round_count"]["group"] == "knob"
    assert legend["label.budget"]["group"] == "label"
    assert legend["metric.round_success"]["unit"] == "fraction of rounds"
    assert legend["metric.round_success"]["runs_with_value"] == "1"
    assert legend["metric.round_success"]["run_count"] == "2"


def test_the_raw_flag_writes_a_zip_without_the_debug_log(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Logs are excluded by default, and the fixture carries one to prove it."""
    out = tmp_path / "out"
    export(
        ["--runs-dir", str(runs_dir), "--out", str(out), "--frames", "run_level", "--raw"],
        monkeypatch,
    )
    with zipfile.ZipFile(out / "runs.zip") as archive:
        names = set(archive.namelist())

    assert f"{SCENARIO}/{FINISHED}/{SCENARIO}.jsonl" in names
    assert f"{SCENARIO}/{FINISHED}/{SCENARIO}_debug.jsonl" not in names
    assert "manifest.csv" in names


def test_include_logs_puts_the_debug_log_back(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The opt-in half of the same rule."""
    out = tmp_path / "out"
    export(
        [
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--frames",
            "run_level",
            "--raw",
            "--include-logs",
        ],
        monkeypatch,
    )
    with zipfile.ZipFile(out / "runs.zip") as archive:
        names = set(archive.namelist())

    assert f"{SCENARIO}/{FINISHED}/{SCENARIO}_debug.jsonl" in names
