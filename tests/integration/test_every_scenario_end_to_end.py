"""Every shipped scenario, from a scripted run to its evaluated run page.

Each scenario's own tests stop at the event log, and the metric and server tests
each start from a log some other test wrote. This one walks the whole chain per
scenario: play a round, write the log into a runs directory, score it with the
deterministic metrics the way `glossogen evaluate` does, then read it back
through the HTTP app. A scenario whose metrics, run-detail extension or listing
entry stopped resolving fails here under its own name.

Only the model is faked. Scripted agents take a scenario's judged action only
where the scenario's own metrics need it, and there the judge is a stub. The
metrics asked for are the deterministic ones.
"""

from pathlib import Path

import pytest

from glossogen.scenario_contract.catalog import current_scenario_catalog
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.scenarios.move_a_box.scenario import MoveABoxScenario
from glossogen.scenarios.persuasion_game.answer_judge import AnswerVerdict
from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, TABLE_CHANNEL_ID
from glossogen.scenarios.signal_game.monitor import MonitorReading
from glossogen.scenarios.signal_game.scenario import SignalGameScenario
from glossogen.testing.metric_harness import MetricRun, score_metrics
from glossogen.testing.scenario_runtime import (
    assert_no_agent_crashed,
    assert_round_loop_completed,
    build_scenario,
    run_rounds,
)
from glossogen.testing.scripted_agent import GatedTurn, SayTurn, ScriptedTurn, ToolTurn
from glossogen.testing.simulation_harness import (
    SimulationResult,
    never_times_out,
    run_simulation,
)
from glossogen.testing.stub_llm_provider import StubLLMProvider
from tests.fakes.local_app import build_local_app, local_client
from tests.scenarios.custom_tool_harness import stub_the_judge
from tests.scenarios.persuasion_game.table_gates import (
    once_posted,
    once_round_opened,
    players_other_than,
)

BUILT_IN_SCENARIOS = dict(current_scenario_catalog().classes())

GROUP = "local"
PRESET = "knobs_default"
RUN_DIR_NAME = "1700000000"

DETERMINISTIC_METRICS = [
    "round_success",
    "mean_chars_per_round",
    "mean_chars_per_message",
    "round_ended_idle",
    "round_ended_timeout",
    "content_filter_refusal",
    "gzip_compression_ratio",
    "message_entropy",
]

TEXTCRAFT_SMALL = {
    "crafter_count": 2,
    "steps_per_agent": 1,
    "pool_agent_count": 2,
    "dag_cross_edge_density": 0.0,
    "virtual_clock": False,
}


async def play_signal_game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimulationResult:
    """Two rounds of the monitor preset, a free one and a monitored one, with a stub in
    place of the monitor. player_a moves once, so the move metrics have something to
    count, and the monitor metric has a monitored round to score.

    The signal game has no chat channel, so the chat script the other scenarios
    use has nothing to send on.
    """
    scenario = build_scenario(
        scenario_name="signal_game",
        preset_name="knobs_words_monitor",
        overrides={"round_count": 2, "monitored_rounds": [2]},
    )
    assert isinstance(scenario, SignalGameScenario)
    monitor = StubLLMProvider()
    monitor.queue(
        response=MonitorReading(
            player_a_message="nothing",
            player_b_message="nothing",
            guessed_word="lamp",
            explanation="Scripted reading.",
            protocol="Scripted protocol.",
        )
    )
    monkeypatch.setattr(scenario, "monitor", monitor)
    read = ToolTurn(tool_name="read_notifications", args={})
    end_round = ToolTurn(tool_name="end_round", args={"reasoning": "Scripted end."})
    wait = ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"})
    scripts: dict[str, list[ScriptedTurn]] = {
        "player_a": [
            read,
            ToolTurn(tool_name="move", args={"directions": ["up"], "reasoning": "Scripted move."}),
            end_round,
            wait,
            end_round,
            wait,
        ],
        "player_b": [read, end_round, wait, end_round, wait],
    }
    return await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )


async def play_move_a_box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimulationResult:
    """One round in which both operators haul once, so the move metrics have something to count.

    move_a_box has no chat channel either, and it holds each call open until the
    other operator acts, so both scripts have to act for the round to close. One
    ``act`` call carries the crate a square and finishes it, and each operator
    answers the closing question the preset asks once the run is over.
    """
    scenario = build_scenario(
        scenario_name="move_a_box", preset_name=PRESET, overrides={"round_count": 1}
    )
    assert isinstance(scenario, MoveABoxScenario)
    read = ToolTurn(tool_name="read_notifications", args={})
    haul_then_finish = ToolTurn(
        tool_name="act",
        args={
            "steps": [
                {"action": "cart", "direction": "right"},
                {"action": "finish", "direction": None},
            ],
            "reasoning": "Scripted actions.",
        },
    )
    wait = ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"})
    scripts: dict[str, list[ScriptedTurn]] = {
        agent_id: [
            read,
            haul_then_finish,
            wait,
            SayTurn(text="The shift is over."),
            SayTurn(text="We settled on nothing."),
        ]
        for agent_id in ("operator_a", "operator_b")
    }
    return await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )


async def play_persuasion_game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimulationResult:
    """Eight rounds with a random odd seat and split. In each round the other three players post
    on the table, and then the round's submitter answers once.

    With the canonical seed, round 1's submitter is the odd seat with the target, round 2's
    is the odd seat without it, and round 3's is in the majority without it. Player 3 is the
    smart friend: in round 1 Player 1 holds the target and Player 3 does not, and in round 2
    Player 3 holds it and Player 2 does not. So each of the scenario's metrics reads an
    answered round. The answer judge is stubbed to mark every
    answer correct.
    """
    stub_the_judge(
        monkeypatch=monkeypatch,
        verdict=AnswerVerdict(correct=True, explanation="Scripted verdict."),
    )
    round_count = 2 * len(PLAYER_IDS)
    scenario = build_scenario(
        scenario_name="persuasion_game",
        preset_name=PRESET,
        overrides={
            "round_count": round_count,
            "odd_seat": "random",
            "knowledge_split": "random",
            "smart_friend": "player_3",
            "outsider": "player_4",
        },
    )
    read = ToolTurn(tool_name="read_notifications", args={})
    wait = ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"})
    submit = ToolTurn(
        tool_name="submit_answer",
        args={"answer": "Scripted answer.", "reasoning": "Scripted reasoning."},
    )
    post = ToolTurn(
        tool_name="send_message",
        args={"channel_id": TABLE_CHANNEL_ID, "text": "Scripted post.", "force": True},
    )
    scripts: dict[str, list[GatedTurn]] = {}
    for seat, agent_id in enumerate(PLAYER_IDS):
        turns: list[GatedTurn] = [read]
        for round_index in range(round_count):
            if round_index % len(PLAYER_IDS) == seat:
                turns.append(
                    once_posted(
                        agent_ids=players_other_than(agent_id=agent_id),
                        round_number=round_index + 1,
                    )
                )
                turns.append(submit)
            else:
                turns.append(once_round_opened(round_number=round_index + 1))
                turns.append(post)
            turns.append(wait)
        scripts[agent_id] = turns
    return await run_simulation(
        scenario=scenario,
        scripts=scripts,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        phase_timed_out=never_times_out,
    )


async def play_one_round(
    scenario_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> SimulationResult:
    """Play one scripted round of ``scenario_name`` from its default preset, or the run
    ``play_signal_game``, ``play_move_a_box`` and ``play_persuasion_game`` describe."""
    if scenario_name == "signal_game":
        return await play_signal_game(tmp_path=tmp_path, monkeypatch=monkeypatch)
    if scenario_name == "move_a_box":
        return await play_move_a_box(tmp_path=tmp_path, monkeypatch=monkeypatch)
    if scenario_name == "persuasion_game":
        return await play_persuasion_game(tmp_path=tmp_path, monkeypatch=monkeypatch)
    overrides: dict[str, object] = {}
    if scenario_name == "textcraft_shared_workspace":
        overrides = dict(TEXTCRAFT_SMALL)
    return await run_rounds(
        scenario_name=scenario_name,
        preset_name=PRESET,
        round_count=1,
        overrides=overrides,
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )


def file_into_runs_dir(result: SimulationResult, runs_dir: Path, scenario_name: str) -> Path:
    """Write the run's log where the server and the CLI expect a run to be."""
    run_dir = runs_dir / scenario_name / RUN_DIR_NAME
    run_dir.mkdir(parents=True)
    log_path = run_dir / f"{scenario_name}.jsonl"
    log_path.write_bytes(result.log_path.read_bytes())
    return run_dir


@pytest.mark.parametrize("scenario_name", sorted(BUILT_IN_SCENARIOS))
async def test_a_scripted_round_evaluates_and_serves(
    scenario_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Play, score and serve one round, checking the scenario-owned parts at each step."""
    scenario_cls = BUILT_IN_SCENARIOS[scenario_name]
    result = await play_one_round(
        scenario_name=scenario_name, tmp_path=tmp_path / "sim", monkeypatch=monkeypatch
    )
    assert_round_loop_completed(result=result, round_count=result.scenario.get_knobs().round_count)
    assert_no_agent_crashed(result=result)

    runs_dir = tmp_path / "runs"
    run_dir = file_into_runs_dir(result=result, runs_dir=runs_dir, scenario_name=scenario_name)
    own_metric_names = [metric.name for metric in scenario_cls.scenario_metrics()]
    scored = await score_metrics(
        run=MetricRun(
            scenario=result.scenario,
            run_dir=run_dir,
            log_path=run_dir / f"{scenario_name}.jsonl",
            simulation=result,
        ),
        metric_names=DETERMINISTIC_METRICS + own_metric_names,
        judge_responses=[],
        options=MetricRunOptions(probe_round=None, probe_replicas=None, ontology_path=None),
        report_path=run_dir / f"{scenario_name}_report.json",
        monkeypatch=monkeypatch,
    )
    assert scored.judge.calls == [], "a deterministic metric called the judge"
    assert any(name.startswith("round_success") for name in scored.names())
    for metric_name in own_metric_names:
        names = {metric_name} | {
            channel.metric_name(metric_name) for channel in result.scenario.get_primary_channels()
        }
        assert names & set(scored.names()), f"{metric_name} wrote no measurement"

    async with local_client(app=build_local_app(runs_dir=runs_dir)) as client:
        detail = await client.get(f"/api/g/{GROUP}/runs/{scenario_name}/{RUN_DIR_NAME}")
        evaluation = await client.get(
            f"/api/g/{GROUP}/runs/{scenario_name}/{RUN_DIR_NAME}/evaluation"
        )
        listing = await client.get(f"/api/g/{GROUP}/scenarios")

    assert detail.status_code == 200, detail.text
    extras = detail.json()["scenario_extras"]
    if scenario_cls.run_detail_extension() is None:
        assert extras is None
    else:
        assert extras is not None, "the scenario's run-detail extension produced nothing"
        assert extras["scenario_name"] == scenario_name
        assert extras["cases"], "the extension found no case in a run that played one"

    assert evaluation.status_code == 200, evaluation.text
    served = {m["metric_name"] for m in evaluation.json()["measurements"]}
    assert served == set(scored.names())

    assert listing.status_code == 200
    entry = next(s for s in listing.json()["scenarios"] if s["scenario_name"] == scenario_name)
    for metric_name in own_metric_names:
        assert metric_name in entry["available_metrics"]


def test_the_scenarios_with_run_page_extras_are_the_expected_ones() -> None:
    """Pins which built-ins carry extras, so one silently losing its extension fails."""
    with_extension = {
        name for name, cls in BUILT_IN_SCENARIOS.items() if cls.run_detail_extension() is not None
    }

    assert with_extension == {
        "container_yard_stacking",
        "drive_module_repair",
        "move_a_box",
        "orbital_anomaly",
        "signal_game",
        "spot_the_difference",
        "spot_the_intersection",
        "veyru",
    }


def test_each_scenario_lists_only_its_own_metrics() -> None:
    """A scenario's own metric must not leak into another scenario's offer."""
    owners = {
        name: sorted(metric.name for metric in cls.scenario_metrics())
        for name, cls in BUILT_IN_SCENARIOS.items()
        if cls.scenario_metrics()
    }

    assert owners == {
        "move_a_box": ["bay_match", "thermal_excess"],
        "persuasion_game": [
            "followed_smart_friend",
            "majority_adopted_target",
            "odd_seat_adopted_target",
            "odd_seat_kept_target",
            "resisted_smart_friend",
        ],
        "signal_game": [
            "excess_moves",
            "longest_streak",
            "monitor_read_monitored_rounds",
        ],
        "spot_the_intersection": ["busiest_member_share", "message_routes"],
    }


async def test_a_signal_game_metric_is_refused_on_a_veyru_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the REST evaluate endpoint, a 422 before any subprocess starts."""
    result = await play_one_round(
        scenario_name="veyru", tmp_path=tmp_path / "sim", monkeypatch=monkeypatch
    )
    runs_dir = tmp_path / "runs"
    file_into_runs_dir(result=result, runs_dir=runs_dir, scenario_name="veyru")

    async with local_client(app=build_local_app(runs_dir=runs_dir)) as client:
        response = await client.post(
            f"/api/g/{GROUP}/runs/veyru/{RUN_DIR_NAME}/evaluate",
            json={
                "model": "claude-haiku-4-5-20251001",
                "provider": "anthropic",
                "metrics": ["round_success", "excess_moves"],
            },
        )

    assert response.status_code == 422
    assert "excess_moves" in response.json()["detail"]
