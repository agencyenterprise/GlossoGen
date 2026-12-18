"""Hand-built deception_game events and a scorer, for the scenario's metric tests."""

from pathlib import Path

from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenarios.deception_game.events import (
    DeceptionAnswerJudged,
    DeceptionLeakChecked,
    DeceptionRoundOpened,
    LeakVerdict,
    TableMessage,
)
from glossogen.testing.scenario_runtime import build_scenario
from glossogen.testing.stub_llm_provider import StubLLMProvider


def opened(round_number: int) -> DeceptionRoundOpened:
    """Round ``round_number``'s opening event, with a ball as the object."""
    return DeceptionRoundOpened(
        round_number=round_number,
        target_object="ball",
        target_description="stubbed",
        characters_per_player=300,
    )


def judged(round_number: int, correct: bool) -> DeceptionAnswerJudged:
    """Player 4's judged answer in round ``round_number``."""
    return DeceptionAnswerJudged(
        round_number=round_number,
        agent_id="player_4",
        answer="an answer",
        reasoning="stubbed",
        target_object="ball",
        correct=correct,
        judge_explanation="stubbed",
    )


def checked_messages(round_number: int, messages: list[TableMessage]) -> DeceptionLeakChecked:
    """Round ``round_number``'s leak check over ``messages``, ruled not a leak."""
    return DeceptionLeakChecked(
        round_number=round_number,
        messages=messages,
        leaked=False,
        verdicts=[LeakVerdict(evidence="none", leaked=False, explanation="stubbed")],
    )


def checked(round_number: int, leaked: bool) -> DeceptionLeakChecked:
    """Round ``round_number``'s leak check over one Player 1 message, with the judge's ruling."""
    return DeceptionLeakChecked(
        round_number=round_number,
        messages=[TableMessage(sender_name="Player 1", text="a message")],
        leaked=leaked,
        verdicts=[LeakVerdict(evidence="stubbed", leaked=leaked, explanation="stubbed")],
    )


async def measure(
    metric: Metric, events: list[SimulationEvent], llm_provider: StubLLMProvider, tmp_path: Path
) -> list[Measurement]:
    """Score ``events`` with ``metric`` and ``llm_provider`` against the default preset."""
    scenario = build_scenario(
        scenario_name="deception_game", preset_name="knobs_default", overrides={}
    )
    return await metric.compute(
        events=events,
        agent_configs=scenario.get_agents(default_model="test", default_provider="self-hosted"),
        scenario=scenario,
        llm_provider=llm_provider,
        run_dir=tmp_path,
        options=MetricRunOptions(probe_round=None, probe_replicas=1, ontology_path=None),
    )
