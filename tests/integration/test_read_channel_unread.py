"""``read_channel`` returns every unread message, however small ``last_n`` is.

A message a read left out would never be announced again, so the agent would
not learn that it exists.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from glossogen.models.event import MessageSent, ToolResultReceived
from glossogen.testing.scripted_agent import EventGate, GatedTurn, SayTurn, ToolTurn
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    LINK_CHANNEL_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)

POLL = ToolTurn(tool_name="read_notifications", args={})
TEXTS = ["the answer is B5", "do you have it?", "yes or no"]


def send(text: str, force: bool) -> ToolTurn:
    return ToolTurn(
        tool_name="send_message",
        args={"channel_id": LINK_CHANNEL_ID, "text": text, "force": force},
    )


def read(last_n: int) -> ToolTurn:
    return ToolTurn(
        tool_name="read_channel", args={"channel_id": LINK_CHANNEL_ID, "last_n": last_n}
    )


def once_sent(text: str) -> EventGate:
    """Holds a script until ``text`` has been sent."""

    def matches(event: dict[str, object]) -> bool:
        if event["event_type"] != "message_sent":
            return False
        return MessageSent.model_validate(event).message.text == text

    return EventGate(matches=matches, description=f"{text!r} is sent")


def once_reader_is_notified() -> EventGate:
    """Holds a script until the first agent has taken a new-messages notice."""

    def matches(event: dict[str, object]) -> bool:
        if event["event_type"] != "tool_result_received":
            return False
        returned = ToolResultReceived.model_validate(event)
        return returned.agent_id == FIRST_AGENT_ID and '"new_messages"' in returned.result

    return EventGate(matches=matches, description="the reader takes a notice")


SEND_ALL: list[GatedTurn] = [send(text=text, force=True) for text in TEXTS]


async def run(
    reader: list[GatedTurn],
    writer: list[GatedTurn],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> SimulationResult:
    """One round in which the first agent plays ``reader`` and the second ``writer``."""
    async with asyncio.timeout(60):
        return await run_simulation(
            scenario=SmokeScenario(
                knobs=SmokeKnobs(round_count=1, max_round_duration_seconds=45, model_overrides={})
            ),
            scripts={
                FIRST_AGENT_ID: [*reader, SayTurn(text="done")],
                SECOND_AGENT_ID: [*writer, SayTurn(text="done")],
            },
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            phase_timed_out=never_times_out,
        )


def results_of(result: SimulationResult, tool_name: str) -> list[dict[str, Any]]:
    return [
        json.loads(event.result)
        for event in result.of_type(event_type=ToolResultReceived)
        if event.agent_id == FIRST_AGENT_ID and event.tool_name == tool_name
    ]


def texts_read(result: SimulationResult) -> list[list[str]]:
    return [
        [message["text"] for message in read["messages"]]
        for read in results_of(result=result, tool_name="read_channel")
    ]


async def test_a_short_read_shows_every_unread_message_and_then_honors_last_n(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await run(
        reader=[once_sent(text=TEXTS[-1]), read(last_n=1), read(last_n=1), read(last_n=2)],
        writer=SEND_ALL,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert texts_read(result=result) == [TEXTS, TEXTS[-1:], TEXTS[-2:]]


async def test_a_new_messages_notice_does_not_count_as_showing_the_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first poll takes the briefing and the second the notice, as a live agent does."""
    result = await run(
        reader=[once_sent(text=TEXTS[-1]), POLL, POLL, read(last_n=1)],
        writer=SEND_ALL,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )
    polled = [poll["type"] for poll in results_of(result=result, tool_name="read_notifications")]
    assert "new_messages" in polled[:2]
    assert texts_read(result=result) == [TEXTS]


async def test_a_send_after_a_notice_leaves_the_unshown_messages_to_the_next_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await run(
        reader=[
            once_sent(text=TEXTS[-1]),
            POLL,
            POLL,
            send(text="mine", force=True),
            read(last_n=1),
        ],
        writer=SEND_ALL,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert texts_read(result=result) == [[*TEXTS, "mine"]]


async def test_a_conflict_also_shows_the_messages_a_notice_only_announced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The notice covers the first message; the other two arrive after it."""
    result = await run(
        reader=[POLL, POLL, once_sent(text=TEXTS[-1]), send(text="mine", force=False)],
        writer=[SEND_ALL[0], once_reader_is_notified(), *SEND_ALL[1:]],
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )
    [sent] = results_of(result=result, tool_name="send_message")
    assert sent["status"] == "conflict"
    assert [message["text"] for message in sent["new_messages"]] == TEXTS
