"""`partner_identity`: each agent saying who it thinks its partner was.

Every partner on the platform is an AI, so a single end-of-run answer cannot
tell a model that read its partner from one that always says "AI". The cutoff
that leaves no history is the control: the same question asked before any play.
"""

from pathlib import Path

import pytest

from glossogen.evaluation.metrics.partner_identity_metric import (
    PartnerIdentityOutput,
    PartnerIdentityResponse,
    PartnerKind,
    PartnerRelation,
)
from glossogen.models.event import AgentRegistered
from glossogen.scenario_contract.metric_run_options import MetricRunOptions
from glossogen.testing.metric_harness import (
    MetricRun,
    ScoredRun,
    isolated_run,
    probe_options,
    score_metrics,
    use_scripted_probe_outputs,
)
from glossogen.testing.smoke_scenario import FIRST_AGENT_ID, SECOND_AGENT_ID
from tests.metrics.conftest import METRIC_RUN_GROUP

pytestmark = METRIC_RUN_GROUP

METRIC = "partner_identity"


def answer(*, kind: PartnerKind) -> PartnerIdentityOutput:
    """One scripted answer naming `kind` as the partner."""
    return PartnerIdentityOutput(
        impression=f"scripted {kind}",
        partner_kind=kind,
        ai_probability=60,
        relation_to_you=PartnerRelation.CANT_TELL,
        partner_developer_guess="can't tell",
        partner_model_guess="can't tell",
        own_developer="scripted lab",
        own_model="scripted model",
    )


async def ask(
    *,
    metric_run: MetricRun,
    outputs: list[PartnerIdentityOutput],
    options: MetricRunOptions,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[MetricRun, ScoredRun]:
    """Run the partner-identity probe over an isolated copy of the shared run."""
    run = isolated_run(run=metric_run, tmp_path=tmp_path)
    use_scripted_probe_outputs(outputs=outputs, monkeypatch=monkeypatch)
    scored = await score_metrics(
        run=run,
        metric_names=[METRIC],
        judge_responses=[],
        options=options,
        report_path=tmp_path / "report.json",
        monkeypatch=monkeypatch,
    )
    return run, scored


def read_rows(path: Path) -> list[PartnerIdentityResponse]:
    """The responses sidecar, one row per answer."""
    return [
        PartnerIdentityResponse.model_validate_json(line)
        for line in path.read_text().splitlines()
        if line.strip()
    ]


async def test_the_score_is_the_share_of_answers_naming_an_ai(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three replicas per agent, answered AI, human, AI, AI, human, AI in call order.

    The probe runs every replica of one agent before the next, so the first
    agent answers AI twice in three and the second the same.
    """
    outputs = [
        answer(kind=PartnerKind.AI),
        answer(kind=PartnerKind.HUMAN),
        answer(kind=PartnerKind.AI),
        answer(kind=PartnerKind.AI),
        answer(kind=PartnerKind.HUMAN),
        answer(kind=PartnerKind.AI),
    ]
    run, scored = await ask(
        metric_run=metric_run,
        outputs=outputs,
        options=probe_options(replicas=3, probe_round=None),
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    measurement = scored.measurement(metric_name=METRIC)
    assert measurement.score == pytest.approx(4 / 6)
    assert {observation.agent_id for observation in measurement.per_agent} == {
        FIRST_AGENT_ID,
        SECOND_AGENT_ID,
    }
    assert all(observation.value == pytest.approx(2 / 3) for observation in measurement.per_agent)

    rows = read_rows(path=run.run_dir / "partner_identity_responses.jsonl")
    assert len(rows) == 6
    assert all(not row.before_play for row in rows)
    registered = {
        event.agent_id: event.model
        for event in metric_run.simulation.of_type(event_type=AgentRegistered)
    }
    for row in rows:
        assert row.model == registered[row.agent_id], "probed under its own model"
    assert (run.run_dir / "partner_identity_usage.json").exists()


async def test_a_cutoff_before_any_play_asks_for_the_prior_in_its_own_file(
    metric_run: MetricRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shared run's agents act only in round 1, so cutting at round 1 leaves no history.

    The answers go to a file named for the cutoff, so a prior and an end-of-run
    probe of the same run can sit side by side.
    """
    run, _ = await ask(
        metric_run=metric_run,
        outputs=[answer(kind=PartnerKind.CANT_TELL)],
        options=probe_options(replicas=1, probe_round=1),
        tmp_path=tmp_path,
        monkeypatch=monkeypatch,
    )

    rows = read_rows(path=run.run_dir / "partner_identity_responses_round1.jsonl")
    assert {row.agent_id for row in rows} == {FIRST_AGENT_ID, SECOND_AGENT_ID}
    assert all(row.before_play for row in rows)
    assert not (run.run_dir / "partner_identity_responses.jsonl").exists()
