"""The ``send_drawing`` tool a scenario offers its agents under the canvas medium.

An agent lists the pixels to paint on the run's canvas. The drawing goes on its
team's link channel, or with one-to-one addressing to one named teammate, and
the runtime delivers it to the recipients as an image. During a round a drawing
goes only on a link or a direct channel. In the discussion phase it goes only on a
discussion channel, and only when the scenario's postmortem medium is the canvas.
"""

from collections.abc import Awaitable, Callable

from pydantic import ValidationError

from glossogen.engine.canvas_link import (
    DRAWING_REFUSED_IN_DISCUSSION,
    DRAWING_REFUSED_OFF_DISCUSSION,
    DRAWING_REFUSED_ON_CHANNEL,
    SEND_DRAWING_TOOL,
    LinkMedium,
    send_drawing_description,
)
from glossogen.models.canvas import CanvasCharge, CanvasDrawing, CanvasPixel
from glossogen.models.channel import DIRECT_CHANNEL_PREFIX
from glossogen.models.mcp_responses import DrawingSendResult, SendMessageResult, SendStatus
from glossogen.scenario_contract.scenario_base import ScenarioRuntimeHandle
from glossogen.scenario_contract.scenario_tool import ScenarioTool

MAX_CANVAS_SIDE = 256
"""The widest or tallest canvas a scenario's knobs accept."""

PixelPair = tuple[int, int]
"""One pixel to paint, as the tool takes it: its column x and its row y."""

ChannelForRecipient = Callable[[str, str], Awaitable[str]]
"""Turns ``(agent_id, to)`` into the channel a one-to-one message reaches."""


class DrawingSender:
    """Posts agents' drawings on a ``width`` x ``height`` canvas through the runtime.

    ``link_channel_ids`` are the channels a drawing may go on during a round
    besides direct channels. With ``postmortem_medium`` set to ``CANVAS``, a
    drawing in the discussion phase goes on one of ``discussion_channel_ids``.
    Each drawing records ``canvas_charge``, which the tool description states
    and the scenario's world charges by.
    """

    def __init__(
        self,
        width: int,
        height: int,
        link_channel_ids: frozenset[str],
        discussion_channel_ids: frozenset[str],
        postmortem_medium: LinkMedium,
        canvas_charge: CanvasCharge,
        in_postmortem: Callable[[], bool],
        get_runtime: Callable[[], ScenarioRuntimeHandle],
    ) -> None:
        self._width = width
        self._height = height
        self._link_channel_ids = link_channel_ids
        self._discussion_channel_ids = discussion_channel_ids
        self._draws_in_discussion = postmortem_medium == LinkMedium.CANVAS
        self._canvas_charge = canvas_charge
        self._in_postmortem = in_postmortem
        self._get_runtime = get_runtime

    def link_tool(self) -> ScenarioTool:
        """The ``send_drawing`` tool that posts on a channel the agent names."""
        return ScenarioTool(
            name=SEND_DRAWING_TOOL,
            description=send_drawing_description(
                width=self._width,
                height=self._height,
                one_to_one=False,
                draws_in_discussion=self._draws_in_discussion,
                canvas_charge=self._canvas_charge,
            ),
            executor=self.draw_on_channel,
        )

    def teammate_tool(self, channel_for_recipient: ChannelForRecipient) -> ScenarioTool:
        """The ``send_drawing`` tool that posts to one teammate, named by ``to``."""

        async def draw_to_teammate(
            agent_id: str, to: str, pixels: list[PixelPair], force: bool
        ) -> DrawingSendResult:
            channel_id = await channel_for_recipient(agent_id, to)
            return await self._send(
                agent_id=agent_id, channel_id=channel_id, pixels=pixels, force=force
            )

        return ScenarioTool(
            name=SEND_DRAWING_TOOL,
            description=send_drawing_description(
                width=self._width,
                height=self._height,
                one_to_one=True,
                draws_in_discussion=self._draws_in_discussion,
                canvas_charge=self._canvas_charge,
            ),
            executor=draw_to_teammate,
        )

    async def draw_on_channel(
        self, agent_id: str, channel_id: str, pixels: list[PixelPair], force: bool
    ) -> DrawingSendResult:
        """Post a drawing of ``pixels`` on ``channel_id``."""
        return await self._send(
            agent_id=agent_id, channel_id=channel_id, pixels=pixels, force=force
        )

    async def _send(
        self, agent_id: str, channel_id: str, pixels: list[PixelPair], force: bool
    ) -> DrawingSendResult:
        """Publish the drawing, or refuse it on a channel the current phase does not draw on.

        Raises ``ValueError`` for pixels that do not make a drawing on this
        canvas, which reaches the agent as the tool's error.
        """
        runtime = self._get_runtime()
        refusal = self._channel_refusal(channel_id=channel_id)
        if refusal is not None:
            return _rejected_drawing(detail=refusal, current_round=runtime.current_round)
        try:
            drawing = CanvasDrawing(
                width=self._width,
                height=self._height,
                pixels=[CanvasPixel(x=x, y=y) for x, y in pixels],
                canvas_charge=self._canvas_charge,
            )
        except ValidationError as error:
            raise ValueError(_drawing_error(error=error)) from error
        return await runtime.publish_drawing(
            agent_id=agent_id, channel_id=channel_id, drawing=drawing, force=force
        )

    def _channel_refusal(self, channel_id: str) -> str | None:
        """Why a drawing may not go on ``channel_id`` now, or None when it may."""
        if self._in_postmortem():
            if not self._draws_in_discussion:
                return DRAWING_REFUSED_IN_DISCUSSION
            if channel_id not in self._discussion_channel_ids:
                return DRAWING_REFUSED_OFF_DISCUSSION
            return None
        if channel_id in self._link_channel_ids or channel_id.startswith(DIRECT_CHANNEL_PREFIX):
            return None
        return DRAWING_REFUSED_ON_CHANNEL


def rejected_send(detail: str, current_round: int) -> SendMessageResult:
    """A refused text send, with the reason the agent reads."""
    return SendMessageResult(
        status=SendStatus.REJECTED,
        detail=detail,
        new_messages=[],
        token_count=0,
        current_round=current_round,
        message_id=None,
    )


def _rejected_drawing(detail: str, current_round: int) -> DrawingSendResult:
    """A refused drawing, which cost nothing, with the reason the agent reads."""
    return DrawingSendResult(
        status=SendStatus.REJECTED,
        detail=detail,
        new_messages=[],
        current_round=current_round,
        message_id=None,
        drawing_charge=0,
    )


def _drawing_error(error: ValidationError) -> str:
    """The reasons ``pixels`` do not make a drawing, as one line per problem."""
    return "; ".join(str(detail["msg"]) for detail in error.errors())
