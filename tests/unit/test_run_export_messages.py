"""The message table: what a row says, and what an unreadable event costs.

The regression worth pinning hardest is the one that reached a user. This table
is the only one that reads event logs, and a log written before a scenario event
gained a required field no longer validates against today's model. Parsing every
line failed the whole export on an event the table would have discarded, so 48
container_yard runs on disk here could not be exported at all. Only the two event
types the table is built from are parsed now, and the rest of the log is never
looked at.

The per-message numbers are recomputed at export time rather than read from a
report, so they are checked against the helpers the metrics use rather than
against literals: the point is that the two agree, not what the number is.
"""

import asyncio
import csv
import logging
import math
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import orjson
import pytest
from pydantic import ValidationError

from glossogen.evaluation.metric_core.character_entropy import character_entropy_bits
from glossogen.evaluation.metric_core.gzip_compression import gzip_compression_ratio
from glossogen.evaluation.metrics.language_repetition_sidecar import MessageRepetitionRow
from glossogen.models.event import RunStatus
from glossogen.run_export.export_request_models import (
    ExportFrame,
    FilterRunSelection,
    TableExportRequest,
    TableFileFormat,
)
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.label_value_columns import label_cells_by_key
from glossogen.run_export.message_event_scan import scan_message_events
from glossogen.run_export.message_level_frame import (
    build_message_level_frame,
    message_rows_for_run,
)
from glossogen.run_export.model_weight_class import model_class_of
from glossogen.run_export.parallel_run_rows import PerRunRows, RunCsv, csv_by_run, rows_by_run
from glossogen.run_export.round_context_frame import (
    agent_ids_in,
    build_round_context_frame,
    injection_column_names,
    round_context_rows_for_run,
)
from glossogen.run_export.run_counter import RunCounter
from glossogen.run_export.run_message_records import load_run_injections, load_run_messages
from glossogen.run_export.table_export_archive import build_legend_frame
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.run_summary_models import AgentModelSummary, PlayedModel, RunSummary
from glossogen.scenario_contract.loader import get_scenario_class
from glossogen.scenario_contract.protocol import SimulationScenario

SCENARIO = "container_yard_stacking"
RUN_DIR_NAME = "1782210438"
RUN_ID = f"{SCENARIO}/{RUN_DIR_NAME}"

# Recorded before the event gained yard_slot_count / initial_row / batch. Kept
# verbatim rather than built from the model, because a model that can still emit
# it is a model that has not drifted, and the drift is the whole point.
STALE_CASE_EVENT: dict[str, object] = {
    "event_id": "ed2e2edd-5a00-4c00-9000-000000000001",
    "event_type": "container_yard_case_started",
    "timestamp": "2026-05-04T18:53:43+00:00",
    "round_number": 1,
    "case_number": 1,
    "target": {"row": 1, "stack": 1, "tier": 1},
}


def message_event(
    message_id: str,
    round_number: int,
    channel_id: str,
    sender_agent_id: str,
    text: str,
) -> dict[str, object]:
    """One `message_sent` line, as the logger writes it."""
    return {
        "event_id": f"msg-event-{message_id}",
        "event_type": "message_sent",
        "timestamp": "2026-05-04T18:53:44+00:00",
        "round_number": round_number,
        "token_count": 4,
        "message": {
            "message_id": message_id,
            "channel_id": channel_id,
            "sender_agent_id": sender_agent_id,
            "sender_display_name": "Yard Lead",
            "text": text,
            "timestamp": "2026-05-04T18:53:44+00:00",
            "round_number": round_number,
        },
    }


def send_result_event(message_id: str, pristine_text: str) -> dict[str, object]:
    """The `send_message` tool result that carries the text the sender composed."""
    return {
        "event_id": f"tool-result-{message_id}",
        "event_type": "tool_result_received",
        "timestamp": "2026-05-04T18:53:44+00:00",
        "round_number": 1,
        "agent_id": "yard_lead",
        "tool_name": "send_message",
        "call_id": f"call-{message_id}",
        "arguments": {"channel_id": "link", "text": pristine_text},
        "result": orjson.dumps({"status": "sent", "message_id": message_id}).decode(),
    }


START_EVENT: dict[str, object] = {
    "event_id": "start",
    "event_type": "simulation_started",
    "timestamp": "2026-05-04T18:53:43+00:00",
    "round_number": 0,
    "run_id": RUN_ID,
    "scenario_name": SCENARIO,
    "scenario_description": "",
    "channel_ids": ["link"],
    "scenario_config": {},
    "provider": "anthropic",
}


def write_log(run_dir: Path, lines: list[dict[str, object]]) -> None:
    """Write a JSONL event log from raw event dicts, after the start event naming the scenario."""
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = b"\n".join(orjson.dumps(line) for line in [START_EVENT, *lines]) + b"\n"
    (run_dir / f"{SCENARIO}.jsonl").write_bytes(payload)


def make_summary(run_dir: Path) -> RunSummary:
    """A summary pointing at a run directory on disk."""
    return make_summary_for(run_dir=run_dir, scenario_name=SCENARIO)


def make_summary_for(run_dir: Path, scenario_name: str) -> RunSummary:
    """A summary naming the scenario, for the cases where that is what is under test."""
    return RunSummary(
        run_id=RUN_ID,
        scenario_name=scenario_name,
        scenario_description="",
        scenario_config={},
        timestamp=datetime(2026, 5, 4, 18, 53, 43, tzinfo=UTC),
        total_messages=2,
        total_cost_usd=1.25,
        duration_seconds=600.0,
        status=RunStatus.SCENARIO_COMPLETE,
        has_evaluation=False,
        evaluation_scores=[],
        evaluation_in_progress=False,
        run_dir=str(run_dir),
        fork_source=None,
        replace_agent_source=None,
        cross_run_replace_agent_source=None,
        fork_at_round_source=None,
        history_transfer_source=None,
        models=["claude-sonnet-4-6"],
        provider="anthropic",
        agent_models=[
            AgentModelSummary(
                agent_id="yard_lead",
                role_name="Yard Lead",
                model="claude-sonnet-4-6",
                provider="anthropic",
                played=[
                    PlayedModel(
                        model="claude-sonnet-4-6", provider="anthropic", thinking=None, from_round=1
                    )
                ],
            )
        ],
        labels=[],
        has_note=False,
        current_round=2,
        round_results=[],
        evaluation_content_hash=None,
    )


@pytest.fixture(name="run_dir")
def run_dir_fixture(tmp_path: Path) -> Path:
    """A run whose log carries a stale scenario event alongside two messages."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            STALE_CASE_EVENT,
            message_event(
                message_id="m1",
                round_number=1,
                channel_id="link",
                sender_agent_id="yard_lead",
                text="AAAA",
            ),
            {
                "event_id": "round-advance-2",
                "event_type": "round_advanced",
                "timestamp": "2026-05-04T18:54:00+00:00",
                "round_number": 2,
                "trigger": "all_agents_idle",
            },
            message_event(
                message_id="m2",
                round_number=2,
                channel_id="link",
                sender_agent_id="yard_lead",
                text="second",
            ),
        ],
    )
    return run_dir


# --- the regression -------------------------------------------------------------


def test_an_event_that_no_longer_validates_does_not_lose_the_messages(run_dir: Path) -> None:
    """The failure that reached a user: one stale scenario event 500'd the whole export."""
    scan = scan_message_events(log_path=run_dir / f"{SCENARIO}.jsonl")

    assert [event.message.message_id for event in scan.messages] == ["m1", "m2"]
    assert scan.skipped_count == 0


def test_the_full_event_loader_still_rejects_that_same_log(run_dir: Path) -> None:
    """Pins why the scan exists: the tolerant read is not the general one going soft."""
    with pytest.raises(ValidationError):
        asyncio.run(load_events(log_path=run_dir / f"{SCENARIO}.jsonl"))


def test_a_message_event_that_cannot_be_parsed_is_counted(tmp_path: Path) -> None:
    """A dropped message is a missing row, so it is reported rather than passed over."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    broken = message_event(
        message_id="m1",
        round_number=1,
        channel_id="link",
        sender_agent_id="yard_lead",
        text="hello",
    )
    del broken["message"]
    write_log(
        run_dir=run_dir,
        lines=[
            broken,
            message_event(
                message_id="m2",
                round_number=1,
                channel_id="link",
                sender_agent_id="yard_lead",
                text="fine",
            ),
        ],
    )
    scan = scan_message_events(log_path=run_dir / f"{SCENARIO}.jsonl")

    assert [event.message.message_id for event in scan.messages] == ["m2"]
    assert scan.skipped_count == 1


def test_a_truncated_final_line_is_skipped(tmp_path: Path) -> None:
    """A run still being written is exported while its last line is half-flushed."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    good = orjson.dumps(
        message_event(
            message_id="m1",
            round_number=1,
            channel_id="link",
            sender_agent_id="yard_lead",
            text="hello",
        )
    )
    (run_dir / f"{SCENARIO}.jsonl").write_bytes(
        orjson.dumps(START_EVENT) + b"\n" + good + b'\n{"event_type": "message_se'
    )
    scan = scan_message_events(log_path=run_dir / f"{SCENARIO}.jsonl")

    assert [event.message.message_id for event in scan.messages] == ["m1"]
    assert scan.skipped_count == 1


# --- what a row carries ---------------------------------------------------------


def test_the_round_is_backfilled_from_the_running_round(run_dir: Path) -> None:
    """Logs predating round_number on EventBase still land their messages in a round."""
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.round_number for message in messages] == [1, 2]


def test_the_message_index_restarts_per_round_and_channel(tmp_path: Path) -> None:
    """The index is the position in that conversation, not in the run."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            message_event("m1", 1, "link", "yard_lead", "a"),
            message_event("m2", 1, "link", "yard_lead", "b"),
            message_event("m3", 1, "postmortem", "yard_lead", "c"),
            message_event("m4", 2, "link", "yard_lead", "d"),
        ],
    )
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.index_in_round for message in messages] == [1, 2, 1, 1]


def test_the_text_is_what_the_sender_composed_with_the_delivery_beside_it(
    tmp_path: Path,
) -> None:
    """Under a channel transform the difference is the experiment, so both are kept."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            send_result_event(message_id="m1", pristine_text="lift 12"),
            message_event("m1", 1, "link", "yard_lead", "lXft 12"),
        ],
    )
    # Nothing was dropped, so the pristine text really was indexed rather than
    # the send result quietly failing to parse and the delivered text standing in.
    assert scan_message_events(log_path=run_dir / f"{SCENARIO}.jsonl").skipped_count == 0

    [message] = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert message.text == "lift 12"
    assert message.delivered_text == "lXft 12"
    assert message.chars == len("lift 12")


def test_a_drawing_is_written_out_and_counted_in_pixels(tmp_path: Path) -> None:
    """A drawing has no text to score: its pixels are written out and counted instead."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    drawing_event = message_event("m1", 1, "link", "yard_lead", "")
    message = drawing_event["message"]
    assert isinstance(message, dict)
    message["drawing"] = {"width": 4, "height": 3, "pixels": [{"x": 0, "y": 0}, {"x": 3, "y": 2}]}
    write_log(run_dir=run_dir, lines=[drawing_event])

    [exported] = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert exported.text == "[drawing 4x3, 2 pixels: [0, 0] [3, 2]]"
    assert exported.delivered_text == exported.text
    assert (exported.chars, exported.pixels) == (None, 2)
    assert (exported.character_entropy_bits, exported.gzip_compression_ratio) == (None, None)


def test_the_per_message_numbers_match_the_metric_helpers(run_dir: Path) -> None:
    """Recomputed at export time, so what they must equal is what the metrics compute."""
    [first, _] = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert first.character_entropy_bits == character_entropy_bits(text="AAAA")
    assert first.gzip_compression_ratio == gzip_compression_ratio(text="AAAA")


def test_a_single_repeated_character_scores_positive_zero() -> None:
    """``-0.0`` would be written into the export as text; the score is a plain ``0.0``."""
    score = character_entropy_bits(text="AAAA")
    assert score == 0.0
    assert math.copysign(1.0, score) == 1.0


def test_a_message_with_no_repetition_sidecar_carries_no_factor(run_dir: Path) -> None:
    """The metric writes that sidecar, and most runs never ran it."""
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.repetition_factor for message in messages] == [None, None]


def repetition_row(message_id: str, factor: float) -> bytes:
    """One sidecar line as the `language_repetition` metric writes it."""
    return orjson.dumps(
        MessageRepetitionRow(
            round_number=1,
            message_number=1,
            message_id=message_id,
            channel_id="link",
            sender_agent_id="yard_lead",
            repetition_factor=factor,
            replica_factors=[factor],
        ).model_dump()
    )


def test_the_repetition_factor_joins_on_message_id(run_dir: Path) -> None:
    """The sidecar is keyed by message_id, which is what makes the join exact."""
    (run_dir / "language_repetition_messages.jsonl").write_bytes(
        repetition_row(message_id="m2", factor=2.5) + b"\n"
    )
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.repetition_factor for message in messages] == [None, 2.5]


def test_messages_logged_before_a_fork_are_marked_copied(tmp_path: Path) -> None:
    """A derived run's log opens with its source's events, logged before its own start."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    own_message = message_event(
        message_id="m2", round_number=2, channel_id="link", sender_agent_id="yard_lead", text="b"
    )
    own_message["timestamp"] = "2026-05-04T18:55:00+00:00"
    write_log(
        run_dir=run_dir,
        lines=[
            message_event(
                message_id="m1",
                round_number=1,
                channel_id="link",
                sender_agent_id="yard_lead",
                text="a",
            ),
            own_message,
        ],
    )
    forked_at = datetime(2026, 5, 4, 18, 54, 30, tzinfo=UTC).timestamp()
    (run_dir / "fork_manifest.json").write_bytes(
        orjson.dumps({"source_run_id": "x/1", "target_message_id": "m1", "forked_at": forked_at})
    )
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.copied_from_source for message in messages] == [True, False]


def test_a_run_that_was_not_derived_copies_nothing(run_dir: Path) -> None:
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.copied_from_source for message in messages] == [False, False]


def test_a_row_written_before_channels_were_recorded_still_joins(run_dir: Path) -> None:
    """Older sidecars have no ``channel_id``; the factor is still the metric's."""
    (run_dir / "language_repetition_messages.jsonl").write_bytes(
        orjson.dumps(
            {
                "round_number": 1,
                "message_number": 2,
                "message_id": "m2",
                "sender_agent_id": "yard_lead",
                "repetition_factor": 1.5,
                "replica_factors": [1.5],
            }
        )
        + b"\n"
    )
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.repetition_factor for message in messages] == [None, 1.5]


def test_a_malformed_repetition_row_costs_only_its_own_message(run_dir: Path) -> None:
    """A row missing a field the writer always sets is skipped, not read as a default."""
    (run_dir / "language_repetition_messages.jsonl").write_bytes(
        orjson.dumps({"message_id": "m1", "factor": 3.0})
        + b"\n"
        + repetition_row(message_id="m2", factor=2.5)
        + b"\n"
    )
    messages = load_run_messages(summary=make_summary(run_dir=run_dir)).messages

    assert [message.repetition_factor for message in messages] == [None, 2.5]


# --- the frame ------------------------------------------------------------------


def frame_rows(run_dir: Path, repeat_run_columns: bool) -> list[dict[str, str]]:
    """Build the message frame for one run and read its rows back as dicts."""
    frame = build_message_level_frame(
        records=[ExportRunRecord(summary=make_summary(run_dir=run_dir), report=None)],
        columns=["status"],
        repeat_run_columns=repeat_run_columns,
    )
    return [dict(zip(frame.header, row)) for row in frame.rows]


def test_the_frame_carries_one_row_per_message_with_the_sender_resolved(
    run_dir: Path,
) -> None:
    """Grouping by model is the point, and a message event carries neither model nor role."""
    rows = frame_rows(run_dir=run_dir, repeat_run_columns=False)

    assert len(rows) == 2
    assert rows[0]["run_id"] == RUN_ID
    assert rows[0]["text"] == "AAAA"
    assert rows[0]["sender_agent_id"] == "yard_lead"
    assert rows[0]["sender_role"] == "Yard Lead"
    assert rows[0]["sender_model"] == "claude-sonnet-4-6"


def test_the_row_says_whether_its_channel_was_the_primary_one(run_dir: Path) -> None:
    """The scenario declares which channel the task ran on, so the row can be filtered on it."""
    rows = frame_rows(run_dir=run_dir, repeat_run_columns=False)

    assert rows[0]["channel_id"] == "link"
    assert rows[0]["is_primary_channel"] == "True"
    assert rows[0]["team_id"] == ""


def test_a_scenario_that_cannot_be_resolved_leaves_the_team_columns_empty(
    run_dir: Path,
) -> None:
    """Empty reads as not known. Writing False would claim the channel is not primary."""
    # The log is named after the scenario, so the same events are read under the
    # name of a scenario nothing installed answers to.
    unknown = "a_scenario_nobody_shipped"
    (run_dir / f"{unknown}.jsonl").write_bytes((run_dir / f"{SCENARIO}.jsonl").read_bytes())
    frame = build_message_level_frame(
        records=[
            ExportRunRecord(
                summary=make_summary_for(run_dir=run_dir, scenario_name=unknown),
                report=None,
            )
        ],
        columns=[],
        repeat_run_columns=False,
    )
    rows = [dict(zip(frame.header, row)) for row in frame.rows]

    assert rows[0]["is_primary_channel"] == ""
    assert rows[0]["team_id"] == ""


def test_a_scenario_that_raises_for_its_primary_channels_leaves_the_team_columns_empty(
    run_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The run's messages are still exported, with the error in the log."""
    scenario_cls = get_scenario_class(name=SCENARIO)

    def refuse(_scenario: SimulationScenario) -> list[object]:
        raise RuntimeError("no primary channels today")

    monkeypatch.setattr(target=scenario_cls, name="get_primary_channels", value=refuse)

    with caplog.at_level(logging.ERROR):
        loaded = load_run_messages(summary=make_summary(run_dir=run_dir))
        rows = frame_rows(run_dir=run_dir, repeat_run_columns=False)

    assert not loaded.primary_resolved
    assert len(rows) == 2
    assert rows[0]["is_primary_channel"] == ""
    assert rows[0]["team_id"] == ""
    assert "no primary channels today" in caplog.text


def test_repeating_run_columns_widens_the_message_table(run_dir: Path) -> None:
    """Each row stands alone with no join back to the run table."""
    narrow = frame_rows(run_dir=run_dir, repeat_run_columns=False)
    wide = frame_rows(run_dir=run_dir, repeat_run_columns=True)

    assert "status" not in narrow[0]
    assert wide[0]["status"] == "scenario_complete"


def test_a_sender_the_roster_does_not_carry_has_empty_identity_cells(tmp_path: Path) -> None:
    """The message keeps its row; only the roster's half of it is blank."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(run_dir=run_dir, lines=[message_event("m1", 1, "link", "stand_in", "hello")])
    [row] = frame_rows(run_dir=run_dir, repeat_run_columns=False)

    assert row["sender_agent_id"] == "stand_in"
    assert row["sender_role"] == ""
    assert row["sender_model"] == ""
    assert row["sender_provider"] == ""


def test_a_run_whose_log_is_missing_does_not_fail_the_others(tmp_path: Path) -> None:
    """One unreadable run must not cost an export every other run's messages."""
    missing = tmp_path / "runs" / SCENARIO / "9999999999"
    missing.mkdir(parents=True)
    frame = build_message_level_frame(
        records=[ExportRunRecord(summary=make_summary(run_dir=missing), report=None)],
        columns=[],
        repeat_run_columns=False,
    )

    assert list(frame.rows) == []


def test_the_frame_reads_back_as_csv(run_dir: Path, tmp_path: Path) -> None:
    """Text cells carry model output, so the round trip through csv is worth pinning."""
    frame = build_message_level_frame(
        records=[ExportRunRecord(summary=make_summary(run_dir=run_dir), report=None)],
        columns=[],
        repeat_run_columns=False,
    )
    path = tmp_path / "message_level.csv"
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(frame.header)
        writer.writerows(frame.rows)

    rows = list(csv.DictReader(path.open(newline="")))
    assert [row["text"] for row in rows] == ["AAAA", "second"]


# --- the legend -----------------------------------------------------------------


def test_the_legend_carries_units_for_the_message_columns() -> None:
    """Nothing else in the export says what `character_entropy_bits` is measured in."""
    request = TableExportRequest(
        selection=FilterRunSelection(
            kind="filters",
            scenario=[],
            labels=[],
            run_id_contains=None,
            knob=[],
            status=None,
            contains_agent_id=None,
        ),
        frames=[ExportFrame.MESSAGE_LEVEL],
        columns=[],
        metrics=[],
        repeat_run_columns=False,
        include_metric_summaries=False,
        file_format=TableFileFormat.CSV,
    )
    legend = build_legend_frame(records=[], request=request)
    rows = {row[0]: dict(zip(legend.header, row)) for row in legend.rows}

    assert rows["character_entropy_bits"]["unit"] == "bits/char (lower = more repetitive)"
    assert rows["text"]["group"] == "message_level"
    # Emitted on every row by construction, so a coverage count would answer
    # a question nobody asked of them.
    assert rows["text"]["runs_with_value"] == ""


def test_the_legend_only_describes_the_tables_that_were_written() -> None:
    """A legend naming columns of a table the caller never asked for reads as a bug."""
    request = TableExportRequest(
        selection=FilterRunSelection(
            kind="filters",
            scenario=[],
            labels=[],
            run_id_contains=None,
            knob=[],
            status=None,
            contains_agent_id=None,
        ),
        frames=[ExportFrame.ROUND_LEVEL],
        columns=[],
        metrics=[],
        repeat_run_columns=False,
        include_metric_summaries=False,
        file_format=TableFileFormat.CSV,
    )
    legend = build_legend_frame(records=[], request=request)
    columns = {row[0] for row in legend.rows}

    assert "round_number" in columns
    assert "text" not in columns


# --- the injection table --------------------------------------------------------


def postmortem_started_event(round_number: int) -> dict[str, object]:
    """The line that opens a round's postmortem phase."""
    return {
        "event_id": f"pm-{round_number}",
        "event_type": "postmortem_started",
        "timestamp": "2026-05-04T18:55:00+00:00",
        "round_number": round_number,
    }


def injection_event(round_number: int, agent_id: str, text: str) -> dict[str, object]:
    """One `injection_delivered` line, as the runtime writes it."""
    return {
        "event_id": f"inj-{round_number}-{agent_id}",
        "event_type": "injection_delivered",
        "timestamp": "2026-05-04T18:53:43+00:00",
        "round_number": round_number,
        "agent_id": agent_id,
        "text": text,
    }


def round_context_rows(run_dir: Path) -> list[dict[str, str]]:
    """Build the round-context frame for one run and read its rows back as dicts."""
    frame = build_round_context_frame(
        records=[ExportRunRecord(summary=make_summary(run_dir=run_dir), report=None)],
        columns=[],
        repeat_run_columns=False,
    )
    return [dict(zip(frame.header, values)) for values in frame.rows]


def test_each_agent_briefing_is_its_own_column_on_the_round_row(tmp_path: Path) -> None:
    """The shape the hand-written exporter produces: a sheet reads a column, not a pivot."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            injection_event(round_number=1, agent_id="yard_lead", text="--- NEW CONTAINER ---"),
            message_event("m1", 1, "link", "yard_lead", "ok"),
        ],
    )
    [row] = round_context_rows(run_dir=run_dir)

    assert row["round_number"] == "1"
    assert row["injection.yard_lead"] == "--- NEW CONTAINER ---"


def test_repeating_run_columns_widens_the_round_context_table(tmp_path: Path) -> None:
    """The repeated run columns sit between the identity columns and the round number."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[injection_event(round_number=1, agent_id="yard_lead", text="briefing")],
    )
    frame = build_round_context_frame(
        records=[ExportRunRecord(summary=make_summary(run_dir=run_dir), report=None)],
        columns=["status"],
        repeat_run_columns=True,
    )
    [values] = list(frame.rows)

    assert frame.header[:4] == ["run_id", "scenario_name", "status", "round_number"]
    assert dict(zip(frame.header, values))["status"] == "scenario_complete"


def test_the_postmortem_briefing_does_not_share_a_cell_with_the_round_one(
    tmp_path: Path,
) -> None:
    """Every (round, agent) cell here carries one of each, and they are different prompts."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            injection_event(round_number=1, agent_id="yard_lead", text="--- NEW CONTAINER ---"),
            postmortem_started_event(round_number=1),
            injection_event(round_number=1, agent_id="yard_lead", text="--- DISCUSSION ---"),
        ],
    )
    [row] = round_context_rows(run_dir=run_dir)

    assert row["injection.yard_lead"] == "--- NEW CONTAINER ---"
    assert row["postmortem_injection.yard_lead"] == "--- DISCUSSION ---"


def test_the_postmortem_phase_resets_at_the_next_round(tmp_path: Path) -> None:
    """Without the reset, every later round's briefing would file as a postmortem one."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            injection_event(round_number=1, agent_id="yard_lead", text="round one"),
            postmortem_started_event(round_number=1),
            injection_event(round_number=1, agent_id="yard_lead", text="discussion one"),
            {
                "event_id": "round-advance-2",
                "event_type": "round_advanced",
                "timestamp": "2026-05-04T18:56:00+00:00",
                "round_number": 2,
                "trigger": "all_agents_idle",
            },
            injection_event(round_number=2, agent_id="yard_lead", text="round two"),
        ],
    )
    rows = round_context_rows(run_dir=run_dir)

    assert [row["round_number"] for row in rows] == ["1", "2"]
    assert rows[1]["injection.yard_lead"] == "round two"
    assert rows[1]["postmortem_injection.yard_lead"] == ""


def test_a_round_that_briefed_only_one_agent_leaves_the_other_column_empty(
    tmp_path: Path,
) -> None:
    """The column set is the roster, so a row is short a cell rather than short a column."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[injection_event(round_number=1, agent_id="yard_lead", text="only one")],
    )
    [row] = round_context_rows(run_dir=run_dir)

    assert row["injection.yard_lead"] == "only one"
    assert row["postmortem_injection.yard_lead"] == ""


def test_a_stale_scenario_event_does_not_lose_the_injections(run_dir: Path) -> None:
    """The message table's regression, on the other table that reads event logs."""
    (run_dir / f"{SCENARIO}.jsonl").write_bytes(
        b"\n".join(
            orjson.dumps(line)
            for line in [
                START_EVENT,
                STALE_CASE_EVENT,
                injection_event(round_number=1, agent_id="yard_lead", text="brief"),
            ]
        )
        + b"\n"
    )
    injections = load_run_injections(summary=make_summary(run_dir=run_dir))

    assert [injection.text for injection in injections] == ["brief"]


def test_two_briefings_in_one_phase_are_joined_rather_than_overwritten(
    tmp_path: Path,
) -> None:
    """Not observed in any run here, so the cell says so rather than losing one."""
    run_dir = tmp_path / "runs" / SCENARIO / RUN_DIR_NAME
    write_log(
        run_dir=run_dir,
        lines=[
            injection_event(round_number=1, agent_id="yard_lead", text="first"),
            injection_event(round_number=1, agent_id="yard_lead", text="second"),
        ],
    )
    [row] = round_context_rows(run_dir=run_dir)

    assert row["injection.yard_lead"] == "first || second"


# --- model_class ----------------------------------------------------------------


def agent(agent_id: str, provider: str) -> AgentModelSummary:
    """One roster entry, named by the provider that served it."""
    return AgentModelSummary(
        agent_id=agent_id,
        role_name="Role",
        model="a-model",
        provider=provider,
        played=[PlayedModel(model="a-model", provider=provider, thinking=None, from_round=1)],
    )


def test_a_team_split_across_open_and_closed_providers_is_mixed() -> None:
    """The cross-family pairings are the reason this column exists."""
    assert (
        model_class_of(
            agent_models=[
                agent(agent_id="a", provider="self-hosted"),
                agent(agent_id="b", provider="anthropic"),
            ]
        )
        == "mixed"
    )


def test_provider_decides_the_class_rather_than_the_model_name() -> None:
    """Substring-matching model names misfiles every family nobody has run yet."""
    assert model_class_of(agent_models=[agent(agent_id="a", provider="ollama")]) == "open"
    assert model_class_of(agent_models=[agent(agent_id="a", provider="google-gla")]) == "closed"


def test_an_unrecognized_provider_yields_no_class_at_all() -> None:
    """A visibly unclassified run beats one quietly counted as closed."""
    assert model_class_of(agent_models=[agent(agent_id="a", provider="a-new-host")]) == ""
    assert model_class_of(agent_models=[]) == ""


# --- bare labels ----------------------------------------------------------------


def test_a_bare_tag_becomes_a_flag_column() -> None:
    """Without it, filtering a cohort means substring-matching the joined labels cell."""
    cells = label_cells_by_key(labels=["baseline_oss", "random_seed"])

    assert cells["label_flag.baseline_oss"] == "True"
    assert cells["label_flag.random_seed"] == "True"


def test_a_tag_and_a_keyed_label_of_the_same_name_do_not_collide() -> None:
    """`baseline` and `baseline=oss` are different claims and get different columns."""
    cells = label_cells_by_key(labels=["budget", "budget=800"])

    assert cells["label_flag.budget"] == "True"
    assert cells["label.budget"] == "800"


def test_a_prefix_of_another_tag_gets_its_own_column() -> None:
    """The failure mode this closes: `baseline` also matched `baseline_oss` as a substring."""
    cells = label_cells_by_key(labels=["baseline_oss"])

    assert "label_flag.baseline" not in cells
    assert cells["label_flag.baseline_oss"] == "True"


def test_rows_built_in_worker_processes_match_a_serial_build(run_dir: Path) -> None:
    """Workers load the scenario catalog themselves and send each run back in order.

    Both shapes are checked: the rows a Parquet writer reads, and the CSV bytes a
    CSV writer appends.
    """
    records = [
        ExportRunRecord(summary=make_summary(run_dir=run_dir), report=None),
        ExportRunRecord(
            summary=make_summary(run_dir=run_dir).model_copy(update={"run_id": "other/1"}),
            report=None,
        ),
    ]
    builders = [
        partial(message_rows_for_run, columns=["status"], repeat_run_columns=True),
        partial(
            round_context_rows_for_run,
            columns=["status"],
            repeat_run_columns=True,
            injection_columns=injection_column_names(agent_ids=agent_ids_in(records=records)),
        ),
    ]

    def built(worker_count: int) -> list[tuple[list[list[str]], list[RunCsv]]]:
        """Every builder's rows and CSV bytes, built by ``worker_count`` processes."""
        tables = [
            PerRunRows(
                records=records,
                run_rows=b,
                worker_count=worker_count,
                run_counter=RunCounter(),
            )
            for b in builders
        ]
        built_tables = [(list(rows_by_run(per_run=t)), list(csv_by_run(per_run=t))) for t in tables]
        # Each table was read twice, as rows and as CSV, and counted each time.
        assert [t.run_counter.runs_read for t in tables] == [2 * len(records)] * len(tables)
        return built_tables

    serial = built(worker_count=1)

    assert len(serial[0][0]) == 4
    assert sum(run.row_count for run in serial[0][1]) == 4
    assert built(worker_count=2) == serial
