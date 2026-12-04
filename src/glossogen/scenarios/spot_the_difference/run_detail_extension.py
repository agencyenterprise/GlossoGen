"""spot_the_difference extension to the platform run-detail API.

Materializes the round-detail panel's scenario data: per-round case ground
truth (both scenes and the planted differences) and each team's
``submit_differences`` verdict, keyed by its call's ``tool_call_key`` and
carrying its round. Each team's outcome is the platform's own ``round_results``. The
frontend panel shows, per round, what differs between the two scenes, what each
team submitted, and why each team passed or failed.
"""

from typing import ClassVar, Literal

from pydantic import BaseModel

from glossogen.models.event import SimulationEvent, ToolResultReceived
from glossogen.models.tool_call_key import tool_call_key
from glossogen.scenario_contract.run_detail_extension import (
    ScenarioRunDetailExtension,
    ScenarioRunExtrasBase,
    mirror_events,
)
from glossogen.scenario_contract.run_detail_types import (
    AgentDetail,
    ChannelMessage,
    JudgeGroundTruthMetadata,
)
from glossogen.scenarios.spot_the_difference.events import (
    DifferenceSubmissionJudged,
    SpotObject,
    SpotPlantedDifference,
    SpotTheDifferenceCaseStarted,
)
from glossogen.scenarios.spot_the_difference.ids import (
    SUBMISSION_RECORDED_MARKER,
    SUBMISSION_WAITING_MARKER,
    SUBMIT_DIFFERENCES_TOOL,
)


class SpotTheDifferenceCaseSummary(BaseModel):
    """Per-round case metadata used by the round-detail panel.

    Mirrors the ``SpotTheDifferenceCaseStarted`` event, repackaged as a stable
    DTO so the frontend never has to touch raw event JSON.
    """

    round_number: int
    case_number: int
    grid_size: int
    difference_count: int
    scene_a: list[SpotObject]
    scene_b: list[SpotObject]
    differences: list[SpotPlantedDifference]


class SpotSubmissionMetadata(BaseModel):
    """Verdict for a single ``submit_differences`` call attached by its tool-call key."""

    round_number: int
    team_id: str
    submitted_items: list[str]
    matched_difference_indices: list[int]
    false_positive_count: int
    found_all: bool
    characters_at_submission: int
    explanation: str


class SpotTheDifferenceRunExtras(ScenarioRunExtrasBase):
    """Scenario-specific run-detail payload surfaced for spot_the_difference runs."""

    scenario_name: Literal["spot_the_difference"] = "spot_the_difference"
    cases: list[SpotTheDifferenceCaseSummary]
    submission_metadata_by_call_key: dict[str, SpotSubmissionMetadata]
    judge_ground_truth_by_call_key: dict[str, JudgeGroundTruthMetadata]


def _build_submission_metadata(judged: DifferenceSubmissionJudged) -> SpotSubmissionMetadata:
    return SpotSubmissionMetadata(
        round_number=judged.round_number,
        team_id=judged.team_id,
        submitted_items=judged.submitted_items,
        matched_difference_indices=judged.matched_difference_indices,
        false_positive_count=judged.false_positive_count,
        found_all=judged.found_all,
        characters_at_submission=judged.characters_at_submission,
        explanation=judged.judge_explanation,
    )


def _build_call_key_map(events: list[SimulationEvent]) -> dict[str, SpotSubmissionMetadata]:
    """Pair each judge verdict to its ``submit_differences`` call's ``tool_call_key``.

    Keyed by ``(agent_id, round_number)``: an agent submits at most once per
    round (later submits are rejected) and is judged at most once per round,
    both in the same round, so the mapping is exact. A plain FIFO would
    mis-pair here because under ``all_must_submit`` the first member's verdict
    is logged only when the team locks (on the second member's call), i.e.
    after that member's own tool result. Only accepted submit calls (recorded
    or waiting-for-partner) are paired; rejected calls carry no verdict.
    """
    verdict_by_agent_round: dict[tuple[str, int], SpotSubmissionMetadata] = {}
    for event in events:
        if isinstance(event, DifferenceSubmissionJudged):
            verdict_by_agent_round[(event.agent_id, event.round_number)] = (
                _build_submission_metadata(judged=event)
            )
    by_call_key: dict[str, SpotSubmissionMetadata] = {}
    for event in events:
        if not isinstance(event, ToolResultReceived) or event.tool_name != SUBMIT_DIFFERENCES_TOOL:
            continue
        if not (
            event.result.startswith(SUBMISSION_RECORDED_MARKER)
            or event.result.startswith(SUBMISSION_WAITING_MARKER)
        ):
            continue
        verdict = verdict_by_agent_round.get((event.agent_id, event.round_number))
        if verdict is not None:
            by_call_key[tool_call_key(agent_id=event.agent_id, call_id=event.call_id)] = verdict
    return by_call_key


def _build_judge_ground_truth_by_call_key(
    cases: list[SpotTheDifferenceCaseSummary],
    submission_metadata_by_call_key: dict[str, SpotSubmissionMetadata],
) -> dict[str, JudgeGroundTruthMetadata]:
    """Normalize each accepted ``submit_differences`` verdict into the platform-wide
    judge ground-truth shape, pairing the submission's round with that round's
    planted-difference descriptions to render the enumerated expected-actions text.
    """
    differences_by_round: dict[int, list[SpotPlantedDifference]] = {
        case.round_number: case.differences for case in cases
    }
    judge_ground_truth_by_call_key: dict[str, JudgeGroundTruthMetadata] = {}
    for call_key, submission in submission_metadata_by_call_key.items():
        differences = differences_by_round.get(submission.round_number, [])
        expected_actions = "\n".join(
            f"{index + 1}. {difference.description}" for index, difference in enumerate(differences)
        )
        judge_ground_truth_by_call_key[call_key] = JudgeGroundTruthMetadata(
            expected_actions=expected_actions,
            judge_match=submission.found_all,
            judge_explanation=submission.explanation,
        )
    return judge_ground_truth_by_call_key


class SpotTheDifferenceRunDetailExtension(ScenarioRunDetailExtension):
    """spot_the_difference hook into :class:`RunDetailResponse.scenario_extras`."""

    extras_model_cls: ClassVar[type[ScenarioRunExtrasBase]] = SpotTheDifferenceRunExtras
    sse_event_classes: ClassVar[tuple[type[BaseModel], ...]] = ()

    def build_extras(
        self,
        events: list[SimulationEvent],
        agents_by_id: dict[str, AgentDetail],  # noqa: ARG002 — protocol-required
        messages: list[ChannelMessage],  # noqa: ARG002 — protocol-required
    ) -> SpotTheDifferenceRunExtras:
        cases = mirror_events(
            events=events,
            event_cls=SpotTheDifferenceCaseStarted,
            mirror_cls=SpotTheDifferenceCaseSummary,
        )
        submission_metadata_by_call_key = _build_call_key_map(events=events)
        return SpotTheDifferenceRunExtras(
            cases=cases,
            submission_metadata_by_call_key=submission_metadata_by_call_key,
            judge_ground_truth_by_call_key=_build_judge_ground_truth_by_call_key(
                cases=cases,
                submission_metadata_by_call_key=submission_metadata_by_call_key,
            ),
        )
