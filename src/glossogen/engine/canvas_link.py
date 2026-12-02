"""What agents send on a team's task channel during a round, and what it costs.

With ``LinkMedium.TEXT`` an agent sends text with ``send_message`` and its team is
charged one unit per character. With ``LinkMedium.CANVAS`` an agent sends
drawings with ``send_drawing`` (see :mod:`glossogen.engine.drawing_sender`): it
names the pixels to paint on a canvas, its teammates receive the drawing as an
image, and its team is charged for the drawing by the run's ``CanvasCharge``:
its painted pixels, the area of its bounding box, or the area of the whole
canvas. A scenario's discussion phase carries text, or with a ``CANVAS``
postmortem medium drawings, which cost nothing.

A scenario's scoring code may count a team's charge in fields called
``characters``. Under ``CANVAS`` those fields hold pixels.
"""

from enum import StrEnum

from glossogen.models.canvas import CanvasDrawing
from glossogen.models.message import SimulationMessage

SEND_DRAWING_TOOL = "send_drawing"


class LinkMedium(StrEnum):
    """What an agent sends on its team's task channel during a round."""

    TEXT = "text"
    CANVAS = "canvas"


class CanvasCharge(StrEnum):
    """What a drawing sent during a round costs its team, in pixels."""

    PAINTED_PIXELS = "painted_pixels"
    BOUNDING_BOX = "bounding_box"
    CANVAS_AREA = "canvas_area"


def drawing_charge(drawing: CanvasDrawing, canvas_charge: CanvasCharge) -> int:
    """What ``drawing`` costs its team under ``canvas_charge``."""
    if canvas_charge == CanvasCharge.BOUNDING_BOX:
        return drawing.bounding_box_area
    if canvas_charge == CanvasCharge.CANVAS_AREA:
        return drawing.width * drawing.height
    return drawing.pixel_count


def message_charge(message: SimulationMessage, canvas_charge: CanvasCharge) -> int:
    """What ``message`` costs its team: its characters, or for a drawing its ``drawing_charge``."""
    if message.drawing is not None:
        return drawing_charge(drawing=message.drawing, canvas_charge=canvas_charge)
    return len(message.text)


def check_canvas_charge(link_medium: LinkMedium, canvas_charge: CanvasCharge) -> None:
    """Raise ``ValueError`` for a ``canvas_charge`` other than painted pixels on a text link."""
    if canvas_charge == CanvasCharge.PAINTED_PIXELS or link_medium == LinkMedium.CANVAS:
        return
    raise ValueError(
        f"canvas_charge={canvas_charge.value!r} needs link_medium={LinkMedium.CANVAS.value!r}: "
        "a text run sends no drawings to charge "
        f"(got link_medium={link_medium.value!r})"
    )


def charge_unit(medium: LinkMedium) -> str:
    """The plural noun for what a team is charged under ``medium``."""
    if medium == LinkMedium.CANVAS:
        return "pixels"
    return "characters"


def charge_unit_singular(medium: LinkMedium) -> str:
    """The singular noun for one unit of what a team is charged under ``medium``."""
    if medium == LinkMedium.CANVAS:
        return "pixel"
    return "character"


def charge_unit_abbreviation(medium: LinkMedium) -> str:
    """The short unit a recorded round reason uses."""
    if medium == LinkMedium.CANVAS:
        return "pixels"
    return "chars"


TEXT_REFUSED_ON_CANVAS_LINK = (
    "During a round this run carries drawings only: send them with send_drawing. "
    "send_message is for the discussion channel."
)

DRAWING_REFUSED_IN_DISCUSSION = (
    "Drawings are for the round. In the post-round discussion phase, post text with "
    "send_message on the discussion channel."
)

DRAWING_REFUSED_ON_CHANNEL = (
    "Drawings go on your team's link channel. send_message is for the discussion channel."
)

TEXT_REFUSED_IN_CANVAS_DISCUSSION = (
    "This run's discussion phase carries drawings only: send them with send_drawing on the "
    "discussion channel."
)

DRAWING_REFUSED_OFF_DISCUSSION = (
    "During the discussion phase, drawings go on the discussion channel."
)


def send_drawing_description(
    width: int,
    height: int,
    one_to_one: bool,
    draws_in_discussion: bool,
    canvas_charge: CanvasCharge,
) -> str:
    """The ``send_drawing`` tool description for a ``width`` x ``height`` canvas.

    It states what a drawing during a round costs under ``canvas_charge``. With
    ``draws_in_discussion`` it also tells the agent to draw on the discussion
    channel during the discussion phase, where drawings cost nothing.
    """
    if one_to_one:
        destination = (
            "Set 'to' to one teammate's agent id: only that teammate receives the drawing."
        )
    else:
        destination = (
            "Set 'channel_id' to your team's link channel: every teammate receives the drawing."
        )
    discussion = ""
    if draws_in_discussion:
        discussion = (
            " During the discussion phase after a round, set 'channel_id' to the discussion "
            "channel instead: drawings there are not charged."
        )
    return (
        f"Send a drawing on a blank {width}x{height} canvas of white pixels. List the pixels "
        f"to paint black as [x, y] pairs, for example [[0, 0], [3, 1]]: x is the column (0 to "
        f"{width - 1}, left to right) and y the row (0 to {height - 1}, top to bottom). "
        f"{destination} The recipient sees only the image, never the coordinates. "
        f"{_charge_sentence(width=width, height=height, canvas_charge=canvas_charge)}"
        f"{discussion} If new messages arrived since you last read them, the drawing is held "
        "and the new messages are returned; set force=true to send regardless."
    )


def _charge_sentence(width: int, height: int, canvas_charge: CanvasCharge) -> str:
    """The tool description's sentence on what a drawing during a round costs."""
    if canvas_charge == CanvasCharge.BOUNDING_BOX:
        return (
            "Each drawing during a round is charged to your team one unit per pixel of its "
            "bounding box, the smallest rectangle that holds every pixel it paints."
        )
    if canvas_charge == CanvasCharge.CANVAS_AREA:
        return (
            f"Each drawing during a round is charged to your team {width * height} units, one "
            f"per pixel of the {width}x{height} canvas, however many pixels it paints."
        )
    return "Each painted pixel during a round is charged to your team as one unit."
