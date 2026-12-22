"""The platform's runner prompts, and which prompts an agent ran with.

Agent runners use one communication protocol: agents call read_notifications(),
read channels, send messages, and loop until done. The platform's prompt text
lives in Jinja2 templates under ``runner_prompts/`` beside this module. A
scenario can replace the runner prompts with its own through
``ScenarioBase.runner_prompts``; the registration records the replacement, so a
reconstruction renders what the run used. The message that opens a run for an
agent carrying another run's history is a platform template too.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from glossogen.models.agent_config import AgentConfig
from glossogen.models.event import AgentRegistered, SimulationEvent
from glossogen.models.runner_prompts import RunnerPrompts
from glossogen.scenario_contract.scenario_base import ScenarioBase
from glossogen.template_renderer import TemplateRenderer

PROMPTS_DIR = Path(__file__).parent / "runner_prompts"

_renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])

DEADLOCK_NOTICE = _renderer.render(
    template_name="deadlock_notice.jinja",
    template_variables={},
)

INITIAL_PROMPT = _renderer.render(
    template_name="initial_prompt.jinja",
    template_variables={},
)

CONTINUE_PROMPT = _renderer.render(
    template_name="continue_prompt.jinja",
    template_variables={},
)

COMPACTION_INSTRUCTIONS = _renderer.render(
    template_name="compaction_instructions.jinja",
    template_variables={},
)


def platform_runner_prompts(role_name: str) -> RunnerPrompts:
    """The platform's runner prompts for an agent whose role is ``role_name``."""
    return RunnerPrompts(
        system_suffix=_renderer.render(
            template_name="system_suffix.jinja",
            template_variables={"role_name": role_name, "event_driven": False},
        ),
        initial=INITIAL_PROMPT,
        continuation=CONTINUE_PROMPT,
        closing=None,
    )


def runner_prompts_for(role_name: str, replacement: RunnerPrompts | None) -> RunnerPrompts:
    """The scenario's ``replacement`` when it gave one, otherwise the platform's prompts."""
    if replacement is not None:
        return replacement
    return platform_runner_prompts(role_name=role_name)


def registered_runner_prompts(registration: AgentRegistered) -> RunnerPrompts:
    """The runner prompts the agent behind ``registration`` ran with."""
    return runner_prompts_for(
        role_name=registration.role_name, replacement=registration.runner_prompts
    )


class RegisteredPrompts(NamedTuple):
    """The full system prompt and the runner prompts an agent ran with."""

    full_system_prompt: str
    runner_prompts: RunnerPrompts


def registered_prompts(registration: AgentRegistered) -> RegisteredPrompts:
    """The full system prompt and runner prompts of the agent behind ``registration``."""
    return _assemble_prompts(
        base_prompt=registration.system_prompt,
        runner_prompts=registered_runner_prompts(registration=registration),
    )


def runner_prompts_from_events(
    events: Sequence[SimulationEvent], agent_id: str, role_name: str
) -> RunnerPrompts:
    """The runner prompts of ``agent_id``'s latest registration in ``events``."""
    replacement: RunnerPrompts | None = None
    for event in events:
        if isinstance(event, AgentRegistered) and event.agent_id == agent_id:
            replacement = event.runner_prompts
    return runner_prompts_for(role_name=role_name, replacement=replacement)


def prompts_from_events(
    events: Sequence[SimulationEvent], agent_config: AgentConfig
) -> RegisteredPrompts:
    """The full system prompt and runner prompts of the agent ``agent_config`` describes.

    The base prompt is ``agent_config.system_prompt``; the runner prompts are those
    of the agent's latest registration in ``events``.
    """
    return _assemble_prompts(
        base_prompt=agent_config.system_prompt,
        runner_prompts=runner_prompts_from_events(
            events=events, agent_id=agent_config.agent_id, role_name=agent_config.role_name
        ),
    )


def live_runner_replacement(
    scenario: ScenarioBase, agent_config: AgentConfig
) -> RunnerPrompts | None:
    """Record the event protocol explicitly. Missing prompts in old logs mean legacy."""
    replacement = scenario.runner_prompts(agent_id=agent_config.agent_id)
    if replacement is not None or scenario.get_knobs().wait_protocol == "legacy":
        return replacement
    return RunnerPrompts(
        system_suffix=_renderer.render(
            template_name="system_suffix.jinja",
            template_variables={"role_name": agent_config.role_name, "event_driven": True},
        ),
        initial=INITIAL_PROMPT,
        continuation=_renderer.render(template_name="event_continue.jinja", template_variables={}),
        closing=None,
    )


def live_prompts(scenario: ScenarioBase, agent_config: AgentConfig) -> RegisteredPrompts:
    """The full system prompt and runner prompts ``scenario`` gives ``agent_config``'s agent.

    These are the prompts a runner starting now sends the agent, and the ones
    ``registered_prompts`` rebuilds from the registration the run logs for it.
    """
    return _assemble_prompts(
        base_prompt=agent_config.system_prompt,
        runner_prompts=runner_prompts_for(
            role_name=agent_config.role_name,
            replacement=live_runner_replacement(scenario=scenario, agent_config=agent_config),
        ),
    )


def _assemble_prompts(base_prompt: str, runner_prompts: RunnerPrompts) -> RegisteredPrompts:
    """Pair ``runner_prompts`` with the full system prompt they make from ``base_prompt``."""
    return RegisteredPrompts(
        full_system_prompt=build_full_system_prompt(
            base_prompt=base_prompt, prompts=runner_prompts
        ),
        runner_prompts=runner_prompts,
    )


def build_full_system_prompt(base_prompt: str, prompts: RunnerPrompts) -> str:
    """Combine an agent's base system prompt with the runner's protocol instructions."""
    return base_prompt + "\n\n" + prompts.system_suffix


def history_transfer_prompt(full_system_prompt: str, prompts: RunnerPrompts) -> str:
    """The message that opens a run for an agent carrying another run's history.

    The model keeps the source run's system prompt, so this message hands it the
    new run's full system prompt and initial prompt.
    """
    return _renderer.render(
        template_name="history_transfer_prompt.jinja",
        template_variables={
            "system_prompt": full_system_prompt,
            "initial_prompt": prompts.initial,
        },
    )
