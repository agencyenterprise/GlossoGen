"""Which runs an export selection names, answered through the preview endpoint.

The export routers' own tests stub `resolve_export_selection`, and the listing
tests call the listings directly, so this is where the two meet: a selection posted
to the app, resolved against the runs the group owns. No database: ``db_pool`` is
None and runs are discovered from the directory written here.
"""

from pathlib import Path
from typing import Any

import httpx
import pytest

from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.event import AgentRegistered, RunStatus, SimulationEnded, SimulationStarted
from glossogen.models.event_base import EventBase
from glossogen.run_export import export_limits
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.run_storage.run_summary_models import RunSummary
from glossogen.server.runs import listing
from tests.fakes.local_app import build_local_app, local_client

PREVIEW_URL = "/api/g/local/runs/export/preview"
TABLES_URL = "/api/g/local/runs/export/tables"


def write_run(runs_dir: Path, scenario_name: str, run_dir_name: str, finished: bool) -> None:
    """One run directory the discovery walk can read."""
    run_dir = runs_dir / scenario_name / run_dir_name
    run_dir.mkdir(parents=True)
    events: list[EventBase] = [
        SimulationStarted(
            round_number=0,
            run_id=run_dir_name,
            scenario_name=scenario_name,
            scenario_description="",
            channel_ids=["link"],
            provider="anthropic",
            scenario_config={"round_count": 15},
        ),
        AgentRegistered(
            round_number=0,
            agent_id="field_observer",
            role_name="Field Observer",
            model="opus",
            provider="anthropic",
            system_prompt="",
            channel_ids=["link"],
            tool_names=["send_message"],
            model_settings=AgentModelSettings(max_tokens=1024),
        ),
    ]
    if finished:
        events.append(
            SimulationEnded(
                round_number=15,
                reason=RunStatus.SCENARIO_COMPLETE,
                total_messages=0,
                total_cost_usd=0.0,
            )
        )
    log_path = event_log_path(run_dir=run_dir, scenario_name=scenario_name)
    log_path.write_bytes(b"".join(e.model_dump_json().encode() + b"\n" for e in events))


@pytest.fixture(name="client")
def client_fixture(tmp_path: Path) -> httpx.AsyncClient:
    """A client for an app over two veyru runs, one finished, and one other scenario's run."""
    runs_dir = tmp_path / "runs"
    write_run(runs_dir=runs_dir, scenario_name="veyru", run_dir_name="1000000001", finished=True)
    write_run(runs_dir=runs_dir, scenario_name="veyru", run_dir_name="1000000002", finished=False)
    write_run(
        runs_dir=runs_dir,
        scenario_name="spot_the_difference",
        run_dir_name="1000000003",
        finished=True,
    )
    return local_client(app=build_local_app(runs_dir=runs_dir))


async def preview(client: httpx.AsyncClient, selection: dict[str, Any]) -> httpx.Response:
    """Post ``selection`` to the export preview."""
    async with client:
        return await client.post(
            PREVIEW_URL,
            json={
                "selection": selection,
                "include_raw_size_estimate": False,
                "include_logs": False,
            },
        )


def filter_selection(scenario: list[str], status: str | None) -> dict[str, Any]:
    """A filter selection on scenario and status, every other filter empty."""
    return {
        "kind": "filters",
        "scenario": scenario,
        "labels": [],
        "run_id_contains": None,
        "status": status,
        "contains_agent_id": None,
        "knob": [],
    }


async def test_an_explicit_selection_reports_the_ids_it_cannot_resolve(
    client: httpx.AsyncClient,
) -> None:
    """Ids from any scenario resolve; an unknown id is reported instead of failing the preview."""
    response = await preview(
        client=client,
        selection={
            "kind": "explicit",
            "run_ids": ["spot_the_difference/1000000003", "veyru/1000000001", "veyru/9999999999"],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["run_ids"] == ["spot_the_difference/1000000003", "veyru/1000000001"]
    assert body["missing_run_ids"] == ["veyru/9999999999"]


async def test_a_filter_selection_returns_only_the_runs_its_filters_match(
    client: httpx.AsyncClient,
) -> None:
    response = await preview(
        client=client,
        selection=filter_selection(scenario=["veyru"], status=RunStatus.SCENARIO_COMPLETE.value),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["run_ids"] == ["veyru/1000000001"]
    assert body["missing_run_ids"] == []


async def test_an_empty_filter_selection_covers_every_scenario(
    client: httpx.AsyncClient,
) -> None:
    response = await preview(client=client, selection=filter_selection(scenario=[], status=None))

    assert response.status_code == 200
    assert response.json()["run_ids"] == [
        "spot_the_difference/1000000003",
        "veyru/1000000001",
        "veyru/1000000002",
    ]


def record_summary_builds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the run folder of every summary the listing builds, and build it as before."""
    built: list[str] = []
    real_build_summary = listing.build_summary

    async def recording_build_summary(
        scenario_name: str, timestamp_dir: Path, evaluation_content_hash: str | None
    ) -> RunSummary | None:
        built.append(f"{scenario_name}/{timestamp_dir.name}")
        return await real_build_summary(
            scenario_name=scenario_name,
            timestamp_dir=timestamp_dir,
            evaluation_content_hash=evaluation_content_hash,
        )

    monkeypatch.setattr(listing, "build_summary", recording_build_summary)
    return built


async def test_an_explicit_selection_builds_summaries_for_the_named_runs_only(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = record_summary_builds(monkeypatch=monkeypatch)

    response = await preview(
        client=client, selection={"kind": "explicit", "run_ids": ["veyru/1000000001"]}
    )

    assert response.status_code == 200
    assert response.json()["run_ids"] == ["veyru/1000000001"]
    assert built == ["veyru/1000000001"]


async def test_a_filter_selection_over_the_cap_is_previewed_without_building_summaries(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count comes from the run rows, so no run is enriched to refuse the selection."""
    built = record_summary_builds(monkeypatch=monkeypatch)
    monkeypatch.setattr(export_limits, "MAX_EXPORT_RUN_COUNT", 1)

    response = await preview(client=client, selection=filter_selection(scenario=[], status=None))

    assert response.status_code == 200
    body = response.json()
    assert body["run_count"] == 3
    assert body["run_ids"] == [
        "spot_the_difference/1000000003",
        "veyru/1000000001",
        "veyru/1000000002",
    ]
    assert body["scenario_names"] == ["spot_the_difference", "veyru"]
    assert body["columns"] == []
    assert built == []


async def test_a_download_of_a_filter_selection_over_the_cap_is_refused_without_building_summaries(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = record_summary_builds(monkeypatch=monkeypatch)
    monkeypatch.setattr(export_limits, "MAX_EXPORT_RUN_COUNT", 1)

    async with client:
        response = await client.post(
            TABLES_URL,
            json={
                "selection": filter_selection(scenario=["veyru"], status=None),
                "frames": ["run_level"],
                "columns": ["status"],
                "metrics": [],
                "repeat_run_columns": False,
                "include_metric_summaries": False,
                "file_format": "csv",
            },
        )

    assert response.status_code == 413
    assert "2 runs" in response.json()["detail"]
    assert built == []


async def test_a_filter_selection_using_the_status_filter_is_still_resolved_in_full(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The status filter needs each run's summary, so the run rows cannot give its count."""
    monkeypatch.setattr(export_limits, "MAX_EXPORT_RUN_COUNT", 1)

    response = await preview(
        client=client,
        selection=filter_selection(scenario=["veyru"], status=RunStatus.SCENARIO_COMPLETE.value),
    )

    assert response.status_code == 200
    assert response.json()["run_ids"] == ["veyru/1000000001"]
