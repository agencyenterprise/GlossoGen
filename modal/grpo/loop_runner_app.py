"""Modal app that runs a ``grpo_loop.py`` command in a CPU container. Once started, the command
does not need the machine that started it.

``GRPO_LOOP_APP_NAME`` names the app. Set it in the shell that deploys the app and starts a
command. The app's volume has the same name and holds the loop's ``runs/``, ``records/`` and
``logs/``. The secret ``<GRPO_LOOP_APP_NAME>-keys`` holds the API keys that the command reads,
such as ``TINKER_API_KEY`` and the read judge's ``ANTHROPIC_API_KEY``.

The image holds this repository, without the paths in IGNORED, with its locked dependencies on
Python PYTHON. ``run_loop`` runs ``grpo_loop.py`` with the given arguments from the repository
root, writes its output to ``logs/<log name>.log`` on the volume, and commits the volume every
COMMIT_SECONDS and when the command exits. A call ends after TIMEOUT_SECONDS and nothing restarts
it. Start the same command again to resume from the loop's records. The image is built at deploy
time, so deploy again to run a later edit.

Deploy the app, then start a command. A started command runs on Modal until it exits, whatever
happens to the machine that started it:

    GRPO_LOOP_APP_NAME=<app name> uv run --no-sync modal deploy modal/grpo/loop_runner_app.py
    GRPO_LOOP_APP_NAME=<app name> uv run --no-sync python modal/grpo/loop_runner_app.py \\
        --log-name <name> --arguments "train --backend spindle ..."

With ``--after <call id>``, the started command first waits for that call and runs only if it
returned 0. The wait counts towards the call's TIMEOUT_SECONDS.

Pass ``--runs-dir /data/runs --records-dir /data/records`` in the arguments, and a game config by
its path in the repository. Copy the results with ``modal volume get <app name> runs ...``.
"""

import argparse
import os
import shlex
import subprocess
import threading
import time
from pathlib import Path
from typing import TextIO

import modal

APP_NAME = os.environ["GRPO_LOOP_APP_NAME"]
# The container imports this file from /root, where parents[2] does not exist; only the local
# machine reads REPOSITORY, to copy the repository into the image.
REPOSITORY = Path(__file__).resolve().parent.parent.parent
REMOTE_REPOSITORY = "/repo"
DATA = Path("/data")
TIMEOUT_SECONDS = 24 * 60 * 60
COMMIT_SECONDS = 120
PYTHON = "3.14.10"
IGNORED = [
    ".git",
    ".venv",
    ".venv-*",
    "**/__pycache__",
    "**/.pytest_cache",
    "**/node_modules",
    "frontend",
    "runs",
    "site",
    "build",
    "dist",
    ".env",
    ".claude",
    ".python-versions",
]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("uv==0.13.9")
    .env({"UV_PYTHON_INSTALL_DIR": "/opt/uv-python", "GRPO_LOOP_APP_NAME": APP_NAME})
    .add_local_dir(REPOSITORY, REMOTE_REPOSITORY, copy=True, ignore=IGNORED)
    .run_commands(f"cd {REMOTE_REPOSITORY} && uv sync --frozen --group dev --python {PYTHON}")
)
volume = modal.Volume.from_name(APP_NAME, create_if_missing=True)
app = modal.App(APP_NAME)


def commit_until(*, done: threading.Event) -> None:
    """Commit the volume every COMMIT_SECONDS until ``done`` is set."""
    while not done.wait(timeout=COMMIT_SECONDS):
        volume.commit()


def earlier_exit_code(*, call_id: str, log: TextIO) -> int:
    """Wait for the call ``call_id`` to end and return the exit code that it returned."""
    log.write(f"waiting for call {call_id}\n")
    log.flush()
    code = modal.FunctionCall.from_id(call_id).get()
    log.write(f"call {call_id} returned {code}\n")
    log.flush()
    return code


def run_command(*, arguments: list[str], log: TextIO) -> int:
    """Run ``grpo_loop.py`` with ``arguments``, its output in ``log``; return its exit code."""
    command = ["uv", "run", "--no-sync", "python", "modal/grpo/grpo_loop.py", *arguments]
    began = time.monotonic()
    log.write(f"$ {shlex.join(command)}\n")
    log.flush()
    process = subprocess.Popen(
        command,
        cwd=REMOTE_REPOSITORY,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "VIRTUAL_ENV": ""},
    )
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end="", flush=True)
        log.write(line)
        log.flush()
    code = process.wait()
    log.write(f"exited {code} after {time.monotonic() - began:.0f}s\n")
    return code


@app.function(
    image=image,
    volumes={str(DATA): volume},
    secrets=[modal.Secret.from_name(f"{APP_NAME}-keys")],
    timeout=TIMEOUT_SECONDS,
    cpu=4.0,
    memory=8192,
)
def run_loop(arguments: list[str], log_name: str, after: str | None) -> int:
    """Run ``grpo_loop.py`` with ``arguments``, its output in ``logs/<log_name>.log``, and return
    its exit code. With ``after``, first wait for that call, and run nothing unless it returned 0.
    """
    log_path = DATA / "logs" / f"{log_name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    done = threading.Event()
    committer = threading.Thread(target=commit_until, kwargs={"done": done}, daemon=True)
    committer.start()
    with log_path.open("a") as log:
        code = 0
        if after is not None:
            code = earlier_exit_code(call_id=after, log=log)
        if code == 0:
            code = run_command(arguments=arguments, log=log)
        else:
            log.write(f"not run: call {after} returned {code}\n")
    done.set()
    volume.commit()
    return code


def start(*, arguments: str, log_name: str, after: str | None) -> None:
    """Spawn one ``grpo_loop.py`` command on the deployed app and print the call's id."""
    run = modal.Function.from_name(APP_NAME, "run_loop")
    call = run.spawn(arguments=shlex.split(arguments), log_name=log_name, after=after)
    print(f"started {call.object_id}; its output goes to logs/{log_name}.log on the volume")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start a grpo_loop.py command on Modal.")
    parser.add_argument("--log-name", required=True, help="the log's name on the volume")
    parser.add_argument("--arguments", required=True, help="the grpo_loop.py arguments")
    parser.add_argument("--after", help="the id of a call to wait for; run only if it returned 0")
    parsed = parser.parse_args()
    start(arguments=parsed.arguments, log_name=parsed.log_name, after=parsed.after)
