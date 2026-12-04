"""The key that names one tool call within a run.

A provider numbers ``call_id`` within one agent's conversation, so two agents of
a run can log the same ``call_id``. Code that looks up a tool call across the
whole run keys it by :func:`tool_call_key`. The frontend builds the same key in
``toolCallKey`` (``frontend/src/features/runs/tool-call-key.ts``), because the
live event stream carries no key.
"""


def tool_call_key(agent_id: str, call_id: str) -> str:
    """The run-wide key of the call ``call_id`` that agent ``agent_id`` made."""
    return f"{agent_id}/{call_id}"
