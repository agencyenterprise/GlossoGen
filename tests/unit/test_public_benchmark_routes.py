"""The public benchmark routes: the snapshot, and only the runs it lists.

Driven over HTTP on the no-database app, with the benchmark published to the
filesystem store under the app's runs directory.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from glossogen.public_benchmark.benchmark_publication import publish_benchmark
from glossogen.public_benchmark.filesystem_benchmark_store import (
    FilesystemBenchmarkStore,
    local_benchmark_dir,
)
from tests.fakes.benchmark_runs import a_benchmark_run, write_benchmark_run
from tests.fakes.local_app import build_local_app, local_client


async def publish_one_of_two_runs(runs_dir: Path) -> None:
    """Write veyru/100 and veyru/101, and publish only veyru/100."""
    for run_number in ("100", "101"):
        write_benchmark_run(
            runs_dir=runs_dir, run=a_benchmark_run(run_number=run_number, model="gpt-6.2-sol")
        )
    manifest_path = runs_dir.parent / "manifest.txt"
    manifest_path.write_text("veyru/100\n", encoding="utf-8")
    await publish_benchmark(
        runs_dir=runs_dir,
        manifest_path=manifest_path,
        title="Benchmark",
        published_at=datetime(2026, 12, 11, tzinfo=UTC),
        store=FilesystemBenchmarkStore(root=local_benchmark_dir(runs_dir=runs_dir)),
    )


async def test_the_snapshot_is_404_until_one_is_published(tmp_path: Path) -> None:
    app = build_local_app(runs_dir=tmp_path / "runs")

    async with local_client(app=app) as client:
        response = await client.get("/api/public/benchmark")

    assert response.status_code == 404


async def test_the_published_snapshot_is_served(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    await publish_one_of_two_runs(runs_dir=runs_dir)
    app = build_local_app(runs_dir=runs_dir)

    async with local_client(app=app) as client:
        response = await client.get("/api/public/benchmark")

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Benchmark"
    assert body["settings"][0]["models"][0]["runs"][0]["run_id"] == "veyru/100"


async def test_a_listed_run_is_served_from_the_store(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    await publish_one_of_two_runs(runs_dir=runs_dir)
    app = build_local_app(runs_dir=runs_dir)

    async with local_client(app=app) as client:
        response = await client.get("/api/public/benchmark/runs/veyru/100")

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == "veyru/100"
    assert [agent["model"] for agent in body["agents"]] == ["gpt-6.2-sol", "gpt-6.2-sol"]
    assert "evaluation" not in body
    assert "children" not in body
    assert [key for key in all_keys(value=body) if "cost" in key] == []


def all_keys(value: object) -> list[str]:
    """Return every object key in a JSON value, at any depth."""
    keys: list[str] = []
    if isinstance(value, dict):
        for key, nested in cast(dict[str, object], value).items():
            keys.append(key)
            keys.extend(all_keys(value=nested))
    if isinstance(value, list):
        for item in cast(list[object], value):
            keys.extend(all_keys(value=item))
    return keys


async def test_a_run_the_snapshot_does_not_list_is_404(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    await publish_one_of_two_runs(runs_dir=runs_dir)
    app = build_local_app(runs_dir=runs_dir)

    async with local_client(app=app) as client:
        unlisted = await client.get("/api/public/benchmark/runs/veyru/101")
        unknown = await client.get("/api/public/benchmark/runs/signal_game/100")

    assert unlisted.status_code == 404
    assert unknown.status_code == 404


async def test_a_malformed_run_path_is_rejected_before_any_read(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    await publish_one_of_two_runs(runs_dir=runs_dir)
    app = build_local_app(runs_dir=runs_dir)

    async with local_client(app=app) as client:
        responses = [
            await client.get(path)
            for path in (
                "/api/public/benchmark/runs/veyru/100abc",
                "/api/public/benchmark/runs/Veyru/100",
                "/api/public/benchmark/runs/veyru/..%2F100",
                "/api/public/benchmark/runs/..%2Fveyru/100",
            )
        ]

    # An encoded slash is decoded before routing, so those paths match no route at all.
    assert [response.status_code for response in responses] == [422, 422, 404, 404]
