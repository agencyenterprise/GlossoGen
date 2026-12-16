"""Choosing the Parquet type of each column of a table built as text cells.

The export's tables render every value as text, so a column's type is read back from
the cells: a column is boolean, integer, float or timestamp only when every non-empty
cell is one, and text otherwise. A cell counts as a number or a time only when Python
writes that value back as the same text, so ``007`` and ``1.50`` stay text rather than
becoming ``7`` and ``1.5``. A time must be in UTC, written as ``+00:00``, because a
Parquet timestamp keeps the instant and drops the offset it was written with. An empty
cell is a null in every type, so a missing measurement never turns into ``0``.

``nan`` and ``inf`` are floats. Which columns are always text, and which kind a column
starts from, is up to the caller.
"""

import logging
import re
from datetime import datetime, timedelta
from enum import StrEnum

import pyarrow as pa

logger = logging.getLogger(__name__)

# 19 digits bound the int64 range, and keep int() under Python's limit on digits.
_INT_RE = re.compile(r"-?[0-9]{1,19}")
_FLOAT_RE = re.compile(r"-?(?:inf|nan|(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:e[-+]?[0-9]+)?)")
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_UTC_TIMESTAMP_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{6})?\+00:00"
)
_TRUE_TEXT = "True"
_FALSE_TEXT = "False"


class ColumnKind(StrEnum):
    """The Parquet type a column is written as."""

    BOOL = "bool"
    INT64 = "int64"
    FLOAT64 = "float64"
    STRING = "string"
    TIMESTAMP = "timestamp"


_ARROW_TYPES: dict[ColumnKind, pa.DataType] = {
    ColumnKind.BOOL: pa.bool_(),
    ColumnKind.INT64: pa.int64(),
    ColumnKind.FLOAT64: pa.float64(),
    ColumnKind.STRING: pa.string(),
    ColumnKind.TIMESTAMP: pa.timestamp("us", tz="UTC"),
}


def arrow_type(kind: ColumnKind) -> pa.DataType:
    """The Arrow type a column of ``kind`` is written with."""
    return _ARROW_TYPES[kind]


def typed_cell(cell: str, kind: ColumnKind) -> bool | int | float | datetime | str | None:
    """The value of one cell in a column of ``kind``; an empty cell is ``None``."""
    if cell == "":
        return None
    if kind == ColumnKind.BOOL:
        return cell == _TRUE_TEXT
    if kind == ColumnKind.INT64:
        return int(cell)
    if kind == ColumnKind.FLOAT64:
        return float(cell)
    if kind == ColumnKind.TIMESTAMP:
        return datetime.fromisoformat(cell)
    return cell


def kind_of_cell(cell: str) -> ColumnKind:
    """The narrowest kind that holds one non-empty cell."""
    if cell in (_TRUE_TEXT, _FALSE_TEXT):
        return ColumnKind.BOOL
    if _INT_RE.fullmatch(cell) is not None:
        value = int(cell)
        if _INT64_MIN <= value <= _INT64_MAX and str(value) == cell:
            return ColumnKind.INT64
    if _FLOAT_RE.fullmatch(cell) is not None and repr(float(cell)) == cell:
        return ColumnKind.FLOAT64
    if _is_utc_timestamp(cell=cell):
        return ColumnKind.TIMESTAMP
    return ColumnKind.STRING


def _is_utc_timestamp(cell: str) -> bool:
    """Whether ``cell`` is a UTC time that ``datetime.isoformat`` writes back unchanged."""
    if _UTC_TIMESTAMP_RE.fullmatch(cell) is None:
        return False
    try:
        value = datetime.fromisoformat(cell)
    except ValueError:
        logger.exception("%r has the shape of a UTC time but is not a valid one", cell)
        return False
    return value.utcoffset() == timedelta(0) and value.isoformat() == cell


def merged_kind(current: ColumnKind | None, cell_kind: ColumnKind) -> ColumnKind:
    """The kind of a column that held ``current`` and now also holds ``cell_kind``.

    ``current`` is ``None`` while the column has held only empty cells. Integers and
    floats merge to float; any other mix is text.
    """
    if current is None or current == cell_kind:
        return cell_kind
    if {current, cell_kind} == {ColumnKind.INT64, ColumnKind.FLOAT64}:
        return ColumnKind.FLOAT64
    return ColumnKind.STRING
