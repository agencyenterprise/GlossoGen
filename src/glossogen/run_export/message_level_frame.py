"""The message table: one row per channel message, with what it said and how it reads.

The finest observation a run holds, and the one a language study is actually
about. The other three tables aggregate it: `mean_chars_per_message` is the mean
of the `chars` column, `language_repetition` the mean of `repetition_factor`.
Having the rows means a distribution can be looked at instead of a mean, and a
message can be read next to its own numbers.

Every channel is exported, not only the primary one, with `channel_id` and
`is_primary_channel` to filter on. A scenario's other channels carry the coordination
that explains what happened on the budgeted one (veyru's postmortem is where a
protocol gets agreed), so dropping them would decide for the reader what counts
as data.

`team_id` is on these rows even though a `Measurement` has no such field: the
scenario's primary-channel declaration ties a channel to a team, so at message
level the team is known without parsing it back out of a metric name.
"""

import logging
from functools import partial

from glossogen.run_export.agent_identity_columns import (
    AgentIdentity,
    agent_model_by_id,
    identity_in_round,
)
from glossogen.run_export.column_kinds import ColumnKind
from glossogen.run_export.csv_cell_text import render_number
from glossogen.run_export.csv_frame import CsvFrame
from glossogen.run_export.export_run_record import ExportRunRecord
from glossogen.run_export.lineage_columns import COPIED_FROM_SOURCE_COLUMN
from glossogen.run_export.parallel_run_rows import (
    PerRunRows,
    export_worker_count,
    rows_by_run,
)
from glossogen.run_export.round_level_frame import ROUND_NUMBER_COLUMN
from glossogen.run_export.run_context_columns import run_context_header, run_context_prefix
from glossogen.run_export.run_counter import RunCounter
from glossogen.run_export.run_message_records import ExportMessage, load_run_messages

logger = logging.getLogger(__name__)

MESSAGE_LEVEL_FRAME_NAME = "message_level"

# Each column's type in a Parquet export, in emission order.
MESSAGE_COLUMN_KINDS: dict[str, ColumnKind] = {
    ROUND_NUMBER_COLUMN: ColumnKind.INT64,
    "channel_id": ColumnKind.STRING,
    "is_primary_channel": ColumnKind.BOOL,
    "team_id": ColumnKind.STRING,
    "message_index_in_round": ColumnKind.INT64,
    "message_id": ColumnKind.STRING,
    "sender_agent_id": ColumnKind.STRING,
    "sender_role": ColumnKind.STRING,
    "sender_model": ColumnKind.STRING,
    "sender_provider": ColumnKind.STRING,
    "sender_display_name": ColumnKind.STRING,
    "message_timestamp": ColumnKind.TIMESTAMP,
    COPIED_FROM_SOURCE_COLUMN: ColumnKind.BOOL,
    "chars": ColumnKind.INT64,
    "pixels": ColumnKind.INT64,
    "character_entropy_bits": ColumnKind.FLOAT64,
    "gzip_compression_ratio": ColumnKind.FLOAT64,
    "repetition_factor": ColumnKind.FLOAT64,
    "text": ColumnKind.STRING,
    "delivered_text": ColumnKind.STRING,
}

MESSAGE_COLUMNS: tuple[str, ...] = tuple(MESSAGE_COLUMN_KINDS)

# Every message has both texts, so an empty cell in these is an empty message rather
# than a missing value.
MESSAGE_TEXT_COLUMNS: tuple[str, ...] = ("text", "delivered_text")


# The numeric columns a reader needs a unit for. The rest are identifiers or
# text, where the column name is the whole story.
MESSAGE_COLUMN_UNITS: dict[str, str] = {
    "chars": "characters",
    "pixels": "painted pixels (canvas drawings only)",
    "character_entropy_bits": "bits/char (lower = more repetitive)",
    "gzip_compression_ratio": "compressed/original bytes (lower = more compressible)",
    "repetition_factor": "encodings per information unit (x; 1.0 = no repetition)",
}


def message_level_header(columns: list[str], repeat_run_columns: bool) -> list[str]:
    """Return the frame's column names in emission order."""
    header = run_context_header(columns=columns, repeat_run_columns=repeat_run_columns)
    header.extend(MESSAGE_COLUMNS)
    return header


def _message_cells(
    message: ExportMessage,
    primary_resolved: bool,
    sender: AgentIdentity,
) -> list[str]:
    """Render one message's own columns."""
    is_primary = ""
    team_id = ""
    if primary_resolved:
        is_primary = str(message.is_primary)
        team_id = message.team_id
    return [
        str(message.round_number),
        message.channel_id,
        is_primary,
        team_id,
        str(message.index_in_round),
        message.message_id,
        message.sender_agent_id,
        sender.role,
        sender.model,
        sender.provider,
        message.sender_display_name,
        message.timestamp.isoformat(),
        str(message.copied_from_source),
        _render_count(value=message.chars),
        _render_count(value=message.pixels),
        render_number(value=message.character_entropy_bits),
        render_number(value=message.gzip_compression_ratio),
        render_number(value=message.repetition_factor),
        message.text,
        message.delivered_text,
    ]


def _render_count(value: int | None) -> str:
    """A count cell, empty when the message has no such count."""
    if value is None:
        return ""
    return str(value)


def message_rows_for_run(
    record: ExportRunRecord,
    columns: list[str],
    repeat_run_columns: bool,
) -> list[list[str]]:
    """Return one run's message rows, or none when its event log cannot be read."""
    roster = agent_model_by_id(agent_models=record.summary.agent_models)
    prefix = run_context_prefix(
        record=record, columns=columns, repeat_run_columns=repeat_run_columns
    )
    try:
        run_messages = load_run_messages(summary=record.summary)
    except OSError:
        logger.exception(
            "Could not read the event log for %s; exporting the other runs' messages",
            record.summary.run_id,
        )
        return []
    return [
        prefix
        + _message_cells(
            message=message,
            primary_resolved=run_messages.primary_resolved,
            sender=identity_in_round(
                agent=roster.get(message.sender_agent_id),
                round_number=message.round_number,
            ),
        )
        for message in run_messages.messages
    ]


def build_message_level_frame(
    records: list[ExportRunRecord],
    columns: list[str],
    repeat_run_columns: bool,
) -> CsvFrame:
    """Build the one-row-per-message table.

    Each run's event log is read as its rows are needed, in worker processes for a
    large selection, so only a bounded number of runs' messages are held at once.
    """
    per_run = PerRunRows(
        records=records,
        run_rows=partial(
            message_rows_for_run, columns=columns, repeat_run_columns=repeat_run_columns
        ),
        worker_count=export_worker_count(run_count=len(records)),
        run_counter=RunCounter(),
    )
    return CsvFrame(
        name=MESSAGE_LEVEL_FRAME_NAME,
        header=message_level_header(columns=columns, repeat_run_columns=repeat_run_columns),
        rows=rows_by_run(per_run=per_run),
        per_run=per_run,
        run_counter=per_run.run_counter,
    )
