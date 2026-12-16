"""Choosing the Parquet type of each column of a table built as text cells.

The export's tables render every value as text, so a column's type is read back from
the cells: a column is boolean, integer or float only when every non-empty cell is one,
and text otherwise. A cell counts as a number only when Python writes that number back
as the same text, so ``007`` and ``1.50`` stay text rather than becoming ``7`` and
``1.5``. An empty cell is a null in every type, so a missing measurement never turns
into ``0``.

Identifier and free-text columns are always text. A run directory name is digits, and
a message can be digits, and neither is a number. A column that held only empty cells
takes the kind its caller names for it, so a metric that no selected run reported is
still a numeric column.
"""

import re
from enum import StrEnum

import pyarrow as pa

# 19 digits bound the int64 range, and keep int() under Python's limit on digits.
_INT_RE = re.compile(r"-?[0-9]{1,19}")
_FLOAT_RE = re.compile(r"-?(?:inf|(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:e[-+]?[0-9]+)?)")
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_TRUE_TEXT = "True"
_FALSE_TEXT = "False"


class ColumnKind(StrEnum):
    """The Parquet type a column is written as."""

    BOOL = "bool"
    INT64 = "int64"
    FLOAT64 = "float64"
    STRING = "string"


_ARROW_TYPES: dict[ColumnKind, pa.DataType] = {
    ColumnKind.BOOL: pa.bool_(),
    ColumnKind.INT64: pa.int64(),
    ColumnKind.FLOAT64: pa.float64(),
    ColumnKind.STRING: pa.string(),
}


def arrow_type(kind: ColumnKind) -> pa.DataType:
    """The Arrow type a column of ``kind`` is written with."""
    return _ARROW_TYPES[kind]


def typed_cell(cell: str, kind: ColumnKind) -> bool | int | float | str | None:
    """The value of one cell in a column of ``kind``; an empty cell is ``None``."""
    if cell == "":
        return None
    if kind == ColumnKind.BOOL:
        return cell == _TRUE_TEXT
    if kind == ColumnKind.INT64:
        return int(cell)
    if kind == ColumnKind.FLOAT64:
        return float(cell)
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
    return ColumnKind.STRING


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


class ColumnKindTracker:
    """Reads a table's rows as they stream past and keeps each column's kind."""

    def __init__(
        self,
        header: list[str],
        text_columns: frozenset[str],
        empty_column_kinds: dict[str, ColumnKind],
    ) -> None:
        self._header = header
        self._text_columns = text_columns
        self._empty_column_kinds = empty_column_kinds
        self._kinds: list[ColumnKind | None] = [None] * len(header)

    def observe(self, row: list[str]) -> None:
        """Widen each column's kind to hold this row's cell."""
        for index, cell in enumerate(row):
            if cell == "" or self._kinds[index] == ColumnKind.STRING:
                continue
            self._kinds[index] = merged_kind(
                current=self._kinds[index], cell_kind=kind_of_cell(cell=cell)
            )

    def kinds(self) -> dict[str, ColumnKind]:
        """Each column's kind.

        A text column is text. A column that held no value takes its kind from
        ``empty_column_kinds``, and is text when that names no kind for it.
        """
        result: dict[str, ColumnKind] = {}
        for column, kind in zip(self._header, self._kinds, strict=True):
            if column in self._text_columns:
                result[column] = ColumnKind.STRING
                continue
            if kind is None:
                result[column] = self._empty_column_kinds.get(column, ColumnKind.STRING)
                continue
            result[column] = kind
        return result
