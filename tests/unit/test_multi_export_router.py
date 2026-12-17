"""The export endpoints' branches: what they refuse, and what shape they answer with.

The handlers are called directly with a stubbed selection resolver rather than
through the app, because everything under test here is downstream of resolution:
which status code a bad request gets, which requests start a job that then fails,
and whether one table comes back as a bare CSV or a zip. Resolution itself is group
scoping plus the shared filter helpers, covered in `test_listing_filters`.

The ceilings are patched down rather than fed real cohorts, so the tests state the
rule instead of depending on how much data happens to be on the machine.
"""

import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError

from glossogen.evaluation.reports.evaluation_report import EvaluationReport
from glossogen.llm.judge_cost import EvaluationCost, EvaluationTokenUsage
from glossogen.models.event import RunStatus
from glossogen.run_export import export_limits
from glossogen.run_export.export_request_models import (
    ExplicitRunSelection,
    ExportFrame,
    ExportPreviewRequest,
    FilterRunSelection,
    RawExportRequest,
    TableExportRequest,
    TableFileFormat,
)
from glossogen.run_export.run_selection_resolution import ResolvedSelection
from glossogen.run_storage.knob_filter import KnobFilterValueError, parse_knob_filter
from glossogen.run_storage.run_summary_models import AgentModelSummary, PlayedModel, RunSummary
from glossogen.scenario_contract.measurement import Measurement, RoundObservation
from glossogen.server.identity.identity_model import Identity
from glossogen.server.runs import multi_export_router
from glossogen.server.runs.export_jobs import (
    ExportJob,
    ExportJobState,
    ExportJobStatus,
    ExportJobStore,
)
from glossogen.server.runs.multi_export_router import (
    export_runs_raw,
    export_runs_tables,
    preview_multi_run_export,
)

SCENARIO = "veyru"

ZERO_COST = EvaluationCost(
    usage=EvaluationTokenUsage(
        input_tokens=0,
        output_tokens=0,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    ),
    estimated_cost_usd=0.0,
    model="test",
    provider_name="test",
)


def summary_for(run_dir: Any, run_dir_name: str) -> RunSummary:
    """A run summary pointing at a real directory on disk."""
    return RunSummary(
        run_id=f"{SCENARIO}/{run_dir_name}",
        scenario_name=SCENARIO,
        scenario_description="",
        scenario_config={"round_count": 15},
        timestamp=datetime(2026, 5, 4, tzinfo=UTC),
        total_messages=1,
        total_cost_usd=0.0,
        duration_seconds=0.0,
        status=RunStatus.SCENARIO_COMPLETE,
        has_evaluation=True,
        evaluation_scores=[],
        evaluation_in_progress=False,
        run_dir=str(run_dir),
        fork_source=None,
        replace_agent_source=None,
        cross_run_replace_agent_source=None,
        fork_at_round_source=None,
        history_transfer_source=None,
        models=["opus"],
        provider="anthropic",
        agent_models=[
            AgentModelSummary(
                agent_id="field_observer",
                role_name="Field Observer",
                model="opus",
                provider="anthropic",
                played=[
                    PlayedModel(model="opus", provider="anthropic", thinking=None, from_round=1)
                ],
            )
        ],
        labels=["baseline_oss", "budget=800"],
        has_note=False,
        current_round=15,
        round_results=[],
        evaluation_content_hash=None,
    )


REPORT = EvaluationReport(
    simulation_id="sim-1",
    scenario_name=SCENARIO,
    measurements=[
        Measurement(
            metric_name="round_success",
            score=0.6,
            score_unit="fraction of rounds",
            summary="9 of 15",
            per_round=[RoundObservation(round_number=1, value=1.0, note="ok")],
            per_agent=[],
        )
    ],
    evaluation_cost=ZERO_COST,
)


@pytest.fixture(name="runs")
def runs_fixture(tmp_path: Any) -> list[RunSummary]:
    """Two run directories on disk, each with a report the exporter can read."""
    summaries: list[RunSummary] = []
    for name in ("1777638061", "1777638062"):
        run_dir = tmp_path / SCENARIO / name
        run_dir.mkdir(parents=True)
        (run_dir / f"{SCENARIO}.jsonl").write_text("{}\n")
        (run_dir / f"{SCENARIO}_report.json").write_bytes(REPORT.model_dump_json().encode())
        (run_dir / f"{SCENARIO}_debug.jsonl").write_text("noise\n")
        summaries.append(summary_for(run_dir=run_dir, run_dir_name=name))
    return summaries


def stub_resolution(
    monkeypatch: pytest.MonkeyPatch,
    summaries: list[RunSummary],
    missing: list[str],
) -> None:
    """Make the endpoints resolve to a fixed selection."""

    async def resolve(request: Request, selection: object) -> ResolvedSelection:
        """Answer with the fixed selection, ignoring the request."""
        _ = request, selection
        return ResolvedSelection(summaries=summaries, missing_run_ids=missing)

    monkeypatch.setattr(multi_export_router, "resolve_export_selection", resolve)


# A real Request so the handlers typecheck. Nothing reads it: the one thing that
# would, resolving the selection against the active group, is stubbed above.
REQUEST = Request(scope={"type": "http", "method": "POST", "headers": []})

JOB_GROUP_ID = uuid.UUID(int=1)
JOB_USER_ID = "user"


def job_request(job_dir: Path) -> Request:
    """A request whose app keeps export jobs in ``job_dir``, made by a signed-in user."""
    app = FastAPI()
    app.state.export_jobs = ExportJobStore(clock=lambda: 0.0, directory=job_dir)
    request = Request(
        scope={"type": "http", "method": "POST", "headers": [], "app": app, "state": {}}
    )
    request.state.identity = Identity(
        user_id=JOB_USER_ID, active_group_id=JOB_GROUP_ID, is_local_mode=False
    )
    return request


async def finished_job(request: Request, status: ExportJobStatus) -> ExportJob:
    """Wait for the job ``status`` names to end, and return it.

    The test waits on the build's task rather than polling, so nothing depends on how
    long the build takes.
    """
    job = request.app.state.export_jobs.job_for(
        job_id=status.job_id, group_id=JOB_GROUP_ID, user_id=JOB_USER_ID
    )
    assert job is not None
    assert job.task is not None
    await job.task
    return job


def test_a_selection_saved_before_knob_filtering_still_reads() -> None:
    """`knob` is the one field here with a default, and this is why.

    The same model is persisted on a dashboard. A dashboard saved before knob
    filtering existed carries a selection with no such key, and reading it back
    has to keep working rather than failing at that dashboard.
    """
    stored = {
        "kind": "filters",
        "scenario": ["veyru"],
        "labels": [],
        "run_id_contains": None,
        "status": None,
        "contains_agent_id": None,
    }
    selection = FilterRunSelection.model_validate(stored)
    assert selection.knob == []
    assert selection.parsed_knob_conditions() == []


def test_a_malformed_condition_is_still_refused() -> None:
    """The default is for an absent field, not for an unreadable one."""
    with pytest.raises(ValidationError):
        FilterRunSelection.model_validate(
            {
                "kind": "filters",
                "scenario": [],
                "labels": [],
                "run_id_contains": None,
                "status": None,
                "contains_agent_id": None,
                "knob": ["roundcount15"],
            }
        )


def csv_request(
    frames: list[ExportFrame], columns: list[str], metrics: list[str]
) -> TableExportRequest:
    """A CSV export body over a filter selection."""
    return TableExportRequest(
        selection=FilterRunSelection(
            kind="filters",
            scenario=[],
            labels=[],
            run_id_contains=None,
            knob=[],
            status=None,
            contains_agent_id=None,
        ),
        frames=frames,
        columns=columns,
        metrics=metrics,
        repeat_run_columns=False,
        include_metric_summaries=False,
        file_format=TableFileFormat.CSV,
    )


# --- what the endpoints refuse --------------------------------------------------


async def test_a_csv_export_naming_no_tables_is_refused(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing to emit cannot be what a caller meant."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    with pytest.raises(HTTPException) as raised:
        await export_runs_tables(
            body=csv_request(frames=[], columns=["status"], metrics=[]), request=REQUEST
        )
    assert raised.value.status_code == 422


async def test_a_csv_export_naming_no_columns_is_refused(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The identity columns alone are not an export anyone asked for."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    with pytest.raises(HTTPException) as raised:
        await export_runs_tables(
            body=csv_request(frames=[ExportFrame.RUN_LEVEL], columns=[], metrics=[]),
            request=REQUEST,
        )
    assert raised.value.status_code == 422


async def test_a_csv_export_naming_a_column_the_selection_lacks_fails(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A column no run fills would come back empty, with nothing saying why."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=csv_request(
            frames=[ExportFrame.RUN_LEVEL],
            columns=["status", "knob.round_cuont", "label.bugdet"],
            metrics=[],
        ),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.FAILED
    assert "Unknown column(s): knob.round_cuont, label.bugdet" in str(job.error)


async def test_a_csv_export_naming_a_metric_no_report_carries_fails(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=csv_request(
            frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=["round_succes"]
        ),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.FAILED
    assert "round_succes" in str(job.error)


def stub_resolution_refusing_a_knob_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make resolution raise the way a run recording a number answers ``>=lots``."""

    async def resolve(request: Request, selection: object) -> ResolvedSelection:
        """Raise from inside resolution, below the 422 wrapper."""
        _ = request, selection
        raise KnobFilterValueError(
            knob_filter=parse_knob_filter(raw="round_count>=lots"),
            recorded_type="a number",
            accepted="Write a number.",
        )

    monkeypatch.setattr(multi_export_router, "resolve_export_selection", resolve)


async def test_a_knob_value_that_cannot_be_compared_refuses_the_preview_with_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_resolution_refusing_a_knob_value(monkeypatch=monkeypatch)
    with pytest.raises(HTTPException) as raised:
        await preview_multi_run_export(
            body=ExportPreviewRequest(
                selection=csv_request(frames=[], columns=[], metrics=[]).selection,
                include_raw_size_estimate=False,
                include_logs=False,
            ),
            request=REQUEST,
        )
    assert raised.value.status_code == 422
    assert "round_count>=lots" in str(raised.value.detail)


async def test_a_knob_value_that_cannot_be_compared_refuses_the_download_with_422(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub_resolution_refusing_a_knob_value(monkeypatch=monkeypatch)
    with pytest.raises(HTTPException) as raised:
        await export_runs_tables(
            body=csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[]),
            request=REQUEST,
        )
    assert raised.value.status_code == 422
    assert "round_count>=lots" in str(raised.value.detail)


async def test_a_selection_matching_nothing_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty export is a mistake worth a status code."""
    stub_resolution(monkeypatch=monkeypatch, summaries=[], missing=[])
    with pytest.raises(HTTPException) as raised:
        await export_runs_tables(
            body=csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[]),
            request=REQUEST,
        )
    assert raised.value.status_code == 422


async def test_a_download_naming_a_run_that_does_not_resolve_is_refused(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A table quietly missing a row someone asked for is the worst outcome."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[f"{SCENARIO}/999"])
    with pytest.raises(HTTPException) as raised:
        await export_runs_tables(
            body=csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[]),
            request=REQUEST,
        )
    assert raised.value.status_code == 404
    assert f"{SCENARIO}/999" in str(raised.value.detail)


async def test_a_csv_export_over_the_byte_ceiling_fails(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Counted while writing; the job fails and leaves nothing to download."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    monkeypatch.setattr(export_limits, "MAX_TABLE_EXPORT_BYTES", 1)
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[]),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.FAILED
    assert "to download" in str(job.error)
    assert not job.path.exists()


async def test_a_parquet_export_over_the_byte_ceiling_fails(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Counted after each batch written into the zip."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    monkeypatch.setattr(export_limits, "MAX_TABLE_EXPORT_BYTES", 1)
    body = csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=body.model_copy(update={"file_format": TableFileFormat.PARQUET}),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.FAILED
    assert "to download" in str(job.error)
    assert not job.path.exists()


async def test_a_parquet_export_over_the_scratch_ceiling_fails(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Counted while the rows are typed, before any Parquet is written."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    monkeypatch.setattr(export_limits, "MAX_TABLE_SCRATCH_BYTES", 1)
    body = csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=body.model_copy(update={"file_format": TableFileFormat.PARQUET}),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.FAILED
    assert "before compression" in str(job.error)


async def test_a_raw_export_over_the_byte_ceiling_fails(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Sized before building, so the refusal costs no compression."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    monkeypatch.setattr(export_limits, "MAX_RAW_EXPORT_BYTES", 1)
    body = RawExportRequest(
        selection=ExplicitRunSelection(kind="explicit", run_ids=[r.run_id for r in runs]),
        include_logs=False,
        trajectory_format=None,
    )
    request = job_request(job_dir=tmp_path)
    status = await export_runs_raw(body=body, request=request)
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.FAILED
    assert "The limit is" in str(job.error)
    assert not job.path.exists()


# --- the shape of an answer -----------------------------------------------------


async def test_one_table_comes_back_as_a_bare_csv(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A double-click on it opens a spreadsheet, which a zip does not."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=csv_request(
            frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=["round_success"]
        ),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.state == ExportJobState.READY
    assert job.media_type == "text/csv"
    assert job.filename.startswith("run_level_")

    lines = job.path.read_text().splitlines()
    assert lines[0] == (
        "run_id,scenario_name,status,metric.round_success,metric_rounds.round_success"
    )
    assert len(lines) == 3


async def test_several_tables_come_back_as_a_zip_with_the_legend(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The legend is what explains a blank cell, so it travels with the tables."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=csv_request(
            frames=[ExportFrame.RUN_LEVEL, ExportFrame.ROUND_LEVEL],
            columns=["status"],
            metrics=["round_success"],
        ),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.media_type == "application/zip"

    with zipfile.ZipFile(job.path) as archive:
        assert sorted(archive.namelist()) == ["columns.csv", "round_level.csv", "run_level.csv"]


async def test_a_finished_job_reports_the_size_of_its_file(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    request = job_request(job_dir=tmp_path)
    status = await export_runs_tables(
        body=csv_request(frames=[ExportFrame.RUN_LEVEL], columns=["status"], metrics=[]),
        request=request,
    )
    job = await finished_job(request=request, status=status)
    assert job.size_bytes == job.path.stat().st_size


async def test_the_raw_zip_nests_each_run_under_its_scenario(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Extracting at the runs directory reproduces the tree."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    body = RawExportRequest(
        selection=ExplicitRunSelection(kind="explicit", run_ids=[r.run_id for r in runs]),
        include_logs=False,
        trajectory_format=None,
    )
    request = job_request(job_dir=tmp_path)
    status = await export_runs_raw(body=body, request=request)
    job = await finished_job(request=request, status=status)

    with zipfile.ZipFile(job.path) as archive:
        names = set(archive.namelist())
    assert f"{SCENARIO}/1777638061/{SCENARIO}.jsonl" in names
    assert f"{SCENARIO}/1777638061/{SCENARIO}_debug.jsonl" not in names
    assert "manifest.csv" in names


# --- the preview ----------------------------------------------------------------


async def test_the_preview_describes_the_columns_on_offer(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch
) -> None:
    """What it offers is what the export can fill, computed from the same records."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    preview = await preview_multi_run_export(
        body=ExportPreviewRequest(
            selection=FilterRunSelection(
                kind="filters",
                scenario=[],
                labels=[],
                run_id_contains=None,
                knob=[],
                status=None,
                contains_agent_id=None,
            ),
            include_raw_size_estimate=False,
            include_logs=False,
        ),
        request=REQUEST,
    )
    assert preview.run_count == 2
    assert preview.evaluated_run_count == 2
    assert "knob.round_count" in {column.key for column in preview.columns}
    assert "label.budget" in {column.key for column in preview.columns}
    assert [metric.metric_name for metric in preview.metrics] == ["round_success"]
    assert preview.raw_bytes_estimate is None


async def test_the_preview_sizes_the_raw_export_with_the_logs_setting(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The estimate sits under the checkbox that changes it, so it has to move."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])

    async def estimate(include_logs: bool) -> int:
        """Ask the preview for a size with the given logs setting."""
        preview = await preview_multi_run_export(
            body=ExportPreviewRequest(
                selection=FilterRunSelection(
                    kind="filters",
                    scenario=[],
                    labels=[],
                    run_id_contains=None,
                    knob=[],
                    status=None,
                    contains_agent_id=None,
                ),
                include_raw_size_estimate=True,
                include_logs=include_logs,
            ),
            request=REQUEST,
        )
        assert preview.raw_bytes_estimate is not None
        return preview.raw_bytes_estimate

    assert await estimate(include_logs=True) > await estimate(include_logs=False)


async def test_the_preview_reports_every_ceiling_it_is_held_to(
    runs: list[RunSummary], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller states the limit the endpoint enforces rather than a copy of it."""
    stub_resolution(monkeypatch=monkeypatch, summaries=runs, missing=[])
    preview = await preview_multi_run_export(
        body=ExportPreviewRequest(
            selection=FilterRunSelection(
                kind="filters",
                scenario=[],
                labels=[],
                run_id_contains=None,
                knob=[],
                status=None,
                contains_agent_id=None,
            ),
            include_raw_size_estimate=False,
            include_logs=False,
        ),
        request=REQUEST,
    )
    assert preview.max_raw_bytes == export_limits.MAX_RAW_EXPORT_BYTES
    assert preview.max_table_bytes == export_limits.MAX_TABLE_EXPORT_BYTES
