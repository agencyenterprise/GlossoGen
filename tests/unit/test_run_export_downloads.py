"""The export downloads, requested over HTTP from runs on disk.

The routers' own tests call the handlers with the selection resolver stubbed and
the run records built in memory. These go through the app instead, so the run is
resolved, read from its log and written into the archive by the code that serves
it. The run carries an event no class in this build declares, which every
download has to step over.
"""

import csv
import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import httpx
import orjson
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI

from glossogen.db.local_tenant import LOCAL_USER_ID
from glossogen.run_export import export_limits
from glossogen.run_storage.run_file_paths import debug_log_path, event_log_path
from tests.fakes.local_app import (
    GROUP_API,
    build_local_app,
    local_client,
    one_round_run_events,
    unreadable_record,
    write_event_log,
)

SCENARIO = "veyru"
RUN_DIR_NAME = "1770000100"
RUN_ID = f"{SCENARIO}/{RUN_DIR_NAME}"


@pytest.fixture(name="run_dir")
def run_dir_fixture(tmp_path: Path) -> Path:
    """One finished veyru run with a debug log, under ``tmp_path/runs``."""
    run_dir = write_event_log(
        runs_dir=tmp_path / "runs",
        scenario_name=SCENARIO,
        run_dir_name=RUN_DIR_NAME,
        events=one_round_run_events(
            scenario_name=SCENARIO, run_dir_name=RUN_DIR_NAME, finished=True
        ),
        extra_records=[(3, unreadable_record(event_id="u1", seconds=2))],
    )
    debug_log_path(run_dir=run_dir, scenario_name=SCENARIO).write_bytes(b"{}\n")
    return run_dir


@pytest.fixture(name="app")
def app_fixture(run_dir: Path) -> FastAPI:
    """An app serving the runs directory that holds ``run_dir``."""
    return build_local_app(runs_dir=run_dir.parent.parent)


@pytest.fixture(name="client")
def client_fixture(app: FastAPI) -> httpx.AsyncClient:
    """A client for ``app``."""
    return local_client(app=app)


async def finished_export(
    client: httpx.AsyncClient, app: FastAPI, path: str, body: dict[str, Any]
) -> dict[str, Any]:
    """Start an export at ``path``, wait for its build to end, and return the job's status.

    The test waits on the build's task rather than polling, so nothing depends on how
    long the build takes.
    """
    started = await client.post(path, json=body)
    assert started.status_code == 202, started.text
    job_id = started.json()["job_id"]
    job = app.state.export_jobs.job_for(
        job_id=job_id, group_id=app.state.local_group_id, user_id=LOCAL_USER_ID
    )
    await job.task
    polled = await client.get(f"{GROUP_API}/runs/export/jobs/{job_id}")
    assert polled.status_code == 200
    return polled.json()


async def exported_file(
    client: httpx.AsyncClient, app: FastAPI, path: str, body: dict[str, Any]
) -> httpx.Response:
    """Run an export job at ``path`` to the end and return the response carrying its file."""
    status = await finished_export(client=client, app=app, path=path, body=body)
    assert status["state"] == "ready", status
    return await client.get(f"{GROUP_API}/runs/export/jobs/{status['job_id']}/file")


def explicit_selection() -> dict[str, Any]:
    """A selection naming the one run by id."""
    return {"kind": "explicit", "run_ids": [RUN_ID]}


async def test_the_run_zip_holds_its_folder_and_each_agents_trajectory(
    client: httpx.AsyncClient, run_dir: Path
) -> None:
    async with client:
        response = await client.get(f"{GROUP_API}/runs/{RUN_ID}/export/zip")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert f'filename="{RUN_DIR_NAME}.zip"' in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        log_bytes = archive.read(f"{RUN_DIR_NAME}/{SCENARIO}.jsonl")
    assert log_bytes == event_log_path(run_dir=run_dir, scenario_name=SCENARIO).read_bytes()
    assert f"{RUN_DIR_NAME}/{SCENARIO}_debug.jsonl" not in names
    trajectories = [name for name in names if name.startswith(f"{RUN_DIR_NAME}/atif/")]
    assert len(trajectories) == 1
    assert "field_observer" in trajectories[0]


async def test_a_bundle_imports_into_another_server_as_the_same_run(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    async with client:
        exported = await client.get(f"{GROUP_API}/runs/{RUN_ID}/export/bundle")
    assert exported.status_code == 200
    with tarfile.open(fileobj=io.BytesIO(exported.content), mode="r:gz") as bundle:
        names = bundle.getnames()
    assert f"{SCENARIO}.jsonl" in names
    assert f"{SCENARIO}_debug.jsonl" not in names

    other_runs_dir = tmp_path / "other_runs"
    other_runs_dir.mkdir()
    async with local_client(app=build_local_app(runs_dir=other_runs_dir)) as other:
        imported = await other.post(
            f"{GROUP_API}/runs/import",
            files={"file": ("bundle.tar.gz", exported.content, "application/gzip")},
        )
        assert imported.status_code == 200
        detail = await other.get(f"{GROUP_API}/runs/{imported.json()['run_id']}")

    assert detail.status_code == 200
    assert [m["text"] for m in detail.json()["messages"]] == ["symptoms"]


def bundle_with_extra_files(bundle: bytes, extra_files: dict[str, bytes]) -> bytes:
    """Return ``bundle`` repacked with ``extra_files`` added at the given member names."""
    repacked = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as source,
        tarfile.open(fileobj=repacked, mode="w:gz") as target,
    ):
        for member in source.getmembers():
            target.addfile(tarinfo=member, fileobj=source.extractfile(member))
        for name, content in extra_files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            target.addfile(tarinfo=info, fileobj=io.BytesIO(content))
    return repacked.getvalue()


async def test_an_imported_bundle_cannot_plant_the_files_that_mark_a_run_as_live(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    # `stream.json` names the PID that stopping or deleting a run signals and the
    # host:port its event stream proxies to. A bundle that carries one would hand
    # whoever uploads it a SIGTERM to any PID the server can signal. The target
    # here is a child process of the test, so the test never signals itself.
    target = subprocess.Popen([sys.executable, "-c", "import signal; signal.pause()"])
    try:
        async with client:
            exported = await client.get(f"{GROUP_API}/runs/{RUN_ID}/export/bundle")
        planted = bundle_with_extra_files(
            bundle=exported.content,
            extra_files={
                "stream.json": orjson.dumps(
                    {"host": "127.0.0.1", "port": 9, "run_id": RUN_ID, "pid": target.pid}
                ),
                "eval_in_progress.json": orjson.dumps({"pid": target.pid}),
            },
        )

        other_runs_dir = tmp_path / "other_runs"
        other_runs_dir.mkdir()
        async with local_client(app=build_local_app(runs_dir=other_runs_dir)) as other:
            imported = await other.post(
                f"{GROUP_API}/runs/import",
                files={"file": ("bundle.tar.gz", planted, "application/gzip")},
            )
            assert imported.status_code == 200
            imported_run = imported.json()
            stopped = await other.post(f"{GROUP_API}/runs/{imported_run['run_id']}/stop")
            streamed = await other.get(f"{GROUP_API}/runs/{imported_run['run_id']}/events")

        assert stopped.status_code == 409
        assert streamed.status_code == 409
        assert target.poll() is None
        imported_dir = Path(imported_run["run_dir"])
        assert not (imported_dir / "stream.json").exists()
        assert not (imported_dir / "eval_in_progress.json").exists()
    finally:
        target.kill()
        target.wait()


async def test_an_imported_bundle_cannot_plant_stream_json_through_a_symlink(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    # A symlink member named `notes` pointing at `stream.json`, then a regular file
    # member named `notes`: neither name is excluded, and extraction writes the file
    # through the link, so `stream.json` lands in the run directory anyway.
    target = subprocess.Popen([sys.executable, "-c", "import signal; signal.pause()"])
    try:
        async with client:
            exported = await client.get(f"{GROUP_API}/runs/{RUN_ID}/export/bundle")
        manifest = orjson.dumps(
            {"host": "127.0.0.1", "port": 9, "run_id": RUN_ID, "pid": target.pid}
        )
        repacked = io.BytesIO()
        with (
            tarfile.open(fileobj=io.BytesIO(exported.content), mode="r:gz") as source,
            tarfile.open(fileobj=repacked, mode="w:gz") as planted,
        ):
            for member in source.getmembers():
                planted.addfile(tarinfo=member, fileobj=source.extractfile(member))
            link = tarfile.TarInfo(name="notes")
            link.type = tarfile.SYMTYPE
            link.linkname = "stream.json"
            planted.addfile(tarinfo=link)
            payload = tarfile.TarInfo(name="notes")
            payload.size = len(manifest)
            planted.addfile(tarinfo=payload, fileobj=io.BytesIO(manifest))

        other_runs_dir = tmp_path / "other_runs"
        other_runs_dir.mkdir()
        async with local_client(app=build_local_app(runs_dir=other_runs_dir)) as other:
            imported = await other.post(
                f"{GROUP_API}/runs/import",
                files={"file": ("bundle.tar.gz", repacked.getvalue(), "application/gzip")},
            )

        assert imported.status_code == 422
        assert target.poll() is None
        assert not any(other_runs_dir.rglob("stream.json"))
    finally:
        target.kill()
        target.wait()


async def test_the_raw_export_nests_the_run_under_its_scenario(
    client: httpx.AsyncClient, app: FastAPI, run_dir: Path
) -> None:
    async with client:
        response = await exported_file(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/raw",
            body={
                "selection": explicit_selection(),
                "include_logs": True,
                "trajectory_format": None,
            },
        )

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        log_bytes = archive.read(f"{RUN_ID}/{SCENARIO}.jsonl")
    assert log_bytes == event_log_path(run_dir=run_dir, scenario_name=SCENARIO).read_bytes()
    assert f"{RUN_ID}/{SCENARIO}_debug.jsonl" in names
    assert "manifest.csv" in names
    assert not any("/atif/" in name for name in names)


async def test_a_raw_export_that_outgrows_its_estimate_fails_as_too_large(
    client: httpx.AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The estimate sizes the run folders; the trajectories are generated during the
    # build and only counted there. A ceiling equal to the estimate lets the request
    # past the up-front check and breaches it partway through the build.
    async with client:
        preview = await client.post(
            f"{GROUP_API}/runs/export/preview",
            json={
                "selection": explicit_selection(),
                "include_raw_size_estimate": True,
                "include_logs": False,
            },
        )
        monkeypatch.setattr(
            export_limits, "MAX_RAW_EXPORT_BYTES", preview.json()["raw_bytes_estimate"]
        )
        status = await finished_export(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/raw",
            body={
                "selection": explicit_selection(),
                "include_logs": False,
                "trajectory_format": "atif",
            },
        )

    assert status["state"] == "failed"
    assert "The limit is" in status["error"]


async def test_the_message_table_carries_what_was_said(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    async with client:
        response = await exported_file(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/tables",
            body={
                "selection": explicit_selection(),
                "frames": ["message_level"],
                "columns": ["status"],
                "metrics": [],
                "repeat_run_columns": False,
                "include_metric_summaries": False,
                "file_format": "csv",
            },
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [(row["run_id"], row["message_id"], row["text"]) for row in rows] == [
        (RUN_ID, "m1", "symptoms")
    ]


def tables_body(frames: list[str], file_format: str) -> dict[str, Any]:
    """A table export request for ``frames`` in ``file_format``."""
    return {
        "selection": explicit_selection(),
        "frames": frames,
        "columns": ["status"],
        "metrics": [],
        "repeat_run_columns": False,
        "include_metric_summaries": False,
        "file_format": file_format,
    }


def parquet_rows(content: bytes) -> list[dict[str, Any]]:
    """The rows of one Parquet file, as plain Python values."""
    # Without threads and pre-buffering: pyarrow 26 can hang at interpreter exit after
    # a threaded read from a Python file object.
    table = pq.read_table(  # pyright: ignore[reportUnknownMemberType]
        io.BytesIO(content), use_threads=False, pre_buffer=False
    )
    return table.to_pylist()


async def test_one_table_as_parquet_is_a_bare_parquet_file(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    async with client:
        response = await exported_file(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/tables",
            body=tables_body(frames=["message_level"], file_format="parquet"),
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.apache.parquet"
    assert ".parquet" in response.headers["content-disposition"]
    rows = parquet_rows(content=response.content)
    assert [(row["run_id"], row["message_id"], row["text"]) for row in rows] == [
        (RUN_ID, "m1", "symptoms")
    ]


async def test_several_tables_as_parquet_are_a_zip_with_the_legend(
    client: httpx.AsyncClient,
    app: FastAPI,
) -> None:
    async with client:
        response = await exported_file(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/tables",
            body=tables_body(frames=["run_level", "message_level"], file_format="parquet"),
        )

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        run_rows = parquet_rows(content=archive.read("run_level.parquet"))
    assert names == ["run_level.parquet", "message_level.parquet", "columns.parquet"]
    assert [row["run_id"] for row in run_rows] == [RUN_ID]


async def test_parquet_message_table_with_run_columns_repeated(
    client: httpx.AsyncClient,
    app: FastAPI,
) -> None:
    """The run's ``timestamp`` and the message's ``message_timestamp`` are two columns."""
    async with client:
        response = await exported_file(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/tables",
            body={
                "selection": explicit_selection(),
                "frames": ["message_level"],
                "columns": ["timestamp", "status"],
                "metrics": [],
                "repeat_run_columns": True,
                "include_metric_summaries": False,
                "file_format": "parquet",
            },
        )

    assert response.status_code == 200
    [row] = parquet_rows(content=response.content)
    assert {"timestamp", "message_timestamp"} <= row.keys()
    assert row["message_id"] == "m1"


MALFORMED_RUN_DIR_NAME = "1770000200"
MALFORMED_RUN_ID = f"{SCENARIO}/{MALFORMED_RUN_DIR_NAME}"


def write_malformed_run(runs_dir: Path) -> Path:
    """A finished run with a ``message_sent`` record that lacks its message.

    The type is one this build declares, so the log reader raises on it rather than
    skipping it, as it does for an old run whose events have since gained fields.
    """
    malformed = (
        b'{"event_id":"bad","event_type":"message_sent","timestamp":'
        b'"2026-01-01T00:00:04+00:00","round_number":1}'
    )
    return write_event_log(
        runs_dir=runs_dir,
        scenario_name=SCENARIO,
        run_dir_name=MALFORMED_RUN_DIR_NAME,
        events=one_round_run_events(
            scenario_name=SCENARIO, run_dir_name=MALFORMED_RUN_DIR_NAME, finished=True
        ),
        extra_records=[(4, malformed)],
    )


async def test_a_run_whose_log_does_not_parse_zips_without_trajectories(
    client: httpx.AsyncClient, run_dir: Path
) -> None:
    malformed_dir = write_malformed_run(runs_dir=run_dir.parent.parent)

    async with client:
        response = await client.get(f"{GROUP_API}/runs/{MALFORMED_RUN_ID}/export/zip")

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        log_bytes = archive.read(f"{MALFORMED_RUN_DIR_NAME}/{SCENARIO}.jsonl")
    assert log_bytes == event_log_path(run_dir=malformed_dir, scenario_name=SCENARIO).read_bytes()
    assert not any("/atif/" in name for name in names)


async def test_the_run_inspect_log_holds_one_sample_per_agent(client: httpx.AsyncClient) -> None:
    async with client:
        response = await client.get(f"{GROUP_API}/runs/{RUN_ID}/export/inspect")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    expected_filename = f"{SCENARIO}_{RUN_DIR_NAME}_inspect_log.json"
    assert f'filename="{expected_filename}"' in response.headers["content-disposition"]
    samples = orjson.loads(response.content)["samples"]
    assert [sample["metadata"]["agent_id"] for sample in samples] == ["field_observer"]
    assert samples[0]["metadata"]["glossogen_run"] == RUN_ID


async def test_a_run_whose_log_does_not_parse_has_no_inspect_log(
    client: httpx.AsyncClient, run_dir: Path
) -> None:
    write_malformed_run(runs_dir=run_dir.parent.parent)

    async with client:
        response = await client.get(f"{GROUP_API}/runs/{MALFORMED_RUN_ID}/export/inspect")

    assert response.status_code == 422


async def test_a_run_whose_log_does_not_parse_leaves_the_others_trajectories_in_the_raw_export(
    client: httpx.AsyncClient, app: FastAPI, run_dir: Path
) -> None:
    write_malformed_run(runs_dir=run_dir.parent.parent)

    async with client:
        response = await exported_file(
            client=client,
            app=app,
            path=f"{GROUP_API}/runs/export/raw",
            body={
                "selection": {"kind": "explicit", "run_ids": [RUN_ID, MALFORMED_RUN_ID]},
                "include_logs": False,
                "trajectory_format": "atif",
            },
        )

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
    assert f"{MALFORMED_RUN_ID}/{SCENARIO}.jsonl" in names
    assert not any(name.startswith(f"{MALFORMED_RUN_ID}/atif/") for name in names)
    assert any(name.startswith(f"{RUN_ID}/atif/") for name in names)


async def test_a_run_whose_last_line_is_half_written_zips_without_trajectories(
    client: httpx.AsyncClient, run_dir: Path
) -> None:
    """A live run's log can end mid-line while the zip is being built."""
    live_dir = write_event_log(
        runs_dir=run_dir.parent.parent,
        scenario_name=SCENARIO,
        run_dir_name="1770000300",
        events=one_round_run_events(
            scenario_name=SCENARIO, run_dir_name="1770000300", finished=False
        ),
        extra_records=[],
    )
    log_path = event_log_path(run_dir=live_dir, scenario_name=SCENARIO)
    log_path.write_bytes(log_path.read_bytes() + b'{"event_id":"half","event_ty')

    async with client:
        response = await client.get(f"{GROUP_API}/runs/{SCENARIO}/1770000300/export/zip")

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
    assert "1770000300/veyru.jsonl" in names
    assert not any("/atif/" in name for name in names)
