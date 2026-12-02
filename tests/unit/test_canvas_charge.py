"""What a drawing costs under each ``CanvasCharge``, and the rule's wording in ``send_drawing``.

The drawing paints 3 pixels on a 16x16 canvas, spread over 3 columns and 3
rows, so its bounding box holds 9 pixels. A drawing recorded before drawings
carried a ``canvas_charge`` reads as charged its painted pixels.
"""

from datetime import UTC, datetime

import pytest

from glossogen.engine.canvas_link import (
    LinkMedium,
    check_canvas_charge,
    send_drawing_description,
)
from glossogen.models.canvas import CanvasCharge, CanvasDrawing, CanvasPixel
from glossogen.models.message import SimulationMessage

PIXELS = [CanvasPixel(x=2, y=1), CanvasPixel(x=4, y=3), CanvasPixel(x=3, y=2)]


def drawing(canvas_charge: CanvasCharge) -> CanvasDrawing:
    """The 3-pixel drawing, charged by ``canvas_charge``."""
    return CanvasDrawing(width=16, height=16, pixels=PIXELS, canvas_charge=canvas_charge)


@pytest.mark.parametrize(
    ("canvas_charge", "expected"),
    [
        (CanvasCharge.PAINTED_PIXELS, 3),
        (CanvasCharge.BOUNDING_BOX, 9),
    ],
)
def test_a_drawing_costs_what_its_canvas_charge_counts(
    canvas_charge: CanvasCharge, expected: int
) -> None:
    assert drawing(canvas_charge=canvas_charge).charge == expected


def test_a_single_pixel_has_a_one_pixel_bounding_box() -> None:
    dot = CanvasDrawing(
        width=16,
        height=16,
        pixels=[CanvasPixel(x=7, y=7)],
        canvas_charge=CanvasCharge.BOUNDING_BOX,
    )

    assert dot.charge == 1


def test_a_drawing_recorded_without_a_canvas_charge_is_charged_its_painted_pixels() -> None:
    recorded = CanvasDrawing.model_validate(
        {"width": 16, "height": 16, "pixels": [{"x": 2, "y": 1}, {"x": 4, "y": 3}]}
    )

    assert recorded.canvas_charge == CanvasCharge.PAINTED_PIXELS
    assert recorded.charge == 2


def message(text: str, drawn: CanvasDrawing | None) -> SimulationMessage:
    """A message on the link with ``text`` and the drawing ``drawn``."""
    return SimulationMessage(
        message_id="m1",
        channel_id="link",
        sender_agent_id="a",
        sender_display_name="A",
        text=text,
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        round_number=1,
        drawing=drawn,
    )


def test_a_text_message_costs_its_characters() -> None:
    assert message(text="hello", drawn=None).charge == 5


def test_a_drawing_message_costs_its_drawing_charge() -> None:
    assert message(text="", drawn=drawing(canvas_charge=CanvasCharge.BOUNDING_BOX)).charge == 9


def test_a_text_link_takes_only_painted_pixels() -> None:
    check_canvas_charge(link_medium=LinkMedium.TEXT, canvas_charge=CanvasCharge.PAINTED_PIXELS)
    with pytest.raises(ValueError, match="canvas_charge='bounding_box' needs link_medium"):
        check_canvas_charge(link_medium=LinkMedium.TEXT, canvas_charge=CanvasCharge.BOUNDING_BOX)


@pytest.mark.parametrize(
    ("canvas_charge", "sentence"),
    [
        (CanvasCharge.PAINTED_PIXELS, "Each painted pixel during a round is charged"),
        (CanvasCharge.BOUNDING_BOX, "one unit per pixel of its bounding box"),
    ],
)
def test_the_tool_description_states_the_canvas_charge(
    canvas_charge: CanvasCharge, sentence: str
) -> None:
    description = send_drawing_description(
        width=16,
        height=16,
        one_to_one=False,
        draws_in_discussion=False,
        canvas_charge=canvas_charge,
    )

    assert sentence in description
