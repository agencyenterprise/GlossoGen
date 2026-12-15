"""The names under which the modal backend's policy server plays adapters, and where the volume
keeps them.

This module imports nothing. partner.py, modal_backend.py and loop_fakes.py take their adapter
names from it.
"""


def model_name(*, run_name: str, step: int) -> str:
    """The model name under which the policy server plays adapter ``step`` of ``run_name``."""
    return f"{run_name}-step{step}"


def adapter_path(*, run_name: str, step: int) -> str:
    """Where grpo_app.py saves adapter ``step`` of ``run_name`` on its volume, as the server
    sees it."""
    return f"/grpo/runs/{run_name}/adapters/step_{step}"
