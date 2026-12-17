"""The ceiling on one Parquet table's scratch file, and the error raised past it.

A Parquet table is typed from a scratch file of its rows, written to the server's
temporary directory before any Parquet byte is. The **table scratch** ceiling bounds
that file, per table, so a request too large to type is refused before it fills the
disk. It counts the rows as uncompressed JSON lines, the same order of bytes as the
uncompressed CSV.

The finished export file has no ceiling. The server writes it to its temporary
directory, and the browser downloads it from there straight to disk, so its size
never has to fit in a browser tab's memory.
"""

MAX_TABLE_SCRATCH_BYTES: int = 4 * 1024 * 1024 * 1024


class ExportTooLargeError(Exception):
    """A selection exceeds the table scratch ceiling.

    Carries the message a caller is shown, so the limit is stated once here and not
    reworded at each surface.
    """


def _gibibytes(count: int) -> str:
    """Render a byte count in GiB, to one decimal."""
    return f"{count / (1024 * 1024 * 1024):.1f} GiB"


def check_table_scratch_bytes(total_bytes: int) -> None:
    """Raise :class:`ExportTooLargeError` if one table's scratch file is over the ceiling."""
    if total_bytes > MAX_TABLE_SCRATCH_BYTES:
        raise ExportTooLargeError(
            f"One table's rows exceed {_gibibytes(MAX_TABLE_SCRATCH_BYTES)} before "
            "compression. Select fewer runs, drop the long tables, or use the glossogen "
            "export command, which writes to a directory and has no such limit."
        )
