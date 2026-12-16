"""One run's channel messages, scored and ready to become table rows.

Reads the run's JSONL, which no other frame does. That is why the message table
is opt-in: the reports the other frames read are small, and an event log is not.
Messages are loaded one run at a time from inside the row generator, so a
500-run export holds one run's events at a time rather than all of them.

Only the event types this table is built from are parsed, and a line that
fails validation is skipped. An export spanning a scenario's whole history reads
logs written against older versions of its events, and one of those no longer
validating must not cost the export every other run's messages. See
`message_event_scan`.

Text is the pristine text the sender composed, resolved through the same index
the surprisal metrics use, so a scenario that rewrites outgoing messages (veyru's
channel noise) does not make the exported text disagree with the scores computed
over it. What the channel actually delivered is kept beside it, because under a
transform the difference is the experiment.

A canvas drawing has no text: both text columns write the drawing out as its
size and painted pixels, ``pixels`` counts them, and the text scores are empty.

A derived run's log opens with the events it copied from its source run, logged before
the run's own events start. Its messages are exported with the rest and marked
``copied_from_source``, so a table pooling a source with its derived runs can leave
the copies out.

The three per-message numbers are recomputed here rather than read from a report.
They are deterministic, stdlib-only, and defined per message, while a report
carries only their run-level mean. Surprisal (`perplexity`,
`english_ngram_surprisal`) is deliberately not among them: it needs the
`metrics-ml` extra, which a server that only browses runs does not install, and
an export that fails on a missing torch would be worse than one that omits a
column.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from glossogen.evaluation.metric_core.character_entropy import character_entropy_bits
from glossogen.evaluation.metric_core.gzip_compression import gzip_compression_ratio
from glossogen.evaluation.metric_core.pristine_text_index import (
    build_pristine_text_index,
    pristine_text_for,
)
from glossogen.models.event import MessageSent
from glossogen.run_export.message_event_scan import scan_message_events
from glossogen.run_export.message_repetition_sidecar import read_repetition_by_message_id
from glossogen.run_storage.derivation_manifest_reader import own_events_start
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.run_storage.run_summary_models import RunSummary
from glossogen.scenario_contract.primary_channel_resolution import resolve_recorded_primary_channels

logger = logging.getLogger(__name__)


class ExportMessage(NamedTuple):
    """One channel message, with everything the table reports about it."""

    round_number: int
    index_in_round: int
    channel_id: str
    is_primary: bool
    team_id: str
    message_id: str
    sender_agent_id: str
    sender_display_name: str
    timestamp: datetime
    copied_from_source: bool
    text: str
    delivered_text: str
    chars: int | None
    pixels: int | None
    character_entropy_bits: float | None
    gzip_compression_ratio: float | None
    repetition_factor: float | None


class MessageContent(NamedTuple):
    """A message's two text columns and the numbers computed from them.

    A drawing has ``pixels`` and no text scores; a text message has the
    text scores and no ``pixels``.
    """

    text: str
    delivered_text: str
    chars: int | None
    pixels: int | None
    character_entropy_bits: float | None
    gzip_compression_ratio: float | None


class ExportInjection(NamedTuple):
    """One briefing delivered to one agent, and which phase of the round delivered it."""

    round_number: int
    agent_id: str
    text: str
    chars: int
    in_postmortem: bool


class RunMessages(NamedTuple):
    """A run's messages, and whether its primary channels could be resolved.

    When ``primary_resolved`` is False, every message's ``is_primary`` and
    ``team_id`` say nothing and the table leaves both cells empty.

    What the scan could not parse is not carried here. It is logged where it is
    observed, and nothing downstream branches on it, so a field repeating it
    would be plumbing with one reader.
    """

    primary_resolved: bool
    messages: list[ExportMessage]


def load_run_injections(summary: RunSummary) -> list[ExportInjection]:
    """Read one run's delivered injections off disk, in delivery order."""
    scan = scan_message_events(
        log_path=event_log_path(run_dir=Path(summary.run_dir), scenario_name=summary.scenario_name)
    )
    return [
        ExportInjection(
            round_number=scanned.event.round_number,
            agent_id=scanned.event.agent_id,
            text=scanned.event.text,
            chars=len(scanned.event.text),
            in_postmortem=scanned.in_postmortem,
        )
        for scanned in scan.injections
    ]


def load_run_messages(summary: RunSummary) -> RunMessages:
    """Read one run's messages off disk, scored and ordered as the table emits them."""
    scan = scan_message_events(
        log_path=event_log_path(run_dir=Path(summary.run_dir), scenario_name=summary.scenario_name)
    )
    pristine = build_pristine_text_index(events=scan.send_results)
    repetition = read_repetition_by_message_id(run_dir=Path(summary.run_dir))
    own_events_from = own_events_start(run_dir=Path(summary.run_dir))
    primary = resolve_recorded_primary_channels(
        scenario_name=summary.scenario_name,
        scenario_config=summary.scenario_config,
        events=scan.created_channels,
    )
    if not primary.resolved:
        logger.info(
            "Exporting %s messages without primary-channel or team columns", summary.scenario_name
        )

    index_by_round_channel: dict[tuple[int, str], int] = {}
    messages: list[ExportMessage] = []
    for event in scan.messages:
        message = event.message
        key = (message.round_number, message.channel_id)
        index_by_round_channel[key] = index_by_round_channel.get(key, 0) + 1
        content = _message_content(event=event, pristine=pristine)
        messages.append(
            ExportMessage(
                round_number=message.round_number,
                index_in_round=index_by_round_channel[key],
                channel_id=message.channel_id,
                is_primary=message.channel_id in primary.team_by_channel,
                team_id=primary.team_by_channel.get(message.channel_id, ""),
                message_id=message.message_id,
                sender_agent_id=message.sender_agent_id,
                sender_display_name=message.sender_display_name,
                timestamp=message.timestamp,
                copied_from_source=_is_copied(
                    logged_at=event.timestamp, own_events_from=own_events_from
                ),
                text=content.text,
                delivered_text=content.delivered_text,
                chars=content.chars,
                pixels=content.pixels,
                character_entropy_bits=content.character_entropy_bits,
                gzip_compression_ratio=content.gzip_compression_ratio,
                repetition_factor=repetition.get(message.message_id),
            )
        )
    return RunMessages(primary_resolved=primary.resolved, messages=messages)


def _is_copied(logged_at: datetime, own_events_from: datetime | None) -> bool:
    """Whether an event was logged before the run's own events start, so copied from a source."""
    if own_events_from is None:
        return False
    return logged_at < own_events_from


def _message_content(event: MessageSent, pristine: dict[str, str]) -> MessageContent:
    """The text columns and per-message numbers of one message, drawing or text."""
    drawing = event.message.drawing
    if drawing is not None:
        written_out = drawing.as_text()
        return MessageContent(
            text=written_out,
            delivered_text=written_out,
            chars=None,
            pixels=drawing.pixel_count,
            character_entropy_bits=None,
            gzip_compression_ratio=None,
        )
    text = pristine_text_for(index=pristine, message=event)
    return MessageContent(
        text=text,
        delivered_text=event.message.text,
        chars=len(text),
        pixels=None,
        character_entropy_bits=character_entropy_bits(text=text),
        gzip_compression_ratio=gzip_compression_ratio(text=text),
    )
