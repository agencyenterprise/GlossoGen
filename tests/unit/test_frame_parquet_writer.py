"""How `write_frame_as_parquet` types a table's columns, and what it refuses.

Each test writes a small table of text cells to a file and reads its schema back.
"""

import io
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from glossogen.run_export.column_kinds import ColumnKind
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.export_limits import ExportTooLargeError
from glossogen.run_export.export_request_models import TableFileFormat
from glossogen.run_export.frame_parquet_writer import (
    DuplicateColumnError,
    run_column_kinds,
    write_frame_as_parquet,
)
from glossogen.run_export.run_metadata_columns import RUN_METADATA_COLUMN_KINDS, run_metadata_cells
from glossogen.run_export.table_export_archive import write_frames_to_directory
from tests.fakes.export_run_records import make_agent, make_record, make_summary


def written_types(tmp_path: Path, header: list[str], rows: list[list[str]]) -> dict[str, str]:
    """Each column of the table written from ``rows`` and its Arrow type."""
    path = tmp_path / "table.parquet"
    with path.open("wb") as handle:
        write_frame_as_parquet(
            frame=CsvFrame(
                name="table", header=header, rows=iter(rows), per_run=None, run_counter=None
            ),
            destination=handle,
            run_kinds={},
            check=None,
            scratch_check=None,
        )
    schema = pq.read_schema(path)  # pyright: ignore[reportUnknownMemberType]
    return {str(field.name): str(field.type) for field in schema}


def test_integers_and_floats_merge_to_float(tmp_path: Path) -> None:
    assert written_types(tmp_path=tmp_path, header=["v"], rows=[["1"], ["2.5"], [""]]) == {
        "v": "double"
    }


def test_a_column_of_true_and_false_is_boolean(tmp_path: Path) -> None:
    assert written_types(tmp_path=tmp_path, header=["v"], rows=[["True"], ["False"]]) == {
        "v": "bool"
    }


def test_any_other_mix_is_text(tmp_path: Path) -> None:
    assert written_types(tmp_path=tmp_path, header=["v"], rows=[["1"], ["True"]]) == {"v": "string"}


def test_identifier_and_text_columns_of_digits_stay_text(tmp_path: Path) -> None:
    header = ["run_dir_name", "text", "sender_model", "agent_role", "injection.a"]
    assert written_types(
        tmp_path=tmp_path, header=header, rows=[["42"] * len(header)]
    ) == dict.fromkeys(header, "string")


def test_an_empty_column_takes_its_declared_kind(tmp_path: Path) -> None:
    """The type of a column no selected run filled does not depend on the selection."""
    header = ["metric.x", "metric_rounds.x", "chars", "total_cost_usd", "has_note", "knob.k"]
    assert written_types(tmp_path=tmp_path, header=header, rows=[[""] * len(header)]) == {
        "metric.x": "double",
        "metric_rounds.x": "int64",
        "chars": "int64",
        "total_cost_usd": "double",
        "has_note": "bool",
        "knob.k": "string",
    }


def test_a_declared_float_stays_float_when_every_value_is_whole(tmp_path: Path) -> None:
    assert written_types(
        tmp_path=tmp_path, header=["duration_seconds", "metric.x"], rows=[["12", "1"]]
    ) == {"duration_seconds": "double", "metric.x": "double"}


def test_a_number_with_padding_stays_text(tmp_path: Path) -> None:
    """``007`` and ``1.50`` would not read back as the text the run recorded."""
    assert written_types(tmp_path=tmp_path, header=["a", "b"], rows=[["007", "1.50"]]) == {
        "a": "string",
        "b": "string",
    }


def test_infinity_and_nan_are_floats(tmp_path: Path) -> None:
    assert written_types(
        tmp_path=tmp_path, header=["v"], rows=[["inf"], ["-inf"], ["nan"], ["2.5"]]
    ) == {"v": "double"}


def test_utc_times_are_timestamps_and_other_offsets_stay_text(tmp_path: Path) -> None:
    """A Parquet timestamp drops the offset, so only a UTC time reads back as written."""
    assert written_types(
        tmp_path=tmp_path,
        header=["utc", "offset", "naive"],
        rows=[
            ["2026-10-16T14:45:38.879629+00:00", "2026-10-16T16:45:38+02:00", "2026-10-16T14:45"],
            ["2026-10-16T14:45:32+00:00", "", ""],
        ],
    ) == {"utc": "timestamp[us, tz=UTC]", "offset": "string", "naive": "string"}


def test_the_run_and_message_times_are_declared_timestamps(tmp_path: Path) -> None:
    header = ["timestamp", "message_timestamp"]
    assert written_types(tmp_path=tmp_path, header=header, rows=[["", ""]]) == dict.fromkeys(
        header, "timestamp[us, tz=UTC]"
    )


def test_a_timestamp_reads_back_as_the_same_moment(tmp_path: Path) -> None:
    path = tmp_path / "table.parquet"
    with path.open("wb") as handle:
        write_frame_as_parquet(
            frame=CsvFrame(
                name="table",
                header=["message_timestamp"],
                rows=iter([["2026-10-16T14:45:38.879629+00:00"]]),
                per_run=None,
                run_counter=None,
            ),
            destination=handle,
            run_kinds={},
            check=None,
            scratch_check=None,
        )
    table = pq.read_table(path)  # pyright: ignore[reportUnknownMemberType]
    [value] = table.column("message_timestamp").to_pylist()
    assert value == datetime(2026, 10, 16, 14, 45, 38, 879629, tzinfo=UTC)


def test_an_empty_message_keeps_its_empty_text(tmp_path: Path) -> None:
    """Every message has a text, so a blank there is an empty message, not a missing one."""
    path = tmp_path / "table.parquet"
    with path.open("wb") as handle:
        write_frame_as_parquet(
            frame=CsvFrame(
                name="table",
                header=["text", "delivered_text", "team_id"],
                rows=iter([["", "", ""], ["hi", "hi", "team_a"]]),
                per_run=None,
                run_counter=None,
            ),
            destination=handle,
            run_kinds={},
            check=None,
            scratch_check=None,
        )
    table = pq.read_table(path)  # pyright: ignore[reportUnknownMemberType]
    assert table.column("text").to_pylist() == ["", "hi"]
    assert table.column("delivered_text").to_pylist() == ["", "hi"]
    assert table.column("team_id").to_pylist() == [None, "team_a"]


def test_a_repeated_column_name_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DuplicateColumnError, match="timestamp"):
        written_types(tmp_path=tmp_path, header=["timestamp", "timestamp"], rows=[["a", "b"]])


def test_the_scratch_check_sees_the_scratch_file_grow() -> None:
    """A download is refused while its rows are typed, before any Parquet is written."""
    sizes: list[int] = []

    def refuse_past_one_byte(total_bytes: int) -> None:
        sizes.append(total_bytes)
        if total_bytes > 1:
            raise ExportTooLargeError("too large")

    with pytest.raises(ExportTooLargeError):
        write_frame_as_parquet(
            frame=CsvFrame(
                name="table",
                header=["v"],
                rows=iter([["1"], ["2"]]),
                per_run=None,
                run_counter=None,
            ),
            destination=io.BytesIO(),
            run_kinds={},
            check=None,
            scratch_check=refuse_past_one_byte,
        )
    assert sizes and sizes[-1] > 1


def test_rows_split_over_several_batches_keep_their_order_and_types(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scratch check runs every few rows, and each batch keeps the whole table's types."""
    monkeypatch.setattr("glossogen.run_export.frame_parquet_writer._BATCH_ROWS", 2)
    monkeypatch.setattr("glossogen.run_export.frame_parquet_writer._SCRATCH_CHECK_EVERY_ROWS", 2)
    sizes: list[int] = []

    def record_size(total_bytes: int) -> None:
        sizes.append(total_bytes)

    path = tmp_path / "table.parquet"
    with path.open("wb") as handle:
        write_frame_as_parquet(
            frame=CsvFrame(
                name="table",
                header=["n", "v"],
                rows=iter([["1", "1"], ["2", "2"], ["3", "3"], ["4", "4"], ["5", "5.5"]]),
                per_run=None,
                run_counter=None,
            ),
            destination=handle,
            run_kinds={},
            check=None,
            scratch_check=record_size,
        )
    table = pq.read_table(path)  # pyright: ignore[reportUnknownMemberType]
    assert table.column("n").to_pylist() == [1, 2, 3, 4, 5]
    assert table.column("v").to_pylist() == [1.0, 2.0, 3.0, 4.0, 5.5]
    assert len(sizes) == 3
    assert sizes == sorted(sizes)


def test_a_run_column_keeps_its_run_kind_in_a_table_no_row_fills(tmp_path: Path) -> None:
    """A message table with no message still types a run's integer knob as an integer."""
    path = tmp_path / "table.parquet"
    with path.open("wb") as handle:
        write_frame_as_parquet(
            frame=CsvFrame(
                name="message_level",
                header=["run_id", "knob.k"],
                rows=iter([]),
                per_run=None,
                run_counter=None,
            ),
            destination=handle,
            run_kinds={"knob.k": ColumnKind.INT64},
            check=None,
            scratch_check=None,
        )
    schema = pq.read_schema(path)  # pyright: ignore[reportUnknownMemberType]
    assert str(schema.field("knob.k").type) == "int64"


def test_run_column_kinds_read_every_selected_run() -> None:
    """A knob that is whole in one run and fractional in another is a float everywhere."""
    agent = make_agent(agent_id="field_observer", model="m", provider="p")
    records = [
        make_record(
            run_id=f"veyru/{index}",
            scenario_name="veyru",
            scenario_config={"budget": budget, "mode": "fast"},
            labels=["baseline"],
            agents=[agent],
            measurements=None,
            total_cost_usd=0.5,
            current_round=3,
        )
        for index, budget in enumerate([2, 2.5])
    ]
    kinds = run_column_kinds(records=records)
    assert kinds["knob.budget"] == ColumnKind.FLOAT64
    assert kinds["knob.mode"] == ColumnKind.STRING
    assert kinds["label_flag.baseline"] == ColumnKind.BOOL
    assert kinds["agent_model.field_observer"] == ColumnKind.STRING


def test_a_failed_table_is_deleted_from_the_directory(tmp_path: Path) -> None:
    """The tables written before it stay."""

    def failing_rows() -> Iterator[list[str]]:
        yield ["1"]
        raise RuntimeError("event log unreadable")

    with pytest.raises(RuntimeError, match="event log unreadable"):
        write_frames_to_directory(
            frames=[
                CsvFrame(
                    name="good", header=["v"], rows=iter([["1"]]), per_run=None, run_counter=None
                ),
                CsvFrame(
                    name="bad", header=["v"], rows=failing_rows(), per_run=None, run_counter=None
                ),
            ],
            legend=CsvFrame(
                name="columns", header=["column"], rows=iter([]), per_run=None, run_counter=None
            ),
            out_dir=tmp_path,
            file_format=TableFileFormat.PARQUET,
            run_kinds={},
        )
    assert sorted(path.name for path in tmp_path.iterdir()) == ["good.parquet"]


def test_every_run_metadata_column_declares_a_kind() -> None:
    summary = make_summary(
        run_id="veyru/1",
        scenario_name="veyru",
        scenario_config={},
        labels=[],
        agents=[make_agent(agent_id="field_observer", model="m", provider="p")],
        total_cost_usd=0.5,
        current_round=3,
        has_evaluation=True,
    )

    assert list(run_metadata_cells(summary=summary)) == list(RUN_METADATA_COLUMN_KINDS)
