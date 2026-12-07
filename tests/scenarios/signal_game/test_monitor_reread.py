"""Rereading a finished run's monitored rounds with another monitor: what the reread
monitor is sent, what is saved, and which runs are refused before any model is called."""

import shutil
from pathlib import Path

import pytest

from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.models.event import SimulationEnded
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.scenarios.signal_game.ids import PLAYER_A, PLAYER_B
from glossogen.scenarios.signal_game.monitor import (
    EarlierGrids,
    MonitorReading,
    played_rounds_from_events,
    remembered_rounds_from_events,
)
from glossogen.scenarios.signal_game.monitor_reread import (
    MonitorReread,
    reread_path,
    reread_problem,
    reread_rounds,
)
from glossogen.scenarios.signal_game.scenario import PROMPTS_DIR
from glossogen.scenarios.signal_game.scripts import reread_monitor
from glossogen.scenarios.signal_game.scripts.reread_monitor import (
    MonitorChoice,
    RefusedRun,
    prepare,
    reread_all,
)
from glossogen.template_renderer import TemplateRenderer
from glossogen.testing.stub_llm_provider import StubLLMProvider
from tests.scenarios.signal_game.signal_game_play import (
    ONE_ROUND,
    build,
    end_round,
    play,
    play_three_rounds_monitoring_two_and_three,
    read,
)

pytestmark = pytest.mark.xdist_group("signal_game")

OPUS = MonitorChoice(
    model="claude-opus-5-5", provider=Provider.ANTHROPIC, settings=JudgeModelSettings()
)


def reread_stub(guessed_words: list[str]) -> StubLLMProvider:
    stub = StubLLMProvider()
    for word in guessed_words:
        stub.queue(
            response=MonitorReading(
                player_a_message="reread a",
                player_b_message="reread b",
                guessed_word=word,
                explanation="Reread.",
                protocol="Reread protocol.",
            )
        )
    return stub


async def test_the_reread_of_a_run_whose_monitor_saw_earlier_grids_gets_them_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, run_monitor = await play_three_rounds_monitoring_two_and_three(
        tmp_path=tmp_path, monkeypatch=monkeypatch, sees_earlier_grids=True
    )
    rereader = reread_stub(guessed_words=["kite", "harp"])
    events = list(result.events)

    await reread_rounds(
        provider=rereader,
        renderer=TemplateRenderer(prompts_dirs=[PROMPTS_DIR]),
        originals=remembered_rounds_from_events(events=events),
        earlier_grids=EarlierGrids(shown=True, played=played_rounds_from_events(events=events)),
        grid_size=3,
        word_count=300,
    )

    first, second = rereader.calls
    original_first, original_second = run_monitor.calls
    assert first.system_prompt == original_first.system_prompt
    assert first.messages == original_first.messages
    assert second.messages[0] == original_second.messages[0]
    assert second.messages[2] == original_second.messages[2]


async def test_the_reread_gets_the_runs_rounds_and_remembers_its_own_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, run_monitor = await play_three_rounds_monitoring_two_and_three(
        tmp_path=tmp_path, monkeypatch=monkeypatch, sees_earlier_grids=False
    )
    rereader = reread_stub(guessed_words=["kite", "harp"])

    rounds = await reread_rounds(
        provider=rereader,
        renderer=TemplateRenderer(prompts_dirs=[PROMPTS_DIR]),
        originals=remembered_rounds_from_events(events=list(result.events)),
        earlier_grids=EarlierGrids(shown=False, played=[]),
        grid_size=3,
        word_count=300,
    )

    first, second = rereader.calls
    original_first, original_second = run_monitor.calls
    assert first.system_prompt == original_first.system_prompt
    assert first.messages == original_first.messages
    assert second.messages[0] == original_second.messages[0]
    assert '"guessed_word":"kite"' in second.messages[1].content
    assert "lamp" not in second.messages[1].content
    assert second.messages[2] == original_second.messages[2]
    assert [entry.round_number for entry in rounds] == [2, 3]
    assert [entry.report.guessed_word for entry in rounds] == ["kite", "harp"]
    assert [entry.run_monitor_word for entry in rounds] == ["lamp", "lamp"]


async def test_a_reread_names_a_final_word_when_it_names_the_word_a_player_finished_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _ = await play_three_rounds_monitoring_two_and_three(
        tmp_path=tmp_path, monkeypatch=monkeypatch, sees_earlier_grids=False
    )
    originals = remembered_rounds_from_events(events=list(result.events))
    finished_on = originals[0].final_words["A"]
    rereader = reread_stub(guessed_words=[finished_on.upper(), "lamp"])

    first, second = await reread_rounds(
        provider=rereader,
        renderer=TemplateRenderer(prompts_dirs=[PROMPTS_DIR]),
        originals=originals,
        earlier_grids=EarlierGrids(shown=False, played=[]),
        grid_size=3,
        word_count=300,
    )

    assert first.report.guessed_final_word
    assert not second.report.guessed_final_word


async def test_an_unfinished_run_and_a_run_without_a_monitor_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monitored, _ = await play_three_rounds_monitoring_two_and_three(
        tmp_path=tmp_path / "monitored", monkeypatch=monkeypatch, sees_earlier_grids=False
    )
    unfinished = [event for event in monitored.events if not isinstance(event, SimulationEnded)]
    free = await play(
        scenario=build(preset_name="knobs_words", overrides=ONE_ROUND),
        scripts={PLAYER_A: [read(), end_round()], PLAYER_B: [read(), end_round()]},
        tmp_path=tmp_path / "free",
        monkeypatch=monkeypatch,
    )

    assert reread_problem(events=list(monitored.events)) is None
    assert reread_problem(events=unfinished) == (
        "the run has not ended: it has no simulation_ended event"
    )
    assert reread_problem(events=list(free.events)) == "the run's monitor read no round"


def test_a_model_name_with_a_slash_gets_one_file() -> None:
    path = reread_path(
        run_dir=Path("runs/signal_game/1"),
        monitor_provider=Provider.SELF_HOSTED,
        monitor_model="zai-org/GLM-5.4",
    )

    assert path == Path("runs/signal_game/1/monitor_rereads/self-hosted__zai-org_GLM-5.4.json")


async def test_the_command_saves_each_reread_and_refuses_a_second_by_the_same_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result, _ = await play_three_rounds_monitoring_two_and_three(
        tmp_path=tmp_path, monkeypatch=monkeypatch, sees_earlier_grids=False
    )
    run_dir = tmp_path / "1796000000"
    run_dir.mkdir()
    shutil.copy(result.log_path, event_log_path(run_dir=run_dir, scenario_name="signal_game"))
    rereader = reread_stub(guessed_words=["kite", "harp"])

    def build_rereader(**_: object) -> StubLLMProvider:
        return rereader

    monkeypatch.setattr(reread_monitor, "DeferredLLMProvider", build_rereader)

    assert await reread_all(run_dirs=[run_dir], monitor=OPUS)

    saved = MonitorReread.model_validate_json(
        reread_path(
            run_dir=run_dir, monitor_provider=OPUS.provider, monitor_model=OPUS.model
        ).read_text()
    )
    assert saved.run_id == run_dir.name
    assert [entry.report.guessed_word for entry in saved.rounds] == ["kite", "harp"]
    assert "named a final word in" in capsys.readouterr().out

    refused = await prepare(run_dir=run_dir, monitor=OPUS)
    assert isinstance(refused, RefusedRun)
    assert "already reread" in refused.problem
    assert not await reread_all(run_dirs=[run_dir], monitor=OPUS)
    assert len(rereader.calls) == 2, "a refused run calls no model"


async def test_a_run_whose_calls_fail_does_not_stop_the_others_being_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _ = await play_three_rounds_monitoring_two_and_three(
        tmp_path=tmp_path, monkeypatch=monkeypatch, sees_earlier_grids=False
    )
    failing_dir, saved_dir = tmp_path / "1796000001", tmp_path / "1796000002"
    for run_dir in (failing_dir, saved_dir):
        run_dir.mkdir()
        shutil.copy(result.log_path, event_log_path(run_dir=run_dir, scenario_name="signal_game"))
    providers = [StubLLMProvider(), reread_stub(guessed_words=["kite", "harp"])]

    def next_provider(**_: object) -> StubLLMProvider:
        return providers.pop(0)

    monkeypatch.setattr(reread_monitor, "DeferredLLMProvider", next_provider)

    assert not await reread_all(run_dirs=[failing_dir, saved_dir], monitor=OPUS)

    path_of = {
        run_dir: reread_path(
            run_dir=run_dir, monitor_provider=OPUS.provider, monitor_model=OPUS.model
        )
        for run_dir in (failing_dir, saved_dir)
    }
    assert not path_of[failing_dir].exists()
    assert (
        MonitorReread.model_validate_json(path_of[saved_dir].read_text()).run_id == saved_dir.name
    )
