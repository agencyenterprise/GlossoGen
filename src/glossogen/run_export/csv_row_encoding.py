"""Encoding table rows as the bytes of a CSV file.

UTF-8 with no byte-order mark. A BOM makes Excel guess the encoding correctly on
a double-click, and it also leaves a stray character glued to the first column's
name when the file is read by the default settings of every data-frame library.
The second cost is worse: it corrupts an analysis, where the first only spoils a
preview.

`\\n` line endings, not the `\\r\\n` the CSV spec asks for, so the same selection
exports the same bytes on every platform. Everything that reads CSV accepts both.

Every cell passes through
:func:`~glossogen.run_export.csv_cell_text.spreadsheet_safe_cell` here, so the
frames themselves keep text verbatim for the Parquet tables of the dataset export.
"""

import csv
import io
from collections.abc import Iterable

from glossogen.run_export.csv_cell_text import spreadsheet_safe_cell


def encode_csv_rows(rows: Iterable[list[str]]) -> bytes:
    """Return ``rows`` as CSV bytes, each cell made spreadsheet-safe."""
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerows([spreadsheet_safe_cell(text=cell) for cell in row] for row in rows)
    return text.getvalue().encode("utf-8")
