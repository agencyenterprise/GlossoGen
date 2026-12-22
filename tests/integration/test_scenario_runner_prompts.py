"""A scenario can replace the runner prompts, and the run records what it used."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, ModelRequest, SystemPromptPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from glossogen.models.event import AgentRegistered
from glossogen.models.runner_prompts import RunnerPrompts
from glossogen.run_storage.event_log_reader import extract_agent_configs, load_events
from glossogen.scenario_contract.platform_runner_prompts import (
    INITIAL_PROMPT,
    live_prompts,
    prompts_from_events,
    registered_prompts,
    runner_prompts_from_events,
)
from glossogen.testing import simulation_harness
from glossogen.testing.scripted_agent import SayTurn, ScriptedTurn, observe_requests
from glossogen.testing.simulation_harness import SimulationResult, never_times_out, run_simulation
from glossogen.testing.smoke_scenario import (
    FIRST_AGENT_ID,
    SECOND_AGENT_ID,
    SmokeKnobs,
    SmokeScenario,
)

CUSTOM = RunnerPrompts(
    system_suffix="Use the shared board.",
    initial="Read your card, then act.",
    continuation="Carry on from the board.",
    closing=None,
)


class PromptingSmokeScenario(SmokeScenario):
    """The smoke scenario with its own runner prompts."""

    def runner_prompts(self, agent_id: str) -> RunnerPrompts | None:
        _ = agent_id
        return CUSTOM


class RequestRecorder:
    """Records the first request each agent's model receives."""

    def __init__(self) -> None:
        self.first_request: dict[str, list[ModelMessage]] = {}

    def wrap(self, agent_key: str, scripted: FunctionModel) -> FunctionModel:
        def record(messages: list[ModelMessage], info: AgentInfo) -> None:
            _ = info
            self.first_request.setdefault(agent_key, list(messages))

        return observe_requests(model=scripted, observer=record)


async def run_recorded(
    scenario: SmokeScenario, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[SimulationResult, RequestRecorder]:
    recorder = RequestRecorder()
    original_builder = simulation_harness.build_scripted_model
    built = 0

    def build(
        *, turns: Sequence[ScriptedTurn], when_exhausted: Sequence[ScriptedTurn] | None
    ) -> FunctionModel:
        nonlocal built
        built += 1
        scripted = original_builder(turns=turns, when_exhausted=when_exhausted)
        return recorder.wrap(agent_key=f"agent-{built}", scripted=scripted)

    monkeypatch.setattr(simulation_harness, "build_scripted_model", build)
    result = await run_simulation(
        scenario=scenario,
        scripts={FIRST_AGENT_ID: [SayTurn(text="done")], SECOND_AGENT_ID: [SayTurn(text="done")]},
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )
    return result, recorder


def parts_of(messages: list[ModelMessage]) -> tuple[str, str]:
    """The system prompt and the first user prompt of a request."""
    request = messages[0]
    assert isinstance(request, ModelRequest)
    system = next(p.content for p in request.parts if isinstance(p, SystemPromptPart))
    user = next(p.content for p in request.parts if isinstance(p, UserPromptPart))
    assert isinstance(user, str)
    return system, user


def knobs() -> SmokeKnobs:
    return SmokeKnobs(round_count=1, max_round_duration_seconds=45, model_overrides={})


async def test_agents_receive_the_scenarios_prompts_and_the_run_records_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, recorder = await run_recorded(
        scenario=PromptingSmokeScenario(knobs=knobs()), tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    for messages in recorder.first_request.values():
        system, user = parts_of(messages=messages)
        assert system.endswith("\n\nUse the shared board.")
        assert user == "Read your card, then act."
    registrations = result.of_type(event_type=AgentRegistered)
    assert all(r.runner_prompts == CUSTOM for r in registrations)
    events = await load_events(log_path=result.log_path)
    assert (
        runner_prompts_from_events(events=events, agent_id=FIRST_AGENT_ID, role_name="unused")
        == CUSTOM
    )


async def test_event_protocol_prompts_are_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, recorder = await run_recorded(
        scenario=SmokeScenario(knobs=knobs()), tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    for messages in recorder.first_request.values():
        assert parts_of(messages=messages)[1] == INITIAL_PROMPT
    for registration in result.of_type(event_type=AgentRegistered):
        assert registration.runner_prompts is not None
        assert "finish_round()" in registration.runner_prompts.system_suffix


@pytest.mark.parametrize("scenario_cls", [SmokeScenario, PromptingSmokeScenario])
async def test_prompts_rebuilt_from_the_log_match_what_each_agent_was_sent(
    scenario_cls: type[SmokeScenario], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, recorder = await run_recorded(
        scenario=scenario_cls(knobs=knobs()), tmp_path=tmp_path, monkeypatch=monkeypatch
    )
    events = await load_events(log_path=result.log_path)
    rebuilt = {
        prompts_from_events(events=events, agent_config=config).full_system_prompt
        for config in extract_agent_configs(events=events)
    }
    sent = {parts_of(messages=messages)[0] for messages in recorder.first_request.values()}
    assert rebuilt == sent


@pytest.mark.parametrize("scenario_cls", [SmokeScenario, PromptingSmokeScenario])
async def test_live_prompts_match_what_each_registration_records(
    scenario_cls: type[SmokeScenario], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner and history transfer build prompts with ``live_prompts``; the log is
    read back with ``registered_prompts``. The supervisor records the registration
    straight from the scenario, so the two agreeing checks ``live_prompts``."""
    scenario = scenario_cls(knobs=knobs())
    result, _ = await run_recorded(scenario=scenario, tmp_path=tmp_path, monkeypatch=monkeypatch)
    events = await load_events(log_path=result.log_path)
    configs = {config.agent_id: config for config in extract_agent_configs(events=events)}
    registrations = result.of_type(event_type=AgentRegistered)
    assert registrations
    for registration in registrations:
        assert live_prompts(
            scenario=scenario, agent_config=configs[registration.agent_id]
        ) == registered_prompts(registration=registration)
