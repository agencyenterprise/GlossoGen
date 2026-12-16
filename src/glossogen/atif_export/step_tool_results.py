"""The tool results of an ATIF agent step, each paired with the function its call named.

Every format that turns a trajectory into chat messages answers each tool call with a
message that names the function, and ATIF records the function only on the call.
"""

from typing import NamedTuple

from glossogen.atif_export.atif_models import AtifStep


class StepToolResult(NamedTuple):
    """One tool result of an agent step and the call it answers."""

    tool_call_id: str
    function_name: str
    content: str


def step_tool_results(step: AtifStep) -> list[StepToolResult]:
    """The step's tool results in order, each with its call's function name."""
    if step.observation is None or step.tool_calls is None:
        return []
    function_by_call_id = {call.tool_call_id: call.function_name for call in step.tool_calls}
    return [
        StepToolResult(
            tool_call_id=result.source_call_id,
            function_name=function_by_call_id[result.source_call_id],
            content=result.content,
        )
        for result in step.observation.results
    ]
