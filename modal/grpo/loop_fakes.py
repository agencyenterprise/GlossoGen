"""Fakes of the loop's services, for tests that run whole training steps on CPU.

``FakeBackend`` stands in for the modal backend's deployed app. Its policy server runs
adapter_loader.py's ``LoadedAdapters`` against a fake vLLM that only tracks which adapters are
loaded. Its trainer saves each adapter's metrics and games in a folder, as grpo_app.py does on
the volume, and returns made-up metrics. ``FakeTinkerService`` stands in for a Spindle server
behind the real ``SpindleBackend``: its trainer records each call and saves made-up ``tinker://``
paths, and its sampler serves the base model and each saved sampler path.
``ScriptedGameLauncher`` plays each game in this process: a real signal_game run with
GlossoGen's runtime, whose players follow random scripts instead of calling a model. Each
scripted answer carries token ids and logprobs, as a self-hosted model's answers do under
``record_token_ids``. No model, no network, no Modal call and no Tinker call is involved.
"""

import asyncio
import json
import random
import zlib
from collections.abc import Callable, Generator, Sequence
from pathlib import Path
from typing import Any, NamedTuple, Protocol

import pytest
from adapter_loader import LoadedAdapters, VllmReply
from adapter_names import adapter_path, model_name
from grpo_records import StepMetrics, TrainingSequence
from loop_services import (
    SCENARIO,
    Game,
    GameSpec,
    LoopSettings,
    PolicyServer,
    StartFrom,
    TrainedStep,
    write_labels,
)
from modal_backend import adapter_requests
from partner import Partner
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from tinker import types
from trained_adapters import METRICS_FILE, record_trained_games, saved_step

from glossogen.llm.self_hosted_chat_model import (
    PROMPT_TOKEN_IDS_DETAIL,
    TOKEN_IDS_DETAIL,
    TOKEN_LOGPROBS_DETAIL,
)
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_config import AgentConfig
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.scenario_contract.loader import get_scenario_class
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.testing import simulation_harness
from glossogen.testing.scenario_runtime import assert_no_agent_crashed
from glossogen.testing.scripted_agent import ScriptedTurn, ToolTurn, build_scripted_model
from glossogen.testing.simulation_harness import never_times_out, run_simulation

SAMPLED_LOGPROB = -0.5
"""The logprob that each scripted answer token is logged with."""
DIRECTIONS = ("up", "down", "left", "right")
URL = "http://policy.test/v1"


class FakeVllm:
    """The adapters that a fake vLLM server holds."""

    def __init__(self) -> None:
        self.loaded: set[str] = set()

    def post(self, *, path: str, body: dict[str, str]) -> VllmReply:
        """Load or unload one adapter, as vLLM's LoRA endpoints do."""
        name = body["lora_name"]
        if path.endswith("unload_lora_adapter"):
            self.loaded.discard(name)
            return VllmReply(status=200, body="unloaded")
        if name in self.loaded:
            return VllmReply(status=400, body=f"The lora adapter {name} has already been loaded")
        self.loaded.add(name)
        return VllmReply(status=200, body="loaded")


class TrainCall(NamedTuple):
    """One call of the fake trainer that trained, rather than returned saved metrics."""

    step: int
    run_ids: list[str]
    sequences: list[TrainingSequence]


class FakeBackend:
    """The deployed app: a policy server, a trainer and the run's partner, on CPU.

    ``kl_at`` gives the KL that the trainer reports for a step. ``fail_after_saving`` names a
    step whose call saves its adapter and then raises, as when the loop stops between the
    trainer's save and the step's record.
    """

    def __init__(
        self,
        *,
        run_name: str,
        adapters_dir: Path,
        partner: Partner | None,
        kl_at: dict[int, float],
        fail_after_saving: set[int],
    ) -> None:
        self.run_name = run_name
        self.vllm = FakeVllm()
        self.loader = LoadedAdapters(post=self.vllm.post)
        self.adapters_dir = adapters_dir
        self.partner = partner
        self.kl_at = kl_at
        self.fail_after_saving = fail_after_saving
        self.calls: list[TrainCall] = []
        self.loads: list[tuple[int, tuple[int, ...]]] = []
        self._save(step=0, run_ids=[], metrics=made_up_metrics(sequences=[], kl=0.0))

    async def start(self) -> None:
        """Nothing to start."""

    async def stop(self, *, failed: bool) -> None:
        """Nothing to stop."""
        _ = failed

    async def initialize(self, *, partner: Partner | None, start_from: StartFrom | None) -> str:
        """Adapter 0 is saved when the fake is made."""
        _ = (partner, start_from)
        return adapter_path(run_name=self.run_name, step=0)

    async def policy_server(self) -> PolicyServer:
        """The fake policy server's URL."""
        return PolicyServer(url=URL, environment={})

    async def policy_model(self, *, step: int) -> str:
        """The name under which the fake policy server plays adapter ``step``."""
        return model_name(run_name=self.run_name, step=step)

    def serves(self, *, model: str) -> bool:
        """Whether the fake vLLM holds ``model``."""
        return model in self.vllm.loaded

    async def load_adapter(self, *, step: int, keep: list[int], partner: Partner | None) -> None:
        """Handle each request as the policy server's loader thread does."""
        if not (self.adapters_dir / f"step_{step}").exists():
            raise RuntimeError(f"adapter {step} was never saved")
        requests = adapter_requests(run_name=self.run_name, step=step, keep=keep, partner=partner)
        for request in requests:
            result = self.loader.handle(request=request)
            if not result.loaded:
                raise RuntimeError(f"loading {request.name} failed: {result.body}")
        self.loads.append((step, tuple(keep)))

    async def train_step(
        self, *, step: int, sequences: list[TrainingSequence], run_ids: list[str]
    ) -> TrainedStep:
        """Return the saved metrics of a step trained on these games, or save made-up ones."""
        address = adapter_path(run_name=self.run_name, step=step)
        saved = saved_step(directory=self.adapters_dir / f"step_{step}", run_ids=run_ids)
        if saved is not None:
            return TrainedStep(metrics=saved, adapter=address)
        if not (self.adapters_dir / f"step_{step - 1}").exists():
            raise RuntimeError(f"adapter {step - 1} was never saved")
        metrics = made_up_metrics(sequences=sequences, kl=self.kl_at.get(step, 0.001))
        self._save(step=step, run_ids=run_ids, metrics=metrics)
        self.calls.append(TrainCall(step=step, run_ids=sorted(run_ids), sequences=sequences))
        if step in self.fail_after_saving:
            self.fail_after_saving.discard(step)
            raise RuntimeError(f"the loop stopped after the trainer saved adapter {step}")
        return TrainedStep(metrics=metrics, adapter=address)

    async def run_partner(self) -> Partner | None:
        """The run's partner."""
        return self.partner

    def _save(self, *, step: int, run_ids: list[str], metrics: StepMetrics) -> None:
        """Save an adapter's metrics and games, as grpo_app.py does."""
        directory = self.adapters_dir / f"step_{step}"
        directory.mkdir(parents=True)
        (directory / METRICS_FILE).write_text(json.dumps(metrics._asdict()) + "\n")
        record_trained_games(directory=directory, run_ids=run_ids)


def made_up_metrics(*, sequences: list[TrainingSequence], kl: float) -> StepMetrics:
    """Metrics with the batch's token counts and ``kl``."""
    marked = sum(sum(sequence.kl_mask[1:]) for sequence in sequences)
    return StepMetrics(
        policy_loss=0.0,
        kl=kl,
        marked_tokens=marked,
        advantaged_tokens=0,
        tokens=sum(len(sequence.input_ids) for sequence in sequences),
        grad_norm=0.0,
        clamped_tokens=0,
        ratio_mean=1.0,
        ratio_max=1.0,
        ratio_capped_share=0.0,
        seconds=0.0,
        peak_memory_gb=0.0,
    )


def part_token(*, kind: str, text: str) -> list[int]:
    """Two token ids for one message part: one for its kind, one for its text."""
    return [zlib.crc32(kind.encode()) % 1000, 1000 + zlib.crc32(text.encode()) % 50_000]


def response_ids(*, response: ModelResponse) -> list[int]:
    """The token ids of an answer, as each later prompt that holds it repeats them."""
    ids: list[int] = []
    for part in response.parts:
        if isinstance(part, ToolCallPart):
            ids += part_token(kind=part.tool_name, text=part.args_as_json_str())
        elif isinstance(part, TextPart):
            ids += part_token(kind="text", text=part.content)
    return ids


def prompt_ids(*, messages: list[ModelMessage]) -> list[int]:
    """The token ids of a prompt: each message's parts in order."""
    ids: list[int] = []
    for message in messages:
        if isinstance(message, ModelResponse):
            ids += response_ids(response=message)
        elif isinstance(message, ModelRequest):
            for part in message.parts:
                ids += part_token(kind=part.part_kind, text=str(getattr(part, "content", "")))
    return ids


def with_token_ids(*, model: FunctionModel) -> FunctionModel:
    """``model``, with token ids and logprobs on each answer, as vLLM returns them."""
    answer = model.function
    if answer is None:
        raise ValueError("the scripted model has no plain function")

    def answer_with_ids(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        response = answer(messages, info)
        if not isinstance(response, ModelResponse):
            raise TypeError("the scripted model answered asynchronously")
        token_ids = response_ids(response=response)
        response.provider_details = {
            PROMPT_TOKEN_IDS_DETAIL: prompt_ids(messages=messages),
            TOKEN_IDS_DETAIL: token_ids,
            TOKEN_LOGPROBS_DETAIL: [SAMPLED_LOGPROB] * len(token_ids),
        }
        return response

    return FunctionModel(answer_with_ids, stream_function=model.stream_function)


def scripted_models_with_token_ids(
    *, turns: Sequence[ScriptedTurn], when_exhausted: Sequence[ScriptedTurn] | None
) -> FunctionModel:
    """``build_scripted_model``, with token ids on each answer."""
    return with_token_ids(model=build_scripted_model(turns=turns, when_exhausted=when_exhausted))


def player_script(*, seed: int, game: int, player: str, rounds: int) -> list[ScriptedTurn]:
    """A player that reads, then in each round makes 0 to 2 random moves and ends the round."""
    choices = random.Random(f"{seed}-{game}-{player}")
    turns: list[ScriptedTurn] = [ToolTurn(tool_name="read_notifications", args={})]
    for _ in range(rounds):
        directions = [choices.choice(DIRECTIONS) for _ in range(choices.randint(0, 2))]
        if directions:
            turns.append(
                ToolTurn(tool_name="move", args={"directions": directions, "reasoning": "Try."})
            )
        turns.append(ToolTurn(tool_name="end_round", args={"reasoning": "Done."}))
        turns.append(ToolTurn(tool_name="read_notifications", args={"wait_for": "next_round"}))
    return turns


def self_hosted_scenario(
    *, config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> SimulationScenario:
    """The scenario of a seed config, whose agents run under ``self-hosted``.

    The test harness builds each agent under ``anthropic``. Under ``self-hosted`` the runner
    sends each request whole and records the token ids that the answer carries.
    """
    config: dict[str, Any] = json.loads(config_path.read_text())
    scenario_cls = get_scenario_class(name=SCENARIO)
    prepared = scenario_cls.prepare_config(config=dict(config))
    scenario = scenario_cls.create_from_config(config=dict(prepared))
    agents = scenario.get_agents

    def self_hosted_agents(default_model: str, default_provider: str) -> list[AgentConfig]:
        _ = default_provider
        return agents(default_model=default_model, default_provider=Provider.SELF_HOSTED)

    monkeypatch.setattr(scenario, "get_agents", self_hosted_agents)
    return scenario


class ServedModels(Protocol):
    """A fake policy server: the models that it can play."""

    def serves(self, *, model: str) -> bool:
        """Whether the server plays ``model``."""
        ...


class ScriptedGameLauncher:
    """Plays each game in this process with scripted players, and checks that the policy server
    serves the game's model from its start to its end.

    ``interrupt`` sees each game once the game has its run id and labels. When it returns True,
    it has cancelled the task that runs the loop, as ``asyncio.run`` does on Ctrl-C, and the
    game waits for that cancellation without playing. ``models`` holds the model of each game
    in ``played``, in the same order.
    """

    def __init__(
        self,
        *,
        settings: LoopSettings,
        server: ServedModels,
        monkeypatch: pytest.MonkeyPatch,
        interrupt: Callable[[GameSpec], bool],
    ) -> None:
        self._settings = settings
        self._server = server
        self._monkeypatch = monkeypatch
        self._interrupt = interrupt
        self.played: list[Game] = []
        self.models: list[str] = []
        monkeypatch.setattr(
            simulation_harness, "build_scripted_model", scripted_models_with_token_ids
        )

    async def play(self, *, spec: GameSpec) -> Game:
        """Play one scripted game and file its event log where ``glossogen run`` would."""
        self._check_served(model=spec.model)
        run_id = f"{SCENARIO}/{len(list(self._settings.runs_dir.glob(f'{SCENARIO}/*'))) + 1}"
        spec.log_path.write_text(f"new_run_id={run_id}\n")
        run_dir = self._settings.runs_dir / run_id
        run_dir.mkdir(parents=True)
        write_labels(run_dir=run_dir, labels=spec.labels)
        if self._interrupt(spec):
            await asyncio.Event().wait()
        scenario = self_hosted_scenario(config_path=spec.config, monkeypatch=self._monkeypatch)
        rounds = scenario.get_knobs().round_count
        scripts = {
            seat: player_script(seed=spec.seed, game=spec.game, player=seat, rounds=rounds)
            for seat in ("player_a", "player_b")
        }
        result = await run_simulation(
            scenario=scenario,
            scripts=scripts,
            tmp_path=run_dir,
            monkeypatch=self._monkeypatch,
            phase_timed_out=never_times_out,
        )
        assert_no_agent_crashed(result=result)
        result.log_path.rename(event_log_path(run_dir=run_dir, scenario_name=SCENARIO))
        self._check_served(model=spec.model)
        game = Game(
            seed=spec.seed, game=spec.game, adapter=spec.adapter, run_id=run_id, returncode=0
        )
        self.played.append(game)
        self.models.append(spec.model)
        return game

    def _check_served(self, *, model: str) -> None:
        """Fail the game when the policy server does not serve its model."""
        if not self._server.serves(model=model):
            raise AssertionError(f"the policy server does not serve {model}")


SPINDLE_MODEL = "zai-org/GLM-5.3-Flash"
TRAINER_LOGPROB = -0.47
"""The logprob that the fake Tinker trainer gives every target token in its forward pass."""
GRAD_NORM = 0.5


class Done[T]:
    """A Tinker future that has finished with ``value``."""

    def __init__(self, *, value: T) -> None:
        self._value = value

    def __await__(self) -> Generator[Any, None, T]:
        async def result() -> T:
            return self._value

        return result().__await__()


class TinkerCall(NamedTuple):
    """One call that the fake Spindle server received: the call, and the training run and the
    values that it named."""

    name: str
    detail: str


def trainer_output(*, data: list[types.Datum]) -> Done[types.ForwardBackwardOutput]:
    """A trainer's output that gives every target token of the datums TRAINER_LOGPROB."""
    outputs = [
        {
            "logprobs": types.TensorData(
                data=[TRAINER_LOGPROB] * datum.model_input.length,
                dtype="float32",
                shape=[datum.model_input.length],
            )
        }
        for datum in data
    ]
    return Done(
        value=types.ForwardBackwardOutput(
            loss_fn_output_type="ArrayRecord", loss_fn_outputs=outputs, metrics={}
        )
    )


class FakeTinkerTraining:
    """One training client of the fake Spindle server, for the training run ``run``."""

    def __init__(self, *, service: FakeTinkerService, run: str) -> None:
        self._service = service
        self._run = run

    def forward(
        self, *, data: list[types.Datum], loss_fn: str
    ) -> Done[types.ForwardBackwardOutput]:
        """Give every target token TRAINER_LOGPROB."""
        self._service.record(name="forward", detail=f"{self._run} {len(data)} {loss_fn}")
        return trainer_output(data=data)

    def forward_backward(
        self, *, data: list[types.Datum], loss_fn: str
    ) -> Done[types.ForwardBackwardOutput]:
        """Give every target token TRAINER_LOGPROB, and keep the datums."""
        self._service.record(name="forward_backward", detail=f"{self._run} {len(data)} {loss_fn}")
        self._service.sent.extend(data)
        return trainer_output(data=data)

    def optim_step(self, *, optim_params: types.AdamParams) -> Done[types.OptimStepResponse]:
        """Report GRAD_NORM."""
        detail = (
            f"{self._run} {optim_params.learning_rate} {optim_params.grad_clip_norm} "
            f"{optim_params.beta1} {optim_params.beta2} {optim_params.eps}"
        )
        self._service.record(name="optim_step", detail=detail)
        return Done(value=types.OptimStepResponse(metrics={"grad_norm:mean": GRAD_NORM}))

    def save_weights_for_sampler(self, *, name: str) -> Done[types.SaveWeightsForSamplerResponse]:
        """Save made-up sampler weights, which the fake sampler then serves."""
        path = f"tinker://{self._run}/sampler_weights/{name}"
        self._service.record(name="save_weights_for_sampler", detail=path)
        self._service.sampler_paths.add(path)
        return Done(value=types.SaveWeightsForSamplerResponse(path=path))

    def save_state(self, *, name: str) -> Done[types.SaveWeightsResponse]:
        """Save a made-up state, from which a later client can start."""
        path = f"tinker://{self._run}/weights/{name}"
        self._service.record(name="save_state", detail=path)
        self._service.states.add(path)
        return Done(value=types.SaveWeightsResponse(path=path))


class FakeTinkerService:
    """A Spindle server's Tinker API and its sampler, on CPU.

    Each training client is a new training run, ``run<n>``. A client made from a saved state has
    to name a state that a client saved. The sampler serves ``model`` and each saved sampler path.
    """

    def __init__(self, *, model: str) -> None:
        self.model = model
        self.calls: list[TinkerCall] = []
        self.sent: list[types.Datum] = []
        self.sampler_paths: set[str] = set()
        self.states: set[str] = set()
        self.closed: list[str] = []
        self._runs = 0

    def record(self, *, name: str, detail: str) -> None:
        """Note one call."""
        self.calls.append(TinkerCall(name=name, detail=detail))

    def _training(self) -> Done[FakeTinkerTraining]:
        """A new training run's client."""
        run = f"run{self._runs}"
        self._runs += 1
        return Done(value=FakeTinkerTraining(service=self, run=run))

    async def get_server_capabilities_async(self) -> types.GetServerCapabilitiesResponse:
        """The server serves ``model``."""
        return types.GetServerCapabilitiesResponse(
            supported_models=[types.SupportedModel(model_name=self.model)]
        )

    def create_lora_training_client(
        self, *, base_model: str, rank: int, train_unembed: bool
    ) -> Done[FakeTinkerTraining]:
        """A client with a new adapter."""
        self.record(
            name="create_lora_training_client", detail=f"{base_model} {rank} {train_unembed}"
        )
        return self._training()

    def create_training_client_from_state(self, *, path: str) -> Done[FakeTinkerTraining]:
        """A client with a saved adapter and an empty optimizer."""
        self._check_state(path=path)
        self.record(name="create_training_client_from_state", detail=path)
        return self._training()

    def create_training_client_from_state_with_optimizer(
        self, *, path: str
    ) -> Done[FakeTinkerTraining]:
        """A client with a saved adapter and its optimizer state."""
        self._check_state(path=path)
        self.record(name="create_training_client_from_state_with_optimizer", detail=path)
        return self._training()

    def close(self, *, status: str) -> Done[None]:
        """End the session."""
        self.closed.append(status)
        return Done(value=None)

    def serves(self, *, model: str) -> bool:
        """Whether the fake sampler plays ``model``."""
        return model == self.model or model in self.sampler_paths

    def _check_state(self, *, path: str) -> None:
        """Refuse a state that no client saved."""
        if path not in self.states:
            raise AssertionError(f"no client saved the state {path}")
