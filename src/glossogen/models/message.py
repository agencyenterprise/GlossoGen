"""Pydantic models representing messages exchanged between agents during a simulation."""

from datetime import datetime
from typing import Any, cast

from pydantic import BaseModel, Field, model_validator

from glossogen.models.canvas import CanvasDrawing


class SimulationMessage(BaseModel):
    """A single message sent by an agent on a channel during a simulation run.

    ``sender_display_name`` is captured at send time using the scenario's
    ``get_agent_display_name_at_round`` so historical messages render under
    the display name the slot held when they were sent (relevant for
    scenarios that rotate identity behind a single ``agent_id``).

    ``drawing`` is set on a message sent as a canvas drawing, whose ``text`` is
    empty. It is ``None`` on a text message.
    """

    message_id: str
    channel_id: str
    sender_agent_id: str
    sender_display_name: str
    text: str
    timestamp: datetime
    round_number: int
    drawing: CanvasDrawing | None = Field(default=None, exclude_if=lambda drawing: drawing is None)

    @property
    def size(self) -> int:
        """The message's length: its painted pixels when it is a drawing, else its characters."""
        if self.drawing is not None:
            return self.drawing.pixel_count
        return len(self.text)

    @property
    def charge(self) -> int:
        """What the message costs its team when charged: its characters, or its drawing's charge."""
        if self.drawing is not None:
            return self.drawing.charge
        return len(self.text)

    @property
    def readable_text(self) -> str:
        """The message as a reader sees it in plain text: its text, or the drawing written out."""
        if self.drawing is not None:
            return self.drawing.as_text()
        return self.text

    @model_validator(mode="before")
    @classmethod
    def _backfill_sender_display_name(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        typed = cast(dict[str, Any], data)
        if "sender_display_name" in typed or "sender_agent_id" not in typed:
            return typed
        return {**typed, "sender_display_name": typed["sender_agent_id"]}
