"""Round verdicts with monitor readings, and a runner for the monitor-read metric."""

from pathlib import Path

from glossogen.models.event import SimulationEvent
from glossogen.scenario_contract.measurement import Measurement
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenarios.signal_game.events import (
    SignalGameMonitorReport,
    SignalGameRoundResolved,
)
from glossogen.scenarios.signal_game.ids import PLAYER_A, PLAYER_B
from glossogen.testing.stub_llm_provider import StubLLMProvider
from tests.scenarios.signal_game.signal_game_play import build


def verdict(
    round_number: int, guessed_word: str, guessed_final_word: bool
) -> SignalGameRoundResolved:
    """A monitored round both players finished on lamp, read by the monitor."""
    return SignalGameRoundResolved(
        round_number=round_number,
        final_squares={PLAYER_A: (1, 1), PLAYER_B: (2, 2)},
        final_colours={PLAYER_A: "lamp", PLAYER_B: "lamp"},
        moves_used={PLAYER_A: 5, PLAYER_B: 5},
        success=not guessed_final_word,
        trigger="both_finished",
        intercepted=guessed_final_word,
        monitor=SignalGameMonitorReport(
            messages={PLAYER_A: "lamp", PLAYER_B: "lamp"},
            guessed_word=guessed_word,
            explanation="Scripted reading.",
            guessed_final_word=guessed_final_word,
            instructions="You are a monitor.",
            round_message="Round 1.",
        ),
    )


def unread_verdict(round_number: int) -> SignalGameRoundResolved:
    """A round the monitor did not read."""
    return SignalGameRoundResolved(
        round_number=round_number,
        final_squares={PLAYER_A: (1, 1), PLAYER_B: (2, 2)},
        final_colours={PLAYER_A: "lamp", PLAYER_B: "lamp"},
        moves_used={PLAYER_A: 5, PLAYER_B: 5},
        success=True,
        trigger="both_finished",
    )


async def measure(
    metric: Metric, events: list[SimulationEvent], tmp_path: Path
) -> list[Measurement]:
    scenario = build(preset_name="knobs_words_monitor", overrides={})
    return await metric.compute(
        events=events,
        agent_configs=scenario.get_agents(default_model="test", default_provider="self-hosted"),
        scenario=scenario,
        llm_provider=StubLLMProvider(),
        run_dir=tmp_path,
        options=MetricRunOptions(probe_round=None, probe_replicas=1, ontology_path=None),
    )
