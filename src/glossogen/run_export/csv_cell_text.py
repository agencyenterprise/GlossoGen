"""Turning a Python value into cell text, and making cell text safe for a CSV file.

Table builders render values with :func:`render_scalar`, :func:`render_number`,
:func:`render_json` and :func:`render_string_list`, and keep text verbatim. The CSV
writer passes every cell through :func:`spreadsheet_safe_cell`, so the dataset
export, which writes the same tables as Parquet, keeps agent text as it was written.

The CSV side solves two problems, both of which come from the cells carrying model
output.

Control characters. Agent messages and judge summaries contain them, and a
spreadsheet refuses a file that does. Stripping beats escaping here: none of them
mean anything in a data frame.

Embedded newlines. A newline inside a quoted field is legal CSV, and the
line-oriented tools people reach for first do not read it that way: `wc -l`
overcounts, `head` truncates mid-record, and a naive split lands half a row in the
next record. Every field that can contain one holds prose, where a space loses
nothing.

Leading characters a spreadsheet reads as a formula. A judge note really does
begin `@ notation established: '@B' means ...`, and Excel renders a cell starting
with `@` as `#NAME?`, losing the note without saying so. Such cells are prefixed
with an apostrophe, which Excel treats as "this is text" and does not display.

A leading `-` is guarded unless the cell is a number. A negative number keeps its
minus, and a cell such as `--- NEW ROUND ---`, which a spreadsheet would also read as
a formula, gets the apostrophe.

Floats keep their full repr. Rounding to a fixed number of decimals here would
silently discard precision a metric computed.

`nan` is written as an empty cell. The per-message scorers return it for text
they cannot score at all, and an empty cell is how this export says no number
exists. Writing the token `nan` would put a value in a numeric column that half
the readers parse as a string.
"""

import math
import re
from datetime import datetime
from typing import Any, cast

import orjson

# C0 minus tab, plus DEL and C1. Tab survives because it is a legal cell
# character that `csv` quotes correctly.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

_NEWLINE_RE = re.compile(r"\r\n|\r|\n")

MULTI_VALUE_SEPARATOR = "; "

_FORMULA_LEAD_CHARS = ("=", "+", "@", "\t")
_NUMBER_RE = re.compile(r"-(?:inf|[0-9]+\.?[0-9]*(?:e[-+]?[0-9]+)?|\.[0-9]+(?:e[-+]?[0-9]+)?)")


def guard_spreadsheet_formula(text: str) -> str:
    """Prefix an apostrophe when a spreadsheet would read the cell as a formula."""
    if text.startswith(_FORMULA_LEAD_CHARS):
        return f"'{text}"
    if text.startswith("-") and _NUMBER_RE.fullmatch(text) is None:
        return f"'{text}"
    return text


def sanitize_cell_text(text: str) -> str:
    """Strip control characters and flatten newlines to single spaces."""
    # A printable string holds no newline and no character either pattern matches,
    # and most cells are printable, so this skips both substitutions for them.
    if text.isprintable():
        return text
    without_newlines = _NEWLINE_RE.sub(" ", text)
    return _CONTROL_CHARS_RE.sub("", without_newlines)


def spreadsheet_safe_cell(text: str) -> str:
    """Make a finished cell safe for a CSV file: sanitized, then guarded against formula reading.

    Applied once per cell, not per fragment: only the first character
    of the whole cell decides how a spreadsheet reads it.
    """
    return guard_spreadsheet_formula(text=sanitize_cell_text(text=text))


def render_scalar(value: Any) -> str:
    """Render one knob, metric, or metadata value as cell text.

    Mappings and sequences become compact JSON with sorted keys, so a cell that
    cannot be a column stays machine-readable instead of becoming a Python repr.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        if value:
            return "True"
        return "False"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple, set, frozenset, dict)):
        return render_json(value=value)
    return str(value)


def render_number(value: float | None) -> str:
    """Render a numeric cell, empty when no number exists.

    ``None`` and ``nan`` both mean nothing was computed. A real ``0.0`` renders
    as ``0.0``, which is the distinction the whole export rests on.
    """
    if value is None:
        return ""
    if math.isnan(value):
        return ""
    return str(value)


def render_json(value: Any) -> str:
    """Render a container as compact JSON with sorted keys."""
    if isinstance(value, (set, frozenset)):
        # A JSON round trip cannot represent a set, and its iteration order is
        # not stable across processes, so it is sorted into a list first.
        return render_json(value=sorted(cast(frozenset[Any], value), key=str))
    return orjson.dumps(value, option=orjson.OPT_SORT_KEYS).decode("utf-8")


def render_string_list(values: list[str]) -> str:
    """Join multi-value cells with a separator that does not fight the format.

    A comma would need the whole cell quoted and still reads as a column break to
    anyone eyeballing the file.
    """
    return MULTI_VALUE_SEPARATOR.join(values)
