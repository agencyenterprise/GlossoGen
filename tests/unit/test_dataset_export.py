"""`glossogen export-dataset`, from the arguments through to the folder it writes.

Driven through `main` with a patched `sys.argv` against a runs directory built in a
temp dir, the way the `export` command's tests are. The card is read back with
`huggingface_hub`, which parses it the way the Hub does.
"""

# pyarrow-stubs leaves the Parquet readers partly untyped. The helpers that read the
# written files back are their only callers.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import orjson
import pyarrow.parquet as pq
import pytest
from huggingface_hub import DatasetCard

from glossogen.atif_export.atif_models import (
    AtifAgent,
    AtifFinalMetrics,
    AtifObservation,
    AtifObservationResult,
    AtifStep,
    AtifStepSource,
    AtifToolCall,
    AtifTrajectory,
)
from glossogen.cli.cli_entry import main
from glossogen.dataset_export.agent_conversations import agent_conversations_table
from glossogen.dataset_export.runs_folder_paths import RunsFolderPaths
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
UNFINISHED_RUN_DIR_NAME = "1700000100"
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


def export_dataset(
    runs_dir: Path,
    out: Path,
    canary: str,
    extra: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run `glossogen export-dataset` over every run in ``runs_dir``, with ``extra`` flags."""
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
            *extra,
        ],
    )
    main()


@pytest.fixture(name="dataset_dir")
def dataset_dir_fixture(runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The dataset folder written from ``runs_dir``."""
    out = tmp_path / "dataset"
    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)
    return out


def table_file(dataset_dir: Path, name: str) -> Path:
    """One table's Parquet file."""
    return dataset_dir / "data" / f"{name}.parquet"


def read_rows(dataset_dir: Path, name: str) -> list[dict[str, Any]]:
    """Every row of one table, as plain Python values."""
    rows: list[dict[str, Any]] = []
    rows.extend(pq.read_table(table_file(dataset_dir=dataset_dir, name=name)).to_pylist())
    return rows


def column_types(dataset_dir: Path, name: str) -> dict[str, str]:
    """Each column of one table and its Arrow type, read from the table's first file."""
    schema = pq.read_schema(table_file(dataset_dir=dataset_dir, name=name))
    return {str(field.name): str(field.type) for field in schema}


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


def test_the_card_lists_the_models_that_played(dataset_dir: Path) -> None:
    text = (dataset_dir / "README.md").read_text()

    assert "| anthropic | claude-sonnet-4-6 | 1 |" in text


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


def _agent_step(calls: list[str], answered: list[str]) -> AtifStep:
    return AtifStep(
        step_id=1,
        timestamp=None,
        source=AtifStepSource.AGENT,
        message="",
        model_name="claude-sonnet-4-6",
        reasoning_content=None,
        tool_calls=[
            AtifToolCall(tool_call_id=call, function_name="read_notifications", arguments={})
            for call in calls
        ],
        observation=AtifObservation(
            results=[AtifObservationResult(source_call_id=call, content="") for call in answered]
        ),
        metrics=None,
        is_copied_context=True,
        llm_call_count=1,
        extra={},
    )


def test_a_tool_call_with_no_logged_result_is_left_out_of_the_conversation() -> None:
    """The chat format needs every call answered; the ATIF step still holds the call."""
    trajectory = AtifTrajectory(
        schema_version="ATIF-v1.8",
        session_id=RUN_ID,
        trajectory_id="t1",
        agent=AtifAgent(
            name="glossogen",
            version="1",
            model_name="claude-sonnet-4-6",
            tool_definitions=[],
            extra={"agent_id": "field_observer", "provider": "anthropic"},
        ),
        steps=[
            _agent_step(calls=["c1", "c2"], answered=["c1"]),
            _agent_step(calls=["c3"], answered=[]),
        ],
        final_metrics=AtifFinalMetrics(
            total_prompt_tokens=None,
            total_completion_tokens=None,
            total_cached_tokens=None,
            total_cost_usd=None,
            total_steps=2,
        ),
        extra={"scenario_name": "veyru", "generation": 1},
    )

    messages = agent_conversations_table(trajectories=[trajectory]).to_pylist()[0]["messages"]

    calls = [[call["id"] for call in message["tool_calls"] or []] for message in messages]
    assert calls == [["c1"], [], []]
    assert [message["role"] for message in messages] == ["assistant", "tool", "assistant"]


# --- the other files ------------------------------------------------------------


def test_raw_files_and_trajectories_are_copied_without_the_debug_log(dataset_dir: Path) -> None:
    run_folder = dataset_dir / "raw" / SCENARIO / RUN_DIR_NAME

    assert (run_folder / f"{SCENARIO}.jsonl").is_file()
    assert (run_folder / f"{SCENARIO}_report.json").is_file()
    assert (run_folder / "atif" / "field_observer.json").is_file()
    assert not (run_folder / f"{SCENARIO}_debug.jsonl").exists()


# --- refusals -------------------------------------------------------------------


def test_a_folder_that_holds_files_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "dataset"
    out.mkdir()
    (out / "old.txt").write_text("x")

    with pytest.raises(SystemExit, match="is not empty"):
        export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)


def test_a_canary_that_is_not_a_guid_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="must be a GUID"):
        export_dataset(
            runs_dir=runs_dir,
            out=tmp_path / "dataset",
            canary="abc",
            extra=[],
            monkeypatch=monkeypatch,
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
        export_dataset(
            runs_dir=runs_dir,
            out=out,
            canary=CANARY,
            extra=["--include-unfinished"],
            monkeypatch=monkeypatch,
        )
    assert not out.exists()


def test_an_empty_folder_is_filled(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "dataset"
    out.mkdir()

    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)

    assert (out / "README.md").is_file()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["dataset", "runs"]


def test_a_file_as_the_destination_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "dataset"
    out.write_text("x")

    with pytest.raises(SystemExit, match="is a file"):
        export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)


# --- unfinished runs ------------------------------------------------------------


def write_unfinished_run(runs_dir: Path) -> None:
    """A second run whose log stops before ``simulation_ended``."""
    run_dir = runs_dir / SCENARIO / UNFINISHED_RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    events = [
        event.model_copy(update={"run_id": f"{SCENARIO}/{UNFINISHED_RUN_DIR_NAME}"})
        for event in _events()
        if not isinstance(event, SimulationEnded)
    ]
    (run_dir / f"{SCENARIO}.jsonl").write_text(
        "\n".join(event.model_dump_json() for event in events) + "\n"
    )


def test_unfinished_runs_are_left_out(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_unfinished_run(runs_dir=runs_dir)
    out = tmp_path / "dataset"

    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)

    assert [row["run_id"] for row in read_rows(dataset_dir=out, name="run_level")] == [RUN_ID]


def test_include_unfinished_keeps_them(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_unfinished_run(runs_dir=runs_dir)
    out = tmp_path / "dataset"

    export_dataset(
        runs_dir=runs_dir,
        out=out,
        canary=CANARY,
        extra=["--include-unfinished"],
        monkeypatch=monkeypatch,
    )

    assert sorted(row["run_id"] for row in read_rows(dataset_dir=out, name="run_level")) == [
        RUN_ID,
        f"{SCENARIO}/{UNFINISHED_RUN_DIR_NAME}",
    ]


def test_a_selection_of_only_unfinished_runs_is_refused(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_unfinished_run(runs_dir=runs_dir)

    with pytest.raises(SystemExit, match="--include-unfinished"):
        export_dataset(
            runs_dir=runs_dir,
            out=tmp_path / "dataset",
            canary=CANARY,
            extra=["--run-id", f"{SCENARIO}/{UNFINISHED_RUN_DIR_NAME}"],
            monkeypatch=monkeypatch,
        )


# --- local paths ----------------------------------------------------------------


def test_the_runs_folder_path_is_removed_from_raw_files_and_their_names(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A derived run's manifest names its source run's folder on this machine."""
    root = str(runs_dir.resolve())
    run_dir = runs_dir / SCENARIO / RUN_DIR_NAME
    (run_dir / "source.json").write_bytes(
        orjson.dumps({"source_run_dir": f"{root}/{SCENARIO}/1699999999"})
    )
    dashed = re.sub(r"[^A-Za-z0-9]", "-", root)
    (run_dir / f"{dashed}-{SCENARIO}-notes.txt").write_text(f"cwd {root}/{SCENARIO}\n")
    out = tmp_path / "dataset"

    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)

    copied = out / "raw" / SCENARIO / RUN_DIR_NAME
    assert orjson.loads((copied / "source.json").read_bytes()) == {
        "source_run_dir": f"{SCENARIO}/1699999999"
    }
    assert (copied / f"{SCENARIO}-notes.txt").read_text() == f"cwd {SCENARIO}\n"
    for path in out.rglob("*"):
        assert root not in str(path.relative_to(out))
        if path.is_file():
            assert root.encode() not in path.read_bytes(), path


def test_a_binary_file_is_copied_unchanged(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing bytes from a database file would break it."""
    payload = b"SQLite format 3\0" + str(runs_dir.resolve()).encode() + b"\0tail"
    (runs_dir / SCENARIO / RUN_DIR_NAME / "state.sqlite").write_bytes(payload)
    out = tmp_path / "dataset"

    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)

    assert (out / "raw" / SCENARIO / RUN_DIR_NAME / "state.sqlite").read_bytes() == payload


def test_subfolders_of_a_run_are_left_out(
    runs_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent harness keeps its configuration and identifiers in the run's folder."""
    harness = runs_dir / SCENARIO / RUN_DIR_NAME / "harness" / "field_observer"
    harness.mkdir(parents=True)
    (harness / ".claude.json").write_text('{"userID": "abc"}')
    out = tmp_path / "dataset"

    export_dataset(runs_dir=runs_dir, out=out, canary=CANARY, extra=[], monkeypatch=monkeypatch)

    copied = out / "raw" / SCENARIO / RUN_DIR_NAME
    assert not (copied / "harness").exists()
    assert (copied / f"{SCENARIO}.jsonl").is_file()


def test_the_runs_folder_path_is_removed_in_both_forms(tmp_path: Path) -> None:
    root = str(tmp_path.resolve())
    paths = RunsFolderPaths(runs_dir=tmp_path)
    dashed = "".join(character if character.isalnum() else "-" for character in root)

    assert paths.text(value=f"{root}/veyru/1 and {dashed}-veyru-1-ws") == "veyru/1 and veyru-1-ws"
    assert paths.data(value=f"cd {root}/veyru/1".encode()) == b"cd veyru/1"
    assert paths.text(value="/elsewhere/veyru/1") == "/elsewhere/veyru/1"
