"""How `write_frame_as_parquet` types a table's columns, and what it refuses or cleans up.

Each test writes a small table of text cells and reads the written file's schema back.
"""

from pathlib import Path

import pyarrow.parquet as pq
import pytest

from glossogen.run_export import frame_parquet_writer
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.frame_parquet_writer import DuplicateColumnError, write_frame_as_parquet


def written_types(tmp_path: Path, header: list[str], rows: list[list[str]]) -> dict[str, str]:
    """Each column of the table written from ``rows`` and its Arrow type."""
    tally = write_frame_as_parquet(
        frame=CsvFrame(name="table", header=header, rows=iter(rows)),
        table_dir=tmp_path / "out",
        scratch_dir=tmp_path,
        shard_bytes=None,
    )
    schema = pq.read_schema(tally.files[0])  # pyright: ignore[reportUnknownMemberType]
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


def test_a_repeated_column_name_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DuplicateColumnError, match="timestamp"):
        written_types(tmp_path=tmp_path, header=["timestamp", "timestamp"], rows=[["a", "b"]])


def test_a_failed_write_deletes_its_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first batch is written to a file before the second one fails."""
    monkeypatch.setattr(frame_parquet_writer, "_BATCH_ROWS", 1)
    real_typed_table = frame_parquet_writer._typed_table  # pyright: ignore[reportPrivateUsage]
    calls: list[int] = []

    def fail_on_second_batch(**kwargs: object) -> object:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk full")
        return real_typed_table(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(frame_parquet_writer, "_typed_table", fail_on_second_batch)

    with pytest.raises(RuntimeError, match="disk full"):
        written_types(tmp_path=tmp_path, header=["v"], rows=[["1"], ["2"]])
    assert list((tmp_path / "out").iterdir()) == []
