"""The services that the loop calls, and where a training run keeps its local files.

``Backend`` is the loop's view of the side that serves and trains the policy: the server that the
games play on, the model name of each adapter, the trainer, and the run's settings. Two backends
implement it: ``ModalBackend`` (modal_backend.py), the app in grpo_app.py, and ``SpindleBackend``
(spindle_backend.py), a Spindle server. ``GameLauncher`` plays one game. The loop reaches both
through a ``Loop``. ``GlossogenRunLauncher`` runs ``glossogen run``; the loop's tests replace the
launcher and the backend's servers with fakes.
"""

import asyncio
import contextlib
import json
import os
import re
from pathlib import Path
from typing import NamedTuple, Protocol

from grpo_records import StepMetrics, TrainingSequence
from partner import Partner

from glossogen.llm.provider import LLMProvider
from glossogen.model_catalog.provider_catalog import SELF_HOSTED_BASE_URLS_VAR
from glossogen.run_storage.run_labels_file import RUN_LABELS_FILENAME

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
SCENARIO = "signal_game"
MAX_AGENT_TURNS = 400
RUN_ID_WAIT_SECONDS = 300
NEW_RUN_ID = re.compile(r"new_run_id=(\S+)")


class LoopSettings(NamedTuple):
    """Where a training run lives: its name, and its local folders."""

    run_name: str
    runs_dir: Path
    records_dir: Path
    game_config: Path
    concurrency: int


class PolicyServer(NamedTuple):
    """Where the games reach the policy: the ``/v1`` URL of an OpenAI-style chat server, and the
    environment variables that a game needs on top of this process's own."""

    url: str
    environment: dict[str, str]


class GameSpec(NamedTuple):
    """One game to play: its set, its seed, its number within the seed, and the adapter that
    plays it.

    ``model`` is the name under which the policy server plays that adapter. ``config`` is the
    seed's game config, ``labels`` the run's labels, ``log_path`` the file that takes the
    terminal output of ``glossogen run``, ``urls`` the self-hosted models'
    ``SELF_HOSTED_BASE_URLS``, and ``environment`` the policy server's environment variables.
    """

    game_set: str
    seed: int
    game: int
    adapter: int
    model: str
    config: Path
    labels: list[str]
    log_path: Path
    urls: dict[str, str]
    environment: dict[str, str]


class Game(NamedTuple):
    """One game that the loop launched: its seed, its number, the adapter that played it, its run
    id and the exit code of ``glossogen run``."""

    seed: int
    game: int
    adapter: int
    run_id: str
    returncode: int


class StartFrom(NamedTuple):
    """The adapter that ``init`` copies into step 0: adapter ``step`` of the run ``run``, with
    its optimizer state when ``optimizer`` is ``copy`` and an empty one when it is ``fresh``."""

    run: str
    step: int
    optimizer: str


class TrainedStep(NamedTuple):
    """What a training step gave: the trainer's metrics, and the address of the adapter that it
    saved, from which the policy server plays it."""

    metrics: StepMetrics
    adapter: str


class Backend(Protocol):
    """The server that plays the policy and the trainer that trains it, as the loop calls them."""

    async def start(self) -> None:
        """Connect to the backend, and check that it serves the run's model."""
        ...

    async def stop(self, *, failed: bool) -> None:
        """Release what ``start`` opened; ``failed`` says whether the command ended in an
        error."""
        ...

    async def initialize(self, *, partner: Partner | None, start_from: StartFrom | None) -> str:
        """Create the training run and save adapter 0, a copy of ``start_from`` or the untrained
        adapter; return adapter 0's address. The run's settings hold ``partner``."""
        ...

    async def policy_server(self) -> PolicyServer:
        """The server that the games play on."""
        ...

    async def policy_model(self, *, step: int) -> str:
        """The model name under which the policy server plays adapter ``step``."""
        ...

    async def load_adapter(self, *, step: int, keep: list[int], partner: Partner | None) -> None:
        """Make adapter ``step``, and the partner's adapter if it has one, playable on the policy
        server; let go of each adapter that is neither in ``keep`` nor the partner's."""
        ...

    async def train_step(
        self, *, step: int, sequences: list[TrainingSequence], run_ids: list[str]
    ) -> TrainedStep:
        """Train adapter ``step - 1`` on the sequences of the games ``run_ids``; save adapter
        ``step``. A step whose adapter is saved from the same games returns its saved metrics."""
        ...

    async def run_partner(self) -> Partner | None:
        """The frozen partner that ``init`` saved in the run's settings."""
        ...


class GameLauncher(Protocol):
    """Plays one game."""

    async def play(self, *, spec: GameSpec) -> Game:
        """Play the game that ``spec`` describes and label its run."""
        ...


class Loop(NamedTuple):
    """A training run's settings and the services that its loop calls. ``read_judge`` reads
    each finished game for the rounds in which one player read the other's code (read_judge.py),
    and is None when no judge reads the games."""

    settings: LoopSettings
    backend: Backend
    launcher: GameLauncher
    read_judge: LLMProvider | None


def run_folder(*, settings: LoopSettings) -> Path:
    """The local folder of the training run's configs, game logs and records."""
    return settings.records_dir / settings.run_name


def game_environment(*, urls: dict[str, str], environment: dict[str, str]) -> dict[str, str]:
    """This process's environment for a game, with each self-hosted model served at its URL and
    the policy server's own variables."""
    values = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    values.update(environment)
    values[SELF_HOSTED_BASE_URLS_VAR] = json.dumps(urls)
    return values


def logged_run_id(*, log_path: Path) -> str | None:
    """The run id that ``glossogen run`` printed into its log, or None before it has."""
    match = NEW_RUN_ID.search(log_path.read_text(errors="replace"))
    if match is None:
        return None
    return match.group(1)


async def wait_for_run_id(*, log_path: Path, process: asyncio.subprocess.Process) -> str:
    """The run id that ``glossogen run`` prints once it has created the run directory."""
    for _ in range(RUN_ID_WAIT_SECONDS):
        run_id = logged_run_id(log_path=log_path)
        if run_id is not None:
            return run_id
        if process.returncode is not None:
            raise RuntimeError(f"{log_path.name}: exited {process.returncode} before a run id")
        await asyncio.sleep(1)
    raise RuntimeError(f"{log_path.name}: no run id after {RUN_ID_WAIT_SECONDS}s")


def write_labels(*, run_dir: Path, labels: list[str]) -> None:
    """Write a new run's labels."""
    (run_dir / RUN_LABELS_FILENAME).write_text(json.dumps(labels) + "\n")


class GlossogenRunLauncher:
    """Plays a game with ``glossogen run`` in a subprocess, as the policy's model name."""

    def __init__(self, *, settings: LoopSettings) -> None:
        self._settings = settings

    async def play(self, *, spec: GameSpec) -> Game:
        """Run the game, label its run once it has a run id, and wait for it to end.

        A cancelled game stops its ``glossogen run``.
        """
        command = [
            "uv", "run", "--no-sync", "python", "-m", "glossogen", "run", SCENARIO,
            "--model", spec.model, "--provider", "self-hosted",
            "--runs-dir", str(self._settings.runs_dir),
            "--max-agent-turns", str(MAX_AGENT_TURNS), "--config", str(spec.config),
        ]  # fmt: skip
        with spec.log_path.open("w") as log_file:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=REPO_ROOT,
                stdout=log_file,
                stderr=asyncio.subprocess.STDOUT,
                env=game_environment(urls=spec.urls, environment=spec.environment),
            )
            try:
                run_id = await wait_for_run_id(log_path=spec.log_path, process=process)
                write_labels(run_dir=self._settings.runs_dir / run_id, labels=spec.labels)
                returncode = await process.wait()
            finally:
                await stop_if_running(process=process)
        return Game(
            seed=spec.seed,
            game=spec.game,
            adapter=spec.adapter,
            run_id=run_id,
            returncode=returncode,
        )


async def stop_if_running(*, process: asyncio.subprocess.Process) -> None:
    """Terminate a ``glossogen run`` that is still running, and wait for it to exit."""
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        process.terminate()
    await process.wait()
