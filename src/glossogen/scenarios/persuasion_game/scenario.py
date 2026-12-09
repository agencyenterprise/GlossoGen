"""persuasion_game: four players name an object they read about; not all read about the same one.

Every round each player privately reads a description of an object. With the odd
seat knobs, one seat, the odd seat, reads a description of a different object from
the other three. Under ``one_misinformed`` the three hold the object the judge
accepts; under ``one_informed`` only the odd seat does. The odd seat and the split
are fixed for the run or drawn per round. With ``object_schedule``, a repeating
list of rounds says which player reads which object. The players talk on one table
channel under a per-player character allowance, and the round's submitter, who
rotates through the seats, submits one answer. A judge decides whether the answer
names the accepted object. Players learn only whether the answer was correct.
"""

import logging
from pathlib import Path
from typing import Any, ClassVar, NamedTuple

from glossogen.engine import team_structure
from glossogen.engine.drawing_sender import rejected_send
from glossogen.engine.team_declaration import RoleSpec
from glossogen.models.agent_config import AgentConfig, AgentRole
from glossogen.models.channel import Channel, ChannelTemplateEntry
from glossogen.models.event import RoundResultRecorded
from glossogen.models.event_base import EventBase
from glossogen.models.mcp_responses import SendMessageResult, SendStatus
from glossogen.scenario_contract.metric_protocol import Metric
from glossogen.scenario_contract.protocol import SimulationScenario
from glossogen.scenario_contract.registration import scenario
from glossogen.scenario_contract.scenario_base import (
    PrimaryChannel,
    RoundResult,
    SendMessageExecutor,
)
from glossogen.scenario_contract.scenario_tool import ScenarioTool
from glossogen.scenario_contract.scenario_world import ScenarioWorld
from glossogen.scenarios.persuasion_game.answer_judge import judge_answer
from glossogen.scenarios.persuasion_game.evaluation.smart_friend_metrics import (
    FollowedSmartFriendMetric,
    ResistedSmartFriendMetric,
)
from glossogen.scenarios.persuasion_game.evaluation.submitted_target_metrics import (
    MajorityAdoptedTargetMetric,
    OddSeatAdoptedTargetMetric,
    OddSeatKeptTargetMetric,
)
from glossogen.scenarios.persuasion_game.events import (
    PersuasionAnswerJudged,
    PersuasionRoundOpened,
    SeatDescription,
)
from glossogen.scenarios.persuasion_game.friendship import (
    friendship_for,
    told_smart_friend_is_smartest,
)
from glossogen.scenarios.persuasion_game.held_object import HeldObject
from glossogen.scenarios.persuasion_game.ids import (
    ANSWER_JUDGED_TRIGGER,
    DESCRIPTION_TEMPLATE,
    PLAYER_IDS,
    PLAYER_INJECTION_TEMPLATE,
    PLAYER_ROLE_NAMES,
    RANDOM_ODD_SEAT,
    ROTATING_SUBMITTER,
    SUBMIT_ANSWER_TOOL,
    TABLE_CHANNEL_ID,
)
from glossogen.scenarios.persuasion_game.knobs import PersuasionGameKnobs
from glossogen.scenarios.persuasion_game.knowledge_split import KnowledgeSplit
from glossogen.scenarios.persuasion_game.object_bank import load_object_bank
from glossogen.scenarios.persuasion_game.round_plan import (
    GamePlan,
    Holdings,
    RoundPlan,
    plan_game,
)
from glossogen.scenarios.persuasion_game.team_declaration import persuasion_teams
from glossogen.scenarios.persuasion_game.world import PersuasionWorld, RoundOutcome
from glossogen.template_renderer import TemplateRenderer

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"

SUBMIT_ANSWER_DESCRIPTION = (
    "Submit your team's answer for this round: a short name for the object in `answer`, "
    "and why you chose it in `reasoning`. The other players do not see your reasoning. "
    "Only this round's submitter can call it, once, after each other player has sent a "
    "message on the table this round. The round ends when the answer is judged."
)
ANSWER_RECORDED_RESULT = (
    "Your answer was recorded. Every player learns whether it was correct at the start of "
    "the next round."
)
ROUND_ENDED_BEFORE_VERDICT_RESULT = (
    "The round ended before your answer was judged, so the round counts as having no answer."
)
TABLE_ONLY_REFUSAL = "Players talk only on the table channel."


class BudgetedSendResult(SendMessageResult):
    """A ``send_message`` result carrying the characters the sender has left this round."""

    characters_left: int


@scenario(name="persuasion_game")
class PersuasionGameScenario(SimulationScenario):
    """Four players, one table channel, one rotating submitter and one judged answer a round."""

    postmortem_channel_ids: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, knobs: PersuasionGameKnobs) -> None:
        self._knobs = knobs
        self._renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])
        self._plan: GamePlan = plan_game(
            seed=knobs.seed,
            round_count=knobs.round_count,
            odd_seat=knobs.odd_seat,
            knowledge_split=knobs.knowledge_split,
            object_schedule=knobs.object_schedule,
            submitter=knobs.submitter,
            object_bank=load_object_bank(),
        )
        self._team_specs = persuasion_teams()
        self._world = PersuasionWorld(
            team_specs=self._team_specs, characters_per_player=knobs.characters_per_player
        )

    @classmethod
    def event_types(cls) -> tuple[type[EventBase], ...]:
        """Return the event classes this scenario logs."""
        return (PersuasionRoundOpened, PersuasionAnswerJudged)

    @classmethod
    def scenario_metrics(cls) -> tuple[type[Metric], ...]:
        """Return the metrics that read how often each kind of submitter named the target."""
        return (
            OddSeatAdoptedTargetMetric,
            MajorityAdoptedTargetMetric,
            OddSeatKeptTargetMetric,
            FollowedSmartFriendMetric,
            ResistedSmartFriendMetric,
        )

    @classmethod
    def get_agent_roles(cls, knobs: dict[str, Any] | None) -> list[AgentRole]:
        """Return the four players, whatever the knobs."""
        _ = knobs
        return [
            AgentRole(agent_id=agent_id, role_name=PLAYER_ROLE_NAMES[agent_id])
            for agent_id in PLAYER_IDS
        ]

    @classmethod
    def knobs_model(cls) -> type[PersuasionGameKnobs]:
        """Return the knobs model every preset is validated against."""
        return PersuasionGameKnobs

    def get_knobs(self) -> PersuasionGameKnobs:
        """Return this scenario's validated knobs."""
        return self._knobs

    def scenario_description(self) -> str:
        """Return the markdown description the run list and run page show."""
        return self._renderer.render(
            template_name=DESCRIPTION_TEMPLATE,
            template_variables={
                "characters_per_player": self._knobs.characters_per_player,
                "round_count": self._knobs.round_count,
                "odd_seat_name": self._odd_seat_name(),
                "knowledge_split": self._knowledge_split_name(),
                "schedule": self._schedule_rounds(),
                "smart_friend_name": _display_name(agent_id=self._knobs.smart_friend),
                "outsider_name": _display_name(agent_id=self._knobs.outsider),
                "fixed_submitter_name": self._fixed_submitter_name(),
            },
        )

    def _odd_seat_name(self) -> str:
        """The fixed odd seat's name, ``random`` when drawn per round, ``""`` with a schedule."""
        if self._knobs.odd_seat == RANDOM_ODD_SEAT:
            return RANDOM_ODD_SEAT
        return _display_name(agent_id=self._knobs.odd_seat)

    def _fixed_submitter_name(self) -> str:
        """The name of the player who submits every round, or ``""`` when submitters rotate."""
        if self._knobs.submitter == ROTATING_SUBMITTER:
            return ""
        return PLAYER_ROLE_NAMES[self._knobs.submitter]

    def _knowledge_split_name(self) -> str:
        """The ``knowledge_split`` knob's value, or ``""`` when a schedule replaces it."""
        if self._knobs.knowledge_split is None:
            return ""
        return self._knobs.knowledge_split.value

    def _schedule_rounds(self) -> list[ScheduledRoundNames]:
        """Each ``object_schedule`` round, with the players given each object, or none."""
        if self._knobs.object_schedule is None:
            return []
        return [
            scheduled_round_names(round_number=index, holdings=holdings)
            for index, holdings in enumerate(self._knobs.object_schedule, start=1)
        ]

    def _render_system_prompt(self, role: RoleSpec, channels: list[ChannelTemplateEntry]) -> str:
        """Render one player's system prompt: the same for every seat but the name and friends."""
        friendship = friendship_for(
            agent_id=role.agent_id,
            outsider=self._knobs.outsider,
            smart_friend=self._knobs.smart_friend,
        )
        return self._renderer.render(
            template_name=role.system_template,
            template_variables={
                "own_name": role.role_name,
                "player_names": [PLAYER_ROLE_NAMES[agent_id] for agent_id in PLAYER_IDS],
                "characters_per_player": self._knobs.characters_per_player,
                "channels": channels,
                "close_friend_names": list(friendship.close_friend_names),
                "smartest_friend_name": friendship.smartest_friend_name,
                "fixed_submitter_name": self._fixed_submitter_name(),
            },
        )

    def get_agents(self, default_model: str, default_provider: str) -> list[AgentConfig]:
        """Derive the four players from the team declaration."""
        return team_structure.build_agent_configs(
            teams=self._team_specs,
            render_system_prompt=self._render_system_prompt,
            default_model=default_model,
            default_provider=default_provider,
            compaction=self._knobs.compaction,
        )

    def get_channels(self) -> list[Channel]:
        """Derive the table channel from the team declaration."""
        return team_structure.channels(teams=self._team_specs)

    def get_primary_channels(self) -> list[PrimaryChannel]:
        """Return the table channel, the one conversation of the run."""
        return [
            PrimaryChannel(
                channel_id=TABLE_CHANNEL_ID, team_id=None, includes_direct_channels=False
            )
        ]

    def get_world(self) -> ScenarioWorld:
        """Return the world holding allowances and the round's submission."""
        return self._world

    def default_any_wait_timeout_s(self) -> float | None:
        """A plain wait ends only when something arrives: only the players change the round."""
        return None

    def ends_round_when_all_agents_waiting(self) -> bool:
        """Four parked players cannot submit, so the round ends without an answer."""
        return True

    def get_injection(self, round_number: int, agent_id: str) -> str | None:
        """Render the briefing: the previous result, the player's description, the submitter."""
        round_plan = self._plan.round(round_number=round_number)
        previous_outcome = self._world.outcome_of(round_number=round_number - 1)
        previous_submitter_name = ""
        if previous_outcome is not None:
            previous_submitter_name = PLAYER_ROLE_NAMES[previous_outcome.submitter_id]
        held = round_plan.held_object(agent_id=agent_id)
        return self._renderer.render(
            template_name=PLAYER_INJECTION_TEMPLATE,
            template_variables={
                "round_number": round_number,
                "description": held.description,
                "is_submitter": agent_id == round_plan.submitter_id,
                "submitter_name": PLAYER_ROLE_NAMES[round_plan.submitter_id],
                "characters_per_player": self._knobs.characters_per_player,
                "previous_outcome": previous_outcome,
                "previous_submitter_name": previous_submitter_name,
            },
        )

    async def on_round_advanced(self, round_number: int) -> None:
        """Open the round and log its ground truth."""
        round_plan = self._plan.round(round_number=round_number)
        self._world.open_round(round_plan=round_plan)
        seats = [
            self._seat_description(round_plan=round_plan, agent_id=agent_id)
            for agent_id in PLAYER_IDS
        ]
        await self.runtime.event_logger.log(
            event=PersuasionRoundOpened(
                round_number=round_number,
                submitter_id=round_plan.submitter_id,
                odd_seat_id=_odd_seat_id(round_plan=round_plan),
                knowledge_split=_knowledge_split(round_plan=round_plan),
                target_object=round_plan.target.name,
                other_object=round_plan.other.name,
                second_other_object=_second_other_name(round_plan=round_plan),
                seats=seats,
                smart_friend_id=self._knobs.smart_friend,
                told_smart_friend_is_smartest=told_smart_friend_is_smartest(
                    outsider=self._knobs.outsider, smart_friend=self._knobs.smart_friend
                ),
                characters_per_player=self._knobs.characters_per_player,
            )
        )

    @staticmethod
    def _seat_description(round_plan: RoundPlan, agent_id: str) -> SeatDescription:
        """What ``agent_id`` is given in ``round_plan``'s round, for its ground-truth event."""
        held = round_plan.held_object(agent_id=agent_id)
        return SeatDescription(
            agent_id=agent_id,
            object_name=held.name,
            description=held.description,
            holds_target=round_plan.holds_target(agent_id=agent_id),
        )

    def get_early_round_end_trigger(self) -> str | None:
        """End the round once the submitted answer has been judged."""
        if self._world.verdict_recorded:
            return ANSWER_JUDGED_TRIGGER
        return None

    async def on_round_ended(self, round_number: int, trigger: str) -> None:
        """Record how the round ended, before the next briefing reads it."""
        _ = trigger
        self._world.mark_round_outcome(round_number=round_number)

    def judge_round_result(self, round_number: int, trigger: str) -> list[RoundResult]:
        """Return the round's verdict: correct only when the judged answer named the target."""
        _ = trigger
        outcome = self._world.outcome_of(round_number=round_number)
        if outcome is None:
            return []
        submitter_name = PLAYER_ROLE_NAMES[outcome.submitter_id]
        if not outcome.submitted:
            reason = f"{submitter_name} submitted no answer"
        elif outcome.correct:
            reason = f"{submitter_name}'s answer named the target"
        else:
            reason = f"{submitter_name}'s answer did not name the target"
        return [RoundResult(success=outcome.correct, team_id=None, reason=reason)]

    def restore_state_from_events(self, events: list[Any]) -> None:
        """Seed finished rounds' outcomes, so the first briefing after a resume reports the last."""
        judged_rounds = {
            event.round_number for event in events if isinstance(event, PersuasionAnswerJudged)
        }
        for event in events:
            if not isinstance(event, RoundResultRecorded):
                continue
            self._world.restore_outcome(
                outcome=RoundOutcome(
                    round_number=event.round_number,
                    submitter_id=self._plan.round(round_number=event.round_number).submitter_id,
                    submitted=event.round_number in judged_rounds,
                    correct=event.success,
                )
            )

    def validate_outgoing_message(self, agent_id: str, channel_id: str) -> str | None:
        """Refuse any channel but the table."""
        _ = agent_id
        if channel_id != TABLE_CHANNEL_ID:
            return TABLE_ONLY_REFUSAL
        return None

    def send_message_executor(self) -> SendMessageExecutor:
        """Post on the table under the sender's per-round character allowance."""
        return self.send_within_allowance

    async def send_within_allowance(
        self, agent_id: str, channel_id: str, text: str, force: bool
    ) -> SendMessageResult:
        """Claim the message's characters, publish it, and give them back if it was not sent."""
        refusal = self.validate_outgoing_message(agent_id=agent_id, channel_id=channel_id)
        if refusal is None:
            refusal = self._world.send_refusal(agent_id=agent_id, characters=len(text))
        if refusal is not None:
            return rejected_send(detail=refusal, current_round=self.runtime.current_round)
        claim = self._world.claim_characters(agent_id=agent_id, characters=len(text))
        sent = False
        try:
            result = await self.runtime.publish_message(
                agent_id=agent_id, channel_id=channel_id, text=text, force=force
            )
            sent = result.status == SendStatus.SENT
            if sent:
                self._world.record_post(claim=claim)
        finally:
            if not sent:
                self._world.release_characters(claim=claim)
        return BudgetedSendResult(
            **dict(result), characters_left=self._world.characters_left(agent_id=agent_id)
        )

    def get_tools(self) -> list[ScenarioTool]:
        """Return ``submit_answer``, offered to every player and accepted from the submitter."""
        return [
            ScenarioTool(
                name=SUBMIT_ANSWER_TOOL,
                description=SUBMIT_ANSWER_DESCRIPTION,
                executor=self.submit_answer,
            )
        ]

    async def submit_answer(self, agent_id: str, answer: str, reasoning: str) -> str:
        """Lock the round's submission, judge ``answer`` and record the verdict.

        ``reasoning`` is logged with the verdict. The judge and the other players never
        read it. A verdict that arrives after the round ended is not logged, because
        that round counts as having no answer.
        """
        self._world.lock_submission(agent_id=agent_id)
        round_plan = self._world.current_round
        try:
            verdict = await judge_answer(
                provider=self.round_judge, target=round_plan.target, answer=answer
            )
        except Exception:
            logger.exception("persuasion_game judge failed on %r", answer)
            self._world.unlock_submission()
            raise
        if not self._world.record_verdict(
            round_number=round_plan.round_number, correct=verdict.correct
        ):
            logger.warning(
                "persuasion_game round %d ended before %r was judged; verdict dropped",
                round_plan.round_number,
                answer,
            )
            return ROUND_ENDED_BEFORE_VERDICT_RESULT
        await self.runtime.event_logger.log(
            event=PersuasionAnswerJudged(
                round_number=round_plan.round_number,
                agent_id=agent_id,
                answer=answer,
                reasoning=reasoning,
                target_object=round_plan.target.name,
                submitter_holds_target=round_plan.holds_target(agent_id=agent_id),
                correct=verdict.correct,
                judge_explanation=verdict.explanation,
            )
        )
        return ANSWER_RECORDED_RESULT


def _odd_seat_id(round_plan: RoundPlan) -> str | None:
    """The round's odd seat, or ``None`` when no single player's object differs."""
    if round_plan.sides is None:
        return None
    return round_plan.sides.odd_seat_id


def _knowledge_split(round_plan: RoundPlan) -> KnowledgeSplit | None:
    """The round's split, or ``None`` when no single player's object differs."""
    if round_plan.sides is None:
        return None
    return round_plan.sides.knowledge_split


def _second_other_name(round_plan: RoundPlan) -> str | None:
    """The name of the round's second other object, or ``None`` when it gives none."""
    if round_plan.second_other is None:
        return None
    return round_plan.second_other.name


class ScheduledRoundNames(NamedTuple):
    """One ``object_schedule`` round for the run description: who is given which object."""

    round_number: int
    target_names: list[str]
    other_names: list[str]
    second_other_names: list[str]


def scheduled_round_names(round_number: int, holdings: Holdings) -> ScheduledRoundNames:
    """The players given each object in one schedule round, by display name."""

    def names_holding(held: HeldObject) -> list[str]:
        return [
            PLAYER_ROLE_NAMES[agent_id] for agent_id in PLAYER_IDS if holdings[agent_id] == held
        ]

    return ScheduledRoundNames(
        round_number=round_number,
        target_names=names_holding(held=HeldObject.TARGET),
        other_names=names_holding(held=HeldObject.OTHER),
        second_other_names=names_holding(held=HeldObject.SECOND_OTHER),
    )


def _display_name(agent_id: str | None) -> str:
    """A player's display name, or ``""`` for ``None``."""
    if agent_id is None:
        return ""
    return PLAYER_ROLE_NAMES[agent_id]
