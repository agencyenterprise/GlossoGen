"""What the spindle backend keeps about a training run, in the run's folder of the records dir.

The modal backend keeps a run's settings and adapters on the app's volume. The spindle backend
keeps the same records under ``<records dir>/<run>/``:

- ``settings.json``: the Spindle model and the training settings of the run, its frozen partner,
  and the adapter that ``init`` started from;
- ``adapters/step_<k>/checkpoint.json``: adapter k's ``tinker://`` sampler path, which the games
  name as their model, and its training state path, from which a later step goes on training;
- ``adapters/step_<k>/metrics.json`` and ``games.json``: the metrics of the step that saved
  adapter k, and the games it trained on, as trained_adapters.py writes and reads them;
- ``adapters/step_<k>/spindle_step.json``: what the server returned for that step.
"""

import json
from pathlib import Path
from typing import NamedTuple

from grpo_records import StepMetrics
from loop_services import StartFrom
from partner import Partner
from pydantic import BaseModel, ConfigDict
from spindle_batch import LogprobMatch
from trained_adapters import METRICS_FILE

SETTINGS_FILE = "settings.json"
CHECKPOINT_FILE = "checkpoint.json"
SERVER_STEP_FILE = "spindle_step.json"


class SpindleSettings(NamedTuple):
    """The training settings of a spindle run, fixed for the whole run.

    ``lora_rank`` cannot exceed the highest rank of the Spindle config that serves the model.
    ``datums_per_call`` is how many datums go to the trainer in one ``forward_backward`` call.
    The optimizer is Tinker's Adam with spindle_backend.py's beta1, beta2 and eps, and no
    weight decay.
    """

    lora_rank: int
    learning_rate: float
    max_grad_norm: float
    datums_per_call: int


class StartedFrom(BaseModel):
    """The adapter that ``init`` copied into step 0, as ``settings.json`` records it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run: str
    step: int
    optimizer: str


class SpindleRunSettings(BaseModel):
    """A spindle run's ``settings.json``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    lora_rank: int
    learning_rate: float
    max_grad_norm: float
    datums_per_call: int
    partner: Partner | None
    start_from: StartedFrom | None

    def training(self) -> SpindleSettings:
        """The run's training settings."""
        return SpindleSettings(
            lora_rank=self.lora_rank,
            learning_rate=self.learning_rate,
            max_grad_norm=self.max_grad_norm,
            datums_per_call=self.datums_per_call,
        )


class ServerStepRecord(NamedTuple):
    """What the server returned for one step: the metrics of each ``forward_backward`` call and
    of the optimizer step, the trainer's logprobs against the sampler's, and how many datums and
    datum tokens the step sent."""

    forward_backward_metrics: list[dict[str, float]]
    optim_step_metrics: dict[str, float]
    logprob_match: LogprobMatch
    datums: int
    datum_tokens: int


class SpindleCheckpoint(NamedTuple):
    """Where Tinker saved an adapter: the sampler weights that the games play, and the training
    state, with the optimizer's, that the next step loads."""

    sampler_path: str
    state_path: str


def settings_path(*, run_dir: Path) -> Path:
    """The run's ``settings.json``."""
    return run_dir / SETTINGS_FILE


def run_settings(
    *,
    model: str,
    settings: SpindleSettings,
    partner: Partner | None,
    start_from: StartFrom | None,
) -> SpindleRunSettings:
    """The ``settings.json`` of a new run."""
    origin: StartedFrom | None = None
    if start_from is not None:
        origin = StartedFrom(
            run=start_from.run, step=start_from.step, optimizer=start_from.optimizer
        )
    return SpindleRunSettings(
        model=model,
        lora_rank=settings.lora_rank,
        learning_rate=settings.learning_rate,
        max_grad_norm=settings.max_grad_norm,
        datums_per_call=settings.datums_per_call,
        partner=partner,
        start_from=origin,
    )


def write_run_settings(*, run_dir: Path, settings: SpindleRunSettings) -> None:
    """Write the run's ``settings.json``."""
    run_dir.mkdir(parents=True, exist_ok=True)
    settings_path(run_dir=run_dir).write_text(settings.model_dump_json(indent=1) + "\n")


def read_run_settings(*, run_dir: Path) -> SpindleRunSettings:
    """The run's ``settings.json``; raises when ``init`` has not created the run."""
    path = settings_path(run_dir=run_dir)
    if not path.exists():
        raise ValueError(f"{path} does not exist; run init with --backend spindle first")
    return SpindleRunSettings.model_validate_json(path.read_text())


def adapter_dir(*, run_dir: Path, step: int) -> Path:
    """The folder of adapter ``step``'s records."""
    return run_dir / "adapters" / f"step_{step}"


def write_checkpoint(*, directory: Path, checkpoint: SpindleCheckpoint) -> None:
    """Write an adapter's ``checkpoint.json``."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / CHECKPOINT_FILE).write_text(json.dumps(checkpoint._asdict(), indent=1) + "\n")


def read_checkpoint(*, directory: Path) -> SpindleCheckpoint:
    """An adapter's ``checkpoint.json``; raises when the adapter was never saved."""
    path = directory / CHECKPOINT_FILE
    if not path.exists():
        raise ValueError(f"{path} does not exist; that adapter was never saved")
    return SpindleCheckpoint(**json.loads(path.read_text()))


def write_step_records(
    *, directory: Path, metrics: StepMetrics, server_step: ServerStepRecord
) -> None:
    """Write the metrics of the step that saved the adapter in ``directory``, and what the
    server returned for it."""
    (directory / METRICS_FILE).write_text(json.dumps(metrics._asdict()) + "\n")
    record = {**server_step._asdict(), "logprob_match": server_step.logprob_match._asdict()}
    (directory / SERVER_STEP_FILE).write_text(json.dumps(record, indent=1) + "\n")
