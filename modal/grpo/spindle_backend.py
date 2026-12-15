"""The ``spindle`` backend: a Spindle server, which trains a LoRA adapter through the Tinker API
and plays it with its SGLang sampler.

Spindle is Modal's open-source server for the Tinker training API. Its sampler answers
OpenAI-style chat requests at ``<server>/oai/api/v1``. It plays the base model under the
model's name, and a saved adapter under the adapter's ``tinker://<run>/sampler_weights/<name>``
path. The games reach it through GlossoGen's self-hosted provider, with the server's API key as
``SELF_HOSTED_API_KEY``. The sampler loads an adapter on the first request that names it, so
``load_adapter`` only checks that the adapter was saved.

``init`` creates a LoRA training client, from scratch or from another run's saved state, and
saves its state and sampler weights as adapter 0. A training step first runs a forward pass on
the batch as Tinker data, saves each answer token's trainer and sampler logprobs as
``token_logprobs.npz`` in the new adapter's folder, and stops when the two differ by more than
spindle_batch.py allows. It then sends the batch with each ratio capped, with the
``importance_sampling`` loss, takes one optimizer step, and saves the new adapter's sampler
weights and state. spindle_records.py keeps each adapter's paths and the
run's settings in the run's folder of the records dir. A loop that starts after a stop loads the
training client from the state of the newest adapter, with its optimizer state. A step whose
adapter is saved from the same games returns the saved metrics (trained_adapters.py), as the
modal trainer does.

Deploying and stopping the Spindle server itself is outside the loop: ``start`` checks that the
server serves the model, and ``stop`` ends the Tinker session.
"""

import time
from collections.abc import Awaitable
from pathlib import Path
from typing import NamedTuple, Protocol

from grpo_records import TrainingSequence
from loop_services import PolicyServer, StartFrom, TrainedStep
from partner import Partner
from spindle_batch import (
    LOSS,
    LogprobMatch,
    StepDatums,
    capped_datums,
    check_logprob_match,
    chunks,
    logprob_match,
    step_datums,
    step_metrics,
    write_token_logprobs,
)
from spindle_records import (
    ServerStepRecord,
    SpindleCheckpoint,
    SpindleSettings,
    adapter_dir,
    read_checkpoint,
    read_run_settings,
    run_settings,
    settings_path,
    write_checkpoint,
    write_run_settings,
    write_step_records,
)
from tinker import types
from trained_adapters import record_trained_games, saved_step

from glossogen.model_catalog.provider_catalog import SELF_HOSTED_API_KEY_VAR

OPENAI_ROUTE = "/oai/api/v1"
GRAD_NORM_METRIC = "grad_norm:mean"
ADAM_BETA1 = 0.9
ADAM_BETA2 = 0.999
ADAM_EPS = 1e-8
"""torch.optim.AdamW's defaults, which the modal backend's trainer uses (grpo_training.py), so
both backends run the same optimizer. Tinker's own defaults differ (beta2 0.95, eps 1e-12)."""

SETTINGS = SpindleSettings(lora_rank=16, learning_rate=1e-4, max_grad_norm=1.0, datums_per_call=8)
"""The settings that ``init`` gives a new run. A run keeps the settings in its
``settings.json``."""


class SpindleConnection(NamedTuple):
    """A Spindle server: its base URL, the base model that the run trains, and its API key."""

    url: str
    model: str
    api_key: str


TOKEN_LOGPROBS_FILE = "token_logprobs.npz"


class TinkerTraining(Protocol):
    """The part of Tinker's ``TrainingClient`` that the backend calls."""

    def forward(
        self, *, data: list[types.Datum], loss_fn: str
    ) -> Awaitable[types.ForwardBackwardOutput]:
        """Compute the datums' logprobs and loss without keeping a gradient."""
        ...

    def forward_backward(
        self, *, data: list[types.Datum], loss_fn: str
    ) -> Awaitable[types.ForwardBackwardOutput]:
        """Send datums; the gradient accumulates until the next optimizer step."""
        ...

    def optim_step(self, *, optim_params: types.AdamParams) -> Awaitable[types.OptimStepResponse]:
        """Take one optimizer step."""
        ...

    def save_weights_for_sampler(
        self, *, name: str
    ) -> Awaitable[types.SaveWeightsForSamplerResponse]:
        """Save the adapter for the sampler."""
        ...

    def save_state(self, *, name: str) -> Awaitable[types.SaveWeightsResponse]:
        """Save the adapter and the optimizer state."""
        ...


class TinkerService(Protocol):
    """The part of Tinker's ``ServiceClient`` that the backend calls."""

    async def get_server_capabilities_async(self) -> types.GetServerCapabilitiesResponse:
        """The models that the server serves."""
        ...

    def create_lora_training_client(
        self, *, base_model: str, rank: int, train_unembed: bool
    ) -> Awaitable[TinkerTraining]:
        """A training client with a new LoRA adapter."""
        ...

    def create_training_client_from_state(self, *, path: str) -> Awaitable[TinkerTraining]:
        """A training client with the adapter of a saved state and an empty optimizer."""
        ...

    def create_training_client_from_state_with_optimizer(
        self, *, path: str
    ) -> Awaitable[TinkerTraining]:
        """A training client with the adapter and the optimizer state of a saved state."""
        ...

    def close(self, *, status: str) -> Awaitable[None]:
        """End the session."""
        ...


class LoadedTraining(NamedTuple):
    """The training client that the backend holds, and the adapter that its weights are."""

    step: int
    client: TinkerTraining


class ServerStep(NamedTuple):
    """What the trainer returned for a step's batch: the metrics of the backward passes and of
    the optimizer step, and the logprobs of the forward pass before them, with their match
    against the sampler's."""

    forward_backward_metrics: list[dict[str, float]]
    optim_step_metrics: dict[str, float]
    trainer_logprobs: list[list[float]]
    match: LogprobMatch


def refuse_adapter_partner(*, partner: Partner | None) -> None:
    """Refuse a partner with an adapter: its model name is a modal app's adapter name."""
    if partner is not None and partner.adapter is not None:
        raise ValueError("a partner with an adapter plays only on the modal backend")


def grad_norm(*, metrics: dict[str, float]) -> float:
    """The gradient norm in the optimizer step's metrics."""
    if GRAD_NORM_METRIC not in metrics:
        raise ValueError(f"the optimizer step returned no {GRAD_NORM_METRIC}: {sorted(metrics)}")
    return metrics[GRAD_NORM_METRIC]


async def trainer_logprobs(
    *, training: TinkerTraining, sent: StepDatums, settings: SpindleSettings
) -> list[list[float]]:
    """The trainer's logprobs of the datums' target tokens from a forward pass, in calls of
    ``datums_per_call``."""
    passes = [
        training.forward(data=chunk, loss_fn=LOSS)
        for chunk in chunks(datums=sent.datums, size=settings.datums_per_call)
    ]
    outputs = [await future for future in passes]
    return [record["logprobs"].tolist() for output in outputs for record in output.loss_fn_outputs]


async def run_server_step(
    *, training: TinkerTraining, sent: StepDatums, settings: SpindleSettings, directory: Path
) -> ServerStep:
    """Run a forward pass and save its logprobs in ``directory``; stop when they differ too much
    from the sampler's. Then send the datums with each ratio capped, in calls of
    ``datums_per_call``, take one optimizer step, and wait for all of them."""
    forwarded = await trainer_logprobs(training=training, sent=sent, settings=settings)
    write_token_logprobs(
        path=directory / TOKEN_LOGPROBS_FILE, sent=sent, trainer_logprobs=forwarded
    )
    match = logprob_match(sent=sent, trainer_logprobs=forwarded)
    print_match(match=match)
    check_logprob_match(match=match)
    capped = capped_datums(sent=sent, trainer_logprobs=forwarded)
    forward = [
        training.forward_backward(data=chunk, loss_fn=LOSS)
        for chunk in chunks(datums=capped.datums, size=settings.datums_per_call)
    ]
    optimizer = training.optim_step(
        optim_params=types.AdamParams(
            learning_rate=settings.learning_rate,
            beta1=ADAM_BETA1,
            beta2=ADAM_BETA2,
            eps=ADAM_EPS,
            weight_decay=0.0,
            grad_clip_norm=settings.max_grad_norm,
        )
    )
    outputs = [await future for future in forward]
    optimized = await optimizer
    if optimized.metrics is None:
        raise ValueError("the optimizer step returned no metrics")
    return ServerStep(
        forward_backward_metrics=[output.metrics for output in outputs],
        optim_step_metrics=optimized.metrics,
        trainer_logprobs=forwarded,
        match=match,
    )


def print_match(*, match: LogprobMatch) -> None:
    """Print how the forward pass's logprobs compare with the sampler's."""
    print(
        f"logprob match on {match.tokens} tokens: mean absolute difference "
        f"{match.mean_absolute_difference:.4f}, median {match.median_absolute_difference:.4f}, "
        f"99.9th percentile {match.p999_absolute_difference:.4f}, "
        f"largest {match.max_absolute_difference:.4f}, "
        f"mean trainer minus sampler {match.mean_trainer_minus_sampler:.4f}",
        flush=True,
    )


async def save_checkpoint(*, training: TinkerTraining, step: int) -> SpindleCheckpoint:
    """Save the training client's adapter for the sampler and its state, as adapter ``step``."""
    sampler = await training.save_weights_for_sampler(name=f"step_{step}")
    state = await training.save_state(name=f"step_{step}")
    return SpindleCheckpoint(sampler_path=sampler.path, state_path=state.path)


class SpindleBackend:
    """A Spindle server, for the training run whose records are in ``run_dir``."""

    def __init__(
        self, *, service: TinkerService, connection: SpindleConnection, run_dir: Path
    ) -> None:
        self._service = service
        self._connection = connection
        self._run_dir = run_dir
        self._training: LoadedTraining | None = None

    async def start(self) -> None:
        """Check that the server serves the model, and that a run that exists trains it."""
        capabilities = await self._service.get_server_capabilities_async()
        served = [model.model_name for model in capabilities.supported_models]
        if self._connection.model not in served:
            raise ValueError(f"the Spindle server serves {served}, not {self._connection.model}")
        if not settings_path(run_dir=self._run_dir).exists():
            return
        trained = read_run_settings(run_dir=self._run_dir).model
        if trained != self._connection.model:
            raise ValueError(f"{self._run_dir.name} trains {trained}, not {self._connection.model}")

    async def stop(self, *, failed: bool) -> None:
        """End the Tinker session, as errored when the command failed."""
        status = "success"
        if failed:
            status = "errored"
        await self._service.close(status=status)

    async def initialize(self, *, partner: Partner | None, start_from: StartFrom | None) -> str:
        """Save adapter 0 and the run's settings; refuse a run that exists."""
        if settings_path(run_dir=self._run_dir).exists():
            raise ValueError(f"run {self._run_dir.name} already exists in {self._run_dir}")
        refuse_adapter_partner(partner=partner)
        training = await self._new_training(start_from=start_from)
        checkpoint = await save_checkpoint(training=training, step=0)
        write_checkpoint(
            directory=adapter_dir(run_dir=self._run_dir, step=0), checkpoint=checkpoint
        )
        write_run_settings(
            run_dir=self._run_dir,
            settings=run_settings(
                model=self._connection.model,
                settings=SETTINGS,
                partner=partner,
                start_from=start_from,
            ),
        )
        self._training = LoadedTraining(step=0, client=training)
        return checkpoint.sampler_path

    async def _new_training(self, *, start_from: StartFrom | None) -> TinkerTraining:
        """A training client with a new adapter, or with the adapter of ``start_from``."""
        if start_from is None:
            return await self._service.create_lora_training_client(
                base_model=self._connection.model, rank=SETTINGS.lora_rank, train_unembed=True
            )
        origin_dir = self._run_dir.parent / start_from.run
        origin_model = read_run_settings(run_dir=origin_dir).model
        if origin_model != self._connection.model:
            raise ValueError(f"run {start_from.run} trains {origin_model}, not this run's model")
        state = read_checkpoint(
            directory=adapter_dir(run_dir=origin_dir, step=start_from.step)
        ).state_path
        if start_from.optimizer == "copy":
            return await self._service.create_training_client_from_state_with_optimizer(path=state)
        return await self._service.create_training_client_from_state(path=state)

    async def policy_server(self) -> PolicyServer:
        """The server's OpenAI route, and its API key as the self-hosted provider's key."""
        return PolicyServer(
            url=self._connection.url.rstrip("/") + OPENAI_ROUTE,
            environment={SELF_HOSTED_API_KEY_VAR: self._connection.api_key},
        )

    async def policy_model(self, *, step: int) -> str:
        """Adapter ``step``'s ``tinker://`` sampler path."""
        return self._checkpoint(step=step).sampler_path

    async def load_adapter(self, *, step: int, keep: list[int], partner: Partner | None) -> None:
        """Check that adapter ``step`` was saved. The sampler loads it on its first request and
        keeps the adapters itself, so ``keep`` changes nothing."""
        _ = keep
        refuse_adapter_partner(partner=partner)
        print(f"adapter {step}: {self._checkpoint(step=step).sampler_path}", flush=True)

    async def train_step(
        self, *, step: int, sequences: list[TrainingSequence], run_ids: list[str]
    ) -> TrainedStep:
        """One step from adapter ``step - 1``, saved as adapter ``step``; or the saved metrics of
        a step that trained on the same games."""
        directory = adapter_dir(run_dir=self._run_dir, step=step)
        saved = saved_step(directory=directory, run_ids=run_ids)
        if saved is not None:
            print(f"step {step}: adapter saved earlier from these games", flush=True)
            return TrainedStep(
                metrics=saved, adapter=read_checkpoint(directory=directory).sampler_path
            )
        began = time.monotonic()
        settings = read_run_settings(run_dir=self._run_dir).training()
        training = await self._training_at(step=step - 1)
        sent = step_datums(sequences=sequences)
        server_step = await run_server_step(
            training=training, sent=sent, settings=settings, directory=directory
        )
        checkpoint = await save_checkpoint(training=training, step=step)
        self._training = LoadedTraining(step=step, client=training)
        metrics = step_metrics(
            sequences=sequences,
            sent=sent,
            trainer_logprobs=server_step.trainer_logprobs,
            grad_norm=grad_norm(metrics=server_step.optim_step_metrics),
            seconds=time.monotonic() - began,
        )
        match = server_step.match
        write_checkpoint(directory=directory, checkpoint=checkpoint)
        write_step_records(
            directory=directory,
            metrics=metrics,
            server_step=ServerStepRecord(
                forward_backward_metrics=server_step.forward_backward_metrics,
                optim_step_metrics=server_step.optim_step_metrics,
                logprob_match=match,
                datums=len(sent.datums),
                datum_tokens=sum(len(sequence.input_ids) - 1 for sequence in sent.sequences),
            ),
        )
        record_trained_games(directory=directory, run_ids=run_ids)
        print(f"adapter {step}: {checkpoint.sampler_path}", flush=True)
        return TrainedStep(metrics=metrics, adapter=checkpoint.sampler_path)

    async def _training_at(self, *, step: int) -> TinkerTraining:
        """The training client at adapter ``step``: the one held, or one loaded from the
        adapter's saved state with its optimizer state."""
        if self._training is not None and self._training.step == step:
            return self._training.client
        state = self._checkpoint(step=step).state_path
        print(f"resuming from adapter {step}: {state}", flush=True)
        return await self._service.create_training_client_from_state_with_optimizer(path=state)

    async def run_partner(self) -> Partner | None:
        """The partner in the run's ``settings.json``."""
        return read_run_settings(run_dir=self._run_dir).partner

    def _checkpoint(self, *, step: int) -> SpindleCheckpoint:
        """Adapter ``step``'s saved paths."""
        return read_checkpoint(directory=adapter_dir(run_dir=self._run_dir, step=step))
