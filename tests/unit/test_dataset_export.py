"""`glossogen export-dataset`, from the arguments through to the folder it writes.

Driven through `main` with a patched `sys.argv` against a runs directory built in a
temp dir, the way the `export` command's tests are. The card is read back with
`huggingface_hub`, which parses it the way the Hub does.
"""

# pyarrow's Parquet readers carry no complete type stubs. The helpers that read the
# written files back are their only callers.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import orjson
import pyarrow.parquet as pq
import pytest
from huggingface_hub import DatasetCard

from glossogen.cli.cli_entry import main
from glossogen.dataset_export.column_kinds import ColumnKind, ColumnKindTracker
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import (
    AgentRegistered,
    InjectionDelivered,
    LLMResponseReceived,
    RunStatus,
    SimulationEnded,
    SimulationEvent,
    SimulationStarted,
    StopReason,
    ToolCallInvoked,
    ToolResultReceived,
)
from glossogen.models.event_base import TokenUsage
from glossogen.models.tool_definition import ToolCallRequest

SCENARIO = "veyru"
RUN_DIR_NAME = "1700000000"
RUN_ID = f"{SCENARIO}/{RUN_DIR_NAME}"
CANARY = "0f8b1d3c-2a4e-4c6f-9b1a-5d7e3f2c1b0a"
START = datetime(2026, 1, 1, tzinfo=UTC)
USAGE = TokenUsage(
    input_tokens=100,
    output_tokens=20,
    cache_read_input_tokens=0,
    cache_creation_input_tokens=0,
    reasoning_tokens=0,
)

REPORT: dict[str, object] = {
    "simulation_id": "sim-1",
    "scenario_name": SCENARIO,
    "measurements": [
        {
            "metric_name": "round_success",
            "score": 1.0,
            "score_unit": "fraction of rounds",
            "summary": "1 of 1",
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


def _at(seconds: int) -> datetime:
    return START + timedelta(seconds=seconds)


def _events() -> list[SimulationEvent]:
    """One agent, one round: a briefing with a newline, one tool call and its result."""
    agent_id = "field_observer"
    return [
        SimulationStarted(
            run_id=RUN_ID,
            scenario_name=SCENARIO,
            scenario_description="",
            channel_ids=["link"],
            scenario_config={"round_count": 1, "round_time_budget_seconds": 150},
            provider="anthropic",
            round_number=0,
            timestamp=_at(seconds=0),
        ),
        AgentRegistered(
            agent_id=agent_id,
            role_name="Field Observer",
            system_prompt="You are the observer.",
            channel_ids=["link"],
            tool_names=["send_message"],
            model="claude-sonnet-4-6",
            provider="anthropic",
            model_settings=AgentModelSettings(max_tokens=2048),
            round_number=0,
            timestamp=_at(seconds=1),
        ),
        InjectionDelivered(
            agent_id=agent_id,
            text="Round 1 begins.\nThe light is dim.",
            round_number=1,
            timestamp=_at(seconds=2),
        ),
        ToolCallInvoked(
            agent_id=agent_id,
            call_id="c1",
            tool_name="send_message",
            arguments={"text": "hi"},
            round_number=1,
            timestamp=_at(seconds=3),
        ),
        ToolResultReceived(
            agent_id=agent_id,
            tool_name="send_message",
            call_id="c1",
            arguments={"text": "hi"},
            result="sent",
            round_number=1,
            timestamp=_at(seconds=3),
        ),
        LLMResponseReceived(
            agent_id=agent_id,
            thinking="plan the message",
            text="Sending the reading.",
            tool_calls=[
                ToolCallRequest(call_id="c1", tool_name="send_message", arguments={"text": "hi"})
            ],
            stop_reason=StopReason.TOOL_USE,
            usage=USAGE,
            round_number=1,
            timestamp=_at(seconds=4),
        ),
        SimulationEnded(
            round_number=1,
            reason=RunStatus.SCENARIO_COMPLETE,
            total_messages=1,
            total_cost_usd=0.5,
            timestamp=_at(seconds=5),
        ),
    ]


@pytest.fixture(name="runs_dir")
def runs_dir_fixture(tmp_path: Path) -> Path:
    """A runs directory holding one finished, evaluated run with a debug log beside it."""
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / SCENARIO / RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    lines = [event.model_dump_json() for event in _events()]
    (run_dir / f"{SCENARIO}.jsonl").write_text("\n".join(lines) + "\n")
    (run_dir / f"{SCENARIO}_report.json").write_bytes(orjson.dumps(REPORT))
    (run_dir / "labels.json").write_bytes(orjson.dumps(["budget=150"]))
    (run_dir / f"{SCENARIO}_debug.jsonl").write_text("noise\n")
    return runs_dir


def export_dataset(runs_dir: Path, out: Path, canary: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run `glossogen export-dataset` over every run in ``runs_dir``."""
    monkeypatch.setattr(
        "sys.argv",
        [
            "glossogen",
            "export-dataset",
            "--runs-dir",
            str(runs_dir),
            "--out",
            str(out),
            "--pretty-name",
            "Trial runs",
            "--license",
            "cc-by-4.0",
            "--canary",
            canary,
        ],
    )
    main()


@pytest.fixture(name="dataset_dir")
def dataset_dir_fixture(runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The dataset folder written from ``runs_dir``."""
    out = tmp_path / "dataset"
    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, monkeypatch=monkeypatch)
    return out


def table_files(dataset_dir: Path, name: str) -> list[Path]:
    """One table's Parquet files, in order."""
    return sorted((dataset_dir / "data" / name).glob("*.parquet"))


def read_rows(dataset_dir: Path, name: str) -> list[dict[str, Any]]:
    """Every row of one table, as plain Python values."""
    rows: list[dict[str, Any]] = []
    for path in table_files(dataset_dir=dataset_dir, name=name):
        rows.extend(cast(list[dict[str, Any]], pq.read_table(path).to_pylist()))
    return rows


def column_types(dataset_dir: Path, name: str) -> dict[str, str]:
    """Each column of one table and its Arrow type, read from the table's first file."""
    schema = pq.read_schema(table_files(dataset_dir=dataset_dir, name=name)[0])
    return {str(field.name): str(field.type) for field in schema}


def canary_of(path: Path) -> bytes:
    """The canary in one Parquet file's schema metadata."""
    return cast(dict[bytes, bytes], pq.read_schema(path).metadata)[b"canary"]


# --- the card -------------------------------------------------------------------


def test_the_card_declares_one_configuration_per_table(dataset_dir: Path) -> None:
    card = DatasetCard.load(dataset_dir / "README.md")
    configs = card.data.to_dict()["configs"]

    assert [config["config_name"] for config in configs] == [
        "run_level",
        "round_level",
        "agent_level",
        "message_level",
        "round_context",
        "agent_conversations",
        "columns",
    ]
    assert configs[0]["default"] is True
    for config in configs:
        pattern = config["data_files"][0]["path"]
        assert list(dataset_dir.glob(pattern)), pattern


def test_the_card_carries_the_license_name_and_canary(dataset_dir: Path) -> None:
    card = DatasetCard.load(dataset_dir / "README.md")

    assert card.data.to_dict()["license"] == "cc-by-4.0"
    assert card.data.to_dict()["pretty_name"] == "Trial runs"
    assert f"canary GUID {CANARY}" in card.text


def test_the_card_lists_the_models_and_the_event_types(dataset_dir: Path) -> None:
    text = (dataset_dir / "README.md").read_text()

    assert "| anthropic | claude-sonnet-4-6 | 1 |" in text
    assert "| `llm_response_received` |" in text


def test_every_parquet_file_carries_the_canary(dataset_dir: Path) -> None:
    files = sorted((dataset_dir / "data").rglob("*.parquet"))

    assert files
    for path in files:
        assert canary_of(path=path) == CANARY.encode()


# --- the tables -----------------------------------------------------------------


def test_numbers_are_typed_and_identifiers_stay_text(dataset_dir: Path) -> None:
    types = column_types(dataset_dir=dataset_dir, name="run_level")
    rows = read_rows(dataset_dir=dataset_dir, name="run_level")

    assert types["metric.round_success"] == "double"
    assert types["knob.round_time_budget_seconds"] == "int64"
    assert types["run_dir_name"] == "string"
    assert [row["run_dir_name"] for row in rows] == [RUN_DIR_NAME]


def test_the_absolute_run_folder_is_left_out(dataset_dir: Path) -> None:
    assert "run_dir" not in column_types(dataset_dir=dataset_dir, name="run_level")


def test_text_keeps_its_newlines(dataset_dir: Path) -> None:
    rows = read_rows(dataset_dir=dataset_dir, name="round_context")

    assert [row["injection.field_observer"] for row in rows] == [
        "Round 1 begins.\nThe light is dim."
    ]


def test_an_agent_conversation_is_chat_messages(dataset_dir: Path) -> None:
    rows = read_rows(dataset_dir=dataset_dir, name="agent_conversations")

    assert len(rows) == 1
    row = rows[0]
    assert (row["run_id"], row["agent_id"], row["model"]) == (
        RUN_ID,
        "field_observer",
        "claude-sonnet-4-6",
    )
    roles = [message["role"] for message in row["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assistant = row["messages"][2]
    assert assistant["reasoning_content"] == "plan the message"
    assert assistant["tool_calls"][0]["function"] == {
        "name": "send_message",
        "arguments": '{"text":"hi"}',
    }
    tool = row["messages"][3]
    assert (tool["tool_call_id"], tool["name"], tool["content"]) == ("c1", "send_message", "sent")


# --- the other files ------------------------------------------------------------


def test_raw_files_and_trajectories_are_copied_without_the_debug_log(dataset_dir: Path) -> None:
    run_folder = dataset_dir / "raw" / SCENARIO / RUN_DIR_NAME

    assert (run_folder / f"{SCENARIO}.jsonl").is_file()
    assert (run_folder / f"{SCENARIO}_report.json").is_file()
    assert (run_folder / "atif" / "field_observer.json").is_file()
    assert not (run_folder / f"{SCENARIO}_debug.jsonl").exists()


def test_each_scenario_gets_its_event_log_schema(dataset_dir: Path) -> None:
    schema = orjson.loads((dataset_dir / "event_schemas" / f"{SCENARIO}.schema.json").read_bytes())

    assert "SimulationStarted" in schema["$defs"]


# --- refusals -------------------------------------------------------------------


def test_a_folder_that_holds_files_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "dataset"
    out.mkdir()
    (out / "old.txt").write_text("x")

    with pytest.raises(SystemExit, match="is not empty"):
        export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, monkeypatch=monkeypatch)


def test_a_canary_that_is_not_a_guid_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="must be a GUID"):
        export_dataset(
            runs_dir=runs_dir, out=tmp_path / "dataset", canary="abc", monkeypatch=monkeypatch
        )


def test_runs_of_a_scenario_that_is_not_loaded_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dataset could not describe that scenario's own events."""
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "not_a_scenario" / RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    started = _events()[0].model_copy(
        update={"run_id": f"not_a_scenario/{RUN_DIR_NAME}", "scenario_name": "not_a_scenario"}
    )
    (run_dir / "not_a_scenario.jsonl").write_text(started.model_dump_json() + "\n")
    out = tmp_path / "dataset"

    with pytest.raises(SystemExit, match="No scenario named not_a_scenario is loaded"):
        export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, monkeypatch=monkeypatch)
    assert not out.exists()


def test_a_failed_write_leaves_no_folder_behind(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retry with the same ``--out`` is not refused as a non-empty folder."""

    def fail(
        dataset_dir: Path,  # noqa: ARG001 — signature of write_event_schemas
        scenario_names: list[str],  # noqa: ARG001 — signature of write_event_schemas
    ) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr("glossogen.dataset_export.dataset_writer.write_event_schemas", fail)
    out = tmp_path / "dataset"

    with pytest.raises(RuntimeError, match="disk full"):
        export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, monkeypatch=monkeypatch)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["runs"]


def test_an_empty_folder_is_filled(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "dataset"
    out.mkdir()

    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, monkeypatch=monkeypatch)

    assert (out / "README.md").is_file()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["dataset", "runs"]


# --- column kinds ---------------------------------------------------------------


def track(header: list[str], rows: list[list[str]]) -> dict[str, ColumnKind]:
    """The kinds a tracker reads off ``rows``, with ``text`` as the only text column."""
    tracker = ColumnKindTracker(
        header=header,
        text_columns=frozenset({"text"}),
        empty_column_kinds={"metric.x": ColumnKind.FLOAT64},
    )
    for row in rows:
        tracker.observe(row=row)
    return tracker.kinds()


def test_integers_and_floats_merge_to_float() -> None:
    assert track(header=["v"], rows=[["1"], ["2.5"], [""]]) == {"v": ColumnKind.FLOAT64}


def test_a_column_of_true_and_false_is_boolean() -> None:
    assert track(header=["v"], rows=[["True"], ["False"]]) == {"v": ColumnKind.BOOL}


def test_any_other_mix_is_text() -> None:
    assert track(header=["v"], rows=[["1"], ["True"]]) == {"v": ColumnKind.STRING}


def test_a_text_column_of_digits_stays_text() -> None:
    assert track(header=["text"], rows=[["42"]]) == {"text": ColumnKind.STRING}


def test_an_empty_column_takes_the_kind_named_for_it() -> None:
    kinds = track(header=["metric.x", "other"], rows=[["", ""]])

    assert kinds == {"metric.x": ColumnKind.FLOAT64, "other": ColumnKind.STRING}


def test_a_number_with_padding_stays_text() -> None:
    """``007`` and ``1.50`` would not read back as the text the run recorded."""
    assert track(header=["a", "b"], rows=[["007", "1.50"]]) == {
        "a": ColumnKind.STRING,
        "b": ColumnKind.STRING,
    }


def test_infinity_is_a_float() -> None:
    assert track(header=["v"], rows=[["inf"], ["-inf"], ["2.5"]]) == {"v": ColumnKind.FLOAT64}
