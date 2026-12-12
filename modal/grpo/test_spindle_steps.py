"""Whole training steps and tests on the spindle backend, on CPU.

The backend is the real ``SpindleBackend``, and its Tinker server is ``FakeTinkerService``
(loop_fakes.py). The games are real signal_game runs in this process with scripted players,
with the GLM game config. Run from the repository root:

    VIRTUAL_ENV= uv run --no-sync pytest modal/grpo/test_spindle_steps.py
"""

import json
from pathlib import Path
from typing import Any, NamedTuple

import loop_fakes
import numpy
import pytest
from grpo_loop import StepPlan, chosen_backend, evaluate, initialize, parser, train
from loop_fakes import (
    GRAD_NORM,
    SAMPLED_LOGPROB,
    SPINDLE_MODEL,
    TRAINER_LOGPROB,
    FakeTinkerService,
    ScriptedGameLauncher,
)
from loop_services import GameSpec, Loop, LoopSettings, StartFrom, run_folder
from partner import Partner, PartnerAdapter
from signal_game_rewards import Reward
from spindle_backend import SpindleBackend, SpindleConnection
from spindle_batch import LogprobGapTooLarge
from spindle_records import adapter_dir, read_run_settings
from trained_adapters import AdapterTrainedOnOtherGames

from glossogen.model_catalog.provider_catalog import SELF_HOSTED_API_KEY_VAR, Provider
from glossogen.scenario_contract.base_knobs import AgentModelOverride
from glossogen.scenario_contract.scenario_sources import (
    load_configured_scenario_catalog_unless_loaded,
)

HERE = Path(__file__).resolve().parent
RUN = "glm-run"
SPINDLE_URL = "http://spindle.test/"
API_KEY = "spindle-key"
FIRST_SEED = 1000


class SpindleUnderTest(NamedTuple):
    """A loop on the spindle backend over a fake server, and the fakes, for a test to inspect."""

    loop: Loop
    backend: SpindleBackend
    service: FakeTinkerService
    launcher: ScriptedGameLauncher


def never_interrupt(spec: GameSpec) -> bool:
    """Let every game play."""
    _ = spec
    return False


def two_round_glm_config(*, tmp_path: Path) -> Path:
    """The shipped GLM game config with 2 rounds."""
    config = json.loads((HERE / "signal_game_shapes_glm.json").read_text())
    config["round_count"] = 2
    path = tmp_path / "game_config.json"
    path.write_text(json.dumps(config))
    return path


def connection() -> SpindleConnection:
    """The fake server's address, model and key."""
    return SpindleConnection(url=SPINDLE_URL, model=SPINDLE_MODEL, api_key=API_KEY)


def spindle_loop(
    *, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, service: FakeTinkerService, run: str
) -> SpindleUnderTest:
    """A loop for the run ``run`` on the spindle backend, with its folders under ``tmp_path``.

    Each call is a new loop process; calls with the same ``service`` reach the same server.
    """
    load_configured_scenario_catalog_unless_loaded()
    settings = LoopSettings(
        run_name=run,
        runs_dir=tmp_path / "runs",
        records_dir=tmp_path / "records",
        game_config=two_round_glm_config(tmp_path=tmp_path),
        concurrency=1,
    )
    backend = SpindleBackend(
        service=service, connection=connection(), run_dir=run_folder(settings=settings)
    )
    launcher = ScriptedGameLauncher(
        settings=settings, server=service, monkeypatch=monkeypatch, interrupt=never_interrupt
    )
    return SpindleUnderTest(
        loop=Loop(settings=settings, backend=backend, launcher=launcher, read_judge=None),
        backend=backend,
        service=service,
        launcher=launcher,
    )


async def initialized(
    *, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, service: FakeTinkerService, run: str
) -> SpindleUnderTest:
    """A spindle loop whose run ``init`` created with the untrained adapter."""
    tested = spindle_loop(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=run)
    await tested.backend.start()
    await initialize(backend=tested.backend, partner=None, start_from=None)
    return tested


def plan(*, overlap: bool) -> StepPlan:
    """2 games on each of 2 seeds per step, scored on the first item, with no tests."""
    return StepPlan(
        reward=Reward.FIRST_ITEM,
        first_seed=FIRST_SEED,
        seeds_per_step=2,
        games_per_seed=2,
        partner=None,
        overlap=overlap,
        evaluation=None,
    )


def step_lines(*, tested: SpindleUnderTest) -> list[dict[str, Any]]:
    """The lines of the run's ``steps.jsonl``."""
    path = run_folder(settings=tested.loop.settings) / "steps.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def sampler_path(*, run: int, step: int) -> str:
    """The sampler path that the fake server gives adapter ``step`` of its training run ``run``."""
    return f"tinker://run{run}/sampler_weights/step_{step}"


def state_path(*, run: int, step: int) -> str:
    """The state path that the fake server gives adapter ``step`` of its training run ``run``."""
    return f"tinker://run{run}/weights/step_{step}"


def models_by_step(*, tested: SpindleUnderTest) -> dict[int, set[str]]:
    """The models that played each step's games, from the order in which the games played."""
    by_step: dict[int, set[str]] = {}
    for game, model in zip(tested.launcher.played, tested.launcher.models, strict=True):
        step = (game.seed - FIRST_SEED) // 2
        by_step.setdefault(step, set()).add(model)
    return by_step


async def test_a_step_trains_through_tinker_and_the_next_step_plays_the_new_sampler_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tested = await initialized(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        service=FakeTinkerService(model=SPINDLE_MODEL),
        run=RUN,
    )

    await train(loop=tested.loop, plan=plan(overlap=False), last_step=1)

    assert models_by_step(tested=tested) == {
        0: {sampler_path(run=0, step=0)},
        1: {sampler_path(run=0, step=1)},
    }
    assert [
        (call.name, call.detail) for call in tested.service.calls if call.name != "forward_backward"
    ] == [
        ("create_lora_training_client", f"{SPINDLE_MODEL} 16 True"),
        ("save_weights_for_sampler", sampler_path(run=0, step=0)),
        ("save_state", state_path(run=0, step=0)),
        ("forward", "run0 2 importance_sampling"),
        ("optim_step", "run0 0.0001 1.0 0.9 0.999 1e-08"),
        ("save_weights_for_sampler", sampler_path(run=0, step=1)),
        ("save_state", state_path(run=0, step=1)),
        ("forward", "run0 4 importance_sampling"),
        ("optim_step", "run0 0.0001 1.0 0.9 0.999 1e-08"),
        ("save_weights_for_sampler", sampler_path(run=0, step=2)),
        ("save_state", state_path(run=0, step=2)),
    ]
    assert all(
        call.detail.endswith("importance_sampling")
        for call in tested.service.calls
        if call.name == "forward_backward"
    )
    lines = step_lines(tested=tested)
    assert [(line["step"], line["adapter"], line["finished"]) for line in lines] == [
        (0, 0, 4),
        (1, 1, 4),
    ]
    assert [line["saved_adapter"] for line in lines] == [
        sampler_path(run=0, step=1),
        sampler_path(run=0, step=2),
    ]
    assert all(line["trainer"]["grad_norm"] == GRAD_NORM for line in lines)
    assert all(line["trainer"]["peak_memory_gb"] is None for line in lines)
    for datum in tested.service.sent:
        sampled = datum.loss_fn_inputs["logprobs"].tolist()
        assert set(sampled) <= {0.0, SAMPLED_LOGPROB}
    tokens = numpy.load(
        adapter_dir(run_dir=run_folder(settings=tested.loop.settings), step=1)
        / "token_logprobs.npz"
    )
    assert tokens["sampler"].tolist() == pytest.approx([SAMPLED_LOGPROB] * len(tokens["sampler"]))
    assert tokens["trainer"].tolist() == pytest.approx([TRAINER_LOGPROB] * len(tokens["trainer"]))


async def test_a_trainer_far_from_the_sampler_stops_the_step_before_any_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tested = await initialized(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        service=FakeTinkerService(model=SPINDLE_MODEL),
        run=RUN,
    )
    monkeypatch.setattr(loop_fakes, "TRAINER_LOGPROB", SAMPLED_LOGPROB + 1.0)

    with pytest.raises(LogprobGapTooLarge):
        await train(loop=tested.loop, plan=plan(overlap=False), last_step=0)

    called = {call.name for call in tested.service.calls}
    assert "forward" in called
    assert called.isdisjoint({"forward_backward", "optim_step"})
    step_1 = adapter_dir(run_dir=run_folder(settings=tested.loop.settings), step=1)
    assert (step_1 / "token_logprobs.npz").exists()
    assert not (run_folder(settings=tested.loop.settings) / "steps.jsonl").exists()


@pytest.mark.parametrize("overlap", [False, True])
async def test_overlapped_spindle_steps_play_the_adapter_before(
    overlap: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tested = await initialized(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        service=FakeTinkerService(model=SPINDLE_MODEL),
        run=RUN,
    )

    await train(loop=tested.loop, plan=plan(overlap=overlap), last_step=2)

    played = {step: {sampler_path(run=0, step=step)} for step in range(3)}
    if overlap:
        played = {
            0: {sampler_path(run=0, step=0)},
            1: {sampler_path(run=0, step=0)},
            2: {sampler_path(run=0, step=1)},
        }
    assert models_by_step(tested=tested) == played
    assert [line["step"] for line in step_lines(tested=tested)] == [0, 1, 2]


async def test_eval_in_a_new_process_plays_the_recorded_sampler_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FakeTinkerService(model=SPINDLE_MODEL)
    trained = await initialized(
        tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN
    )
    await train(loop=trained.loop, plan=plan(overlap=False), last_step=0)

    tested = spindle_loop(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)
    await tested.backend.start()
    await evaluate(loop=tested.loop, step=1, games_per_seed=1, seeds=[45, 46], partner=None)

    assert tested.launcher.models == [sampler_path(run=0, step=1)] * 2
    [line] = (run_folder(settings=tested.loop.settings) / "eval.jsonl").read_text().splitlines()
    assert json.loads(line)["step"] == 1


async def test_a_resumed_run_trains_from_the_newest_state_with_its_optimizer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FakeTinkerService(model=SPINDLE_MODEL)
    first = await initialized(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)
    await train(loop=first.loop, plan=plan(overlap=False), last_step=0)

    again = spindle_loop(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)
    await again.backend.start()
    await train(loop=again.loop, plan=plan(overlap=False), last_step=1)

    created = [call for call in service.calls if call.name.startswith("create_")]
    assert [(call.name, call.detail) for call in created] == [
        ("create_lora_training_client", f"{SPINDLE_MODEL} 16 True"),
        ("create_training_client_from_state_with_optimizer", state_path(run=0, step=1)),
    ]
    assert again.launcher.models == [sampler_path(run=0, step=1)] * 4
    assert [line["saved_adapter"] for line in step_lines(tested=again)] == [
        sampler_path(run=0, step=1),
        sampler_path(run=1, step=2),
    ]


async def test_a_step_saved_before_a_stop_returns_its_metrics_and_refuses_other_games(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FakeTinkerService(model=SPINDLE_MODEL)
    first = await initialized(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)
    await train(loop=first.loop, plan=plan(overlap=False), last_step=0)
    [line] = step_lines(tested=first)
    calls = len(service.calls)

    again = spindle_loop(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)
    trained = await again.backend.train_step(step=1, sequences=[], run_ids=line["run_ids"])

    assert trained.adapter == sampler_path(run=0, step=1)
    assert trained.metrics.kl == line["trainer"]["kl"]
    assert len(service.calls) == calls
    with pytest.raises(AdapterTrainedOnOtherGames):
        await again.backend.train_step(step=1, sequences=[], run_ids=["signal_game/other"])


@pytest.mark.parametrize(
    ("optimizer", "created"),
    [
        ("copy", "create_training_client_from_state_with_optimizer"),
        ("fresh", "create_training_client_from_state"),
    ],
)
async def test_init_starts_from_another_runs_state(
    optimizer: str, created: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FakeTinkerService(model=SPINDLE_MODEL)
    await initialized(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run="origin")
    tested = spindle_loop(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)
    start = StartFrom(run="origin", step=0, optimizer=optimizer)

    await initialize(backend=tested.backend, partner=None, start_from=start)

    assert (service.calls[-3].name, service.calls[-3].detail) == (
        created,
        state_path(run=0, step=0),
    )
    assert await tested.backend.policy_model(step=0) == sampler_path(run=1, step=0)
    recorded = read_run_settings(run_dir=run_folder(settings=tested.loop.settings)).start_from
    assert recorded is not None
    assert (recorded.run, recorded.step, recorded.optimizer) == ("origin", 0, optimizer)
    with pytest.raises(ValueError, match="already exists"):
        await initialize(backend=tested.backend, partner=None, start_from=None)


async def test_the_games_reach_the_openai_route_with_the_servers_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tested = spindle_loop(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        service=FakeTinkerService(model=SPINDLE_MODEL),
        run=RUN,
    )

    server = await tested.backend.policy_server()

    assert server.url == "http://spindle.test/oai/api/v1"
    assert server.environment == {SELF_HOSTED_API_KEY_VAR: API_KEY}


async def test_start_refuses_a_server_without_the_model_and_stop_ends_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = FakeTinkerService(model="other/model")
    tested = spindle_loop(tmp_path=tmp_path, monkeypatch=monkeypatch, service=service, run=RUN)

    with pytest.raises(ValueError, match="not zai-org/GLM-5.3-Flash"):
        await tested.backend.start()
    await tested.backend.stop(failed=True)

    assert service.closed == ["errored"]


async def test_a_partner_with_an_adapter_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = PartnerAdapter(run="coded", step=10)
    partner = Partner(
        seat="player_a",
        model_override=AgentModelOverride(
            model=adapter.model_name(), provider=Provider.SELF_HOSTED, model_settings=None
        ),
        base_url=None,
        adapter=adapter,
    )
    tested = spindle_loop(
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
        service=FakeTinkerService(model=SPINDLE_MODEL),
        run=RUN,
    )

    with pytest.raises(ValueError, match="only on the modal backend"):
        await initialize(backend=tested.backend, partner=partner, start_from=None)


SPINDLE_ARGUMENTS = [
    "--spindle-url",
    SPINDLE_URL,
    "--spindle-model",
    SPINDLE_MODEL,
    "--spindle-api-key-env",
    "SPINDLE_TEST_KEY",
]


def test_the_spindle_backend_takes_its_flags_and_the_records_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPINDLE_TEST_KEY", API_KEY)
    init = ["init", "--backend", "spindle", "--run", RUN, *SPINDLE_ARGUMENTS]

    backend = chosen_backend(
        arguments=parser().parse_args(args=[*init, "--records-dir", str(tmp_path)])
    )

    assert isinstance(backend, SpindleBackend)
    with pytest.raises(SystemExit, match="needs --records-dir"):
        chosen_backend(arguments=parser().parse_args(args=init))
    with pytest.raises(SystemExit, match="takes no --app"):
        chosen_backend(
            arguments=parser().parse_args(
                args=[*init, "--records-dir", str(tmp_path), "--app", "app"]
            )
        )
    monkeypatch.delenv("SPINDLE_TEST_KEY")
    with pytest.raises(SystemExit, match="SPINDLE_TEST_KEY, which is not set"):
        chosen_backend(arguments=parser().parse_args(args=[*init, "--records-dir", str(tmp_path)]))


def test_the_modal_backend_takes_no_spindle_flags() -> None:
    arguments = parser().parse_args(
        args=["init", "--backend", "modal", "--app", "app", "--run", RUN, *SPINDLE_ARGUMENTS]
    )
    with pytest.raises(SystemExit, match="takes no --spindle-url"):
        chosen_backend(arguments=arguments)
    without_app = parser().parse_args(args=["init", "--backend", "modal", "--run", RUN])
    with pytest.raises(SystemExit, match="needs --app"):
        chosen_backend(arguments=without_app)
