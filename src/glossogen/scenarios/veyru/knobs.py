"""Configuration knobs for the Veyru stabilization scenario.

Controls the per-round time budget, case shuffling seed, round count,
postmortem discussion, two-team mode, observer swap timing, swap
announcement, post-swap postmortem availability, intern observer mode, the
LLM judge, and whether the agents send text or canvas drawings.
"""

from pydantic import Field, model_validator

from glossogen.engine.canvas_link import CanvasCharge, LinkMedium, check_canvas_charge
from glossogen.engine.drawing_sender import MAX_CANVAS_SIDE
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_model_settings import JudgeModelSettings
from glossogen.scenario_contract.base_knobs import BaseKnobs

NO_TIME_BUDGET = -1
"""The ``round_time_budget_seconds`` value that sets no budget."""


class VeyruKnobs(BaseKnobs):
    """Configuration knobs for the Veyru stabilization scenario.

    ``round_time_budget_seconds`` is the fixed per-round budget applied to
    every case: every character sent on the comm link costs one simulated
    second, and if the running total exceeds the budget the Veyru
    collapses. ``NO_TIME_BUDGET`` (``-1``) sets no budget, so no Veyru
    collapses for what its team sends; only a canvas run accepts it.
    ``seed`` controls the random shuffle of failure motifs into round cases.
    ``postmortem_enabled``
    controls whether a shared discussion phase follows each round.
    ``two_teams`` is an opt-in toggle that runs two isolated observer/
    stabilization engineer teams in parallel on identical cases each round.
    ``swap_round`` (only meaningful when ``two_teams`` is true) is the last
    round before the two teams' field observers are swapped between teams.
    ``announce_swap`` controls whether agents are explicitly notified that
    a swap happened (both in their next-round injection and via a channel
    system update). ``postmortem_after_swap`` controls whether the
    postmortem channel remains available after the swap (reused by intern
    mode to control intern postmortem access after takeover).
    ``postmortem_disabled_at_start`` disables the postmortem phase from
    the very first round; used by the replace-agent flow to drop the
    postmortem channel for the rest of a resumed simulation.
    ``intern_enabled`` is an opt-in toggle (single-team only) that adds a
    silent intern observer who joins the link at ``intern_join_round``,
    observes the field observer work, then replaces the field observer at
    ``intern_takeover_round``. When intern mode is enabled, every
    ``stabilize_veyru`` tool call is broadcast to the entire link channel
    (args + result) so the intern can observe the protocol.
    ``judge_model`` and ``judge_provider`` specify the LLM used to evaluate
    whether stabilization actions match the Veyru's needs.
    ``channel_noise_level`` is the per-character drop probability applied
    to messages on the link channel(s) only (postmortem stays clean). At
    ``0.0`` the channel is lossless (current behavior); at ``1.0`` every
    character is dropped. ``noise_replacement_mode`` selects what each
    dropped character becomes: ``mask`` replaces it with ``_`` so agents can
    see where loss occurred (erasure channel), ``random_letter`` replaces it
    with a different random letter leaving no marker (substitution channel).
    ``easy_round_numbers`` is the set of round numbers forced to a single
    priority-<=2 failure motif (single-stage warmup cases). Every other
    round draws 1-5 motifs from the full pool. Set to an empty list to
    disable the warmup constraint entirely.
    ``link_medium`` sets what the agents send on the comm link during a round:
    text (``text``), or drawings on a ``canvas_width`` x ``canvas_height``
    canvas (``canvas``), which the other agent receives as an image. Under
    ``canvas`` a drawing costs one simulated second per pixel where a message
    costs one per character, channel noise is off, and the intern is off.
    ``canvas_charge`` sets how many pixels a drawing costs: the pixels it paints
    (``painted_pixels``), the area of its bounding box, the smallest rectangle
    that holds every pixel it paints (``bounding_box``), or the area of the
    whole canvas (``canvas_area``). A text run sets ``painted_pixels``.
    ``postmortem_medium`` sets what the agents send on the discussion channel
    in the discussion phase: text (``text``), or drawings on the same canvas
    (``canvas``), which cost nothing. ``canvas`` needs ``link_medium`` set to
    ``canvas`` and a run with a discussion phase.
    """

    judge_model: str
    judge_provider: Provider
    judge_model_settings: JudgeModelSettings = JudgeModelSettings()
    round_time_budget_seconds: int
    seed: int
    two_teams: bool
    swap_round: int | None
    announce_swap: bool
    postmortem_after_swap: bool
    intern_enabled: bool
    intern_join_round: int | None
    intern_takeover_round: int | None
    easy_round_numbers: frozenset[int]
    link_medium: LinkMedium
    postmortem_medium: LinkMedium
    canvas_charge: CanvasCharge
    canvas_width: int = Field(ge=1, le=MAX_CANVAS_SIDE)
    canvas_height: int = Field(ge=1, le=MAX_CANVAS_SIDE)

    @model_validator(mode="after")
    def _validate_budget(self) -> "VeyruKnobs":
        if self.round_time_budget_seconds == NO_TIME_BUDGET:
            if self.link_medium != LinkMedium.CANVAS:
                raise ValueError(
                    f"round_time_budget_seconds={NO_TIME_BUDGET} (no budget) needs "
                    f"link_medium={LinkMedium.CANVAS.value!r}: the text prompts charge every "
                    "character against a budget"
                )
            return self
        if self.round_time_budget_seconds <= 0:
            raise ValueError(
                f"round_time_budget_seconds must be > 0, or {NO_TIME_BUDGET} for no budget "
                f"(got {self.round_time_budget_seconds})"
            )
        return self

    @model_validator(mode="after")
    def _validate_canvas(self) -> "VeyruKnobs":
        if self.link_medium != LinkMedium.CANVAS:
            return self
        if self.channel_noise_level > 0:
            raise ValueError(
                "channel noise corrupts characters, and a canvas run sends drawings, so "
                f"link_medium={LinkMedium.CANVAS.value!r} needs channel_noise_level=0 "
                f"(got channel_noise_level={self.channel_noise_level})"
            )
        if self.intern_enabled:
            raise ValueError(
                f"link_medium={LinkMedium.CANVAS.value!r} needs intern_enabled=false: the "
                "intern's prompt describes a text link"
            )
        return self

    @model_validator(mode="after")
    def _validate_canvas_charge(self) -> "VeyruKnobs":
        check_canvas_charge(link_medium=self.link_medium, canvas_charge=self.canvas_charge)
        return self

    @model_validator(mode="after")
    def _validate_canvas_postmortem(self) -> "VeyruKnobs":
        if self.postmortem_medium != LinkMedium.CANVAS:
            return self
        if self.link_medium != LinkMedium.CANVAS:
            raise ValueError(
                f"postmortem_medium={LinkMedium.CANVAS.value!r} needs "
                f"link_medium={LinkMedium.CANVAS.value!r}: the discussion phase draws on the "
                f"canvas of the round (got link_medium={self.link_medium.value!r})"
            )
        if not self.postmortem_enabled or self.postmortem_disabled_at_start:
            raise ValueError(
                f"postmortem_medium={LinkMedium.CANVAS.value!r} needs a discussion phase: set "
                "postmortem_enabled=true and postmortem_disabled_at_start=false "
                f"(got postmortem_enabled={self.postmortem_enabled}, "
                f"postmortem_disabled_at_start={self.postmortem_disabled_at_start})"
            )
        return self

    @model_validator(mode="after")
    def _validate_swap_round(self) -> "VeyruKnobs":
        if self.swap_round is None:
            return self
        if not self.two_teams:
            raise ValueError("swap_round requires two_teams=true")
        if self.swap_round < 1 or self.swap_round >= self.round_count:
            raise ValueError(
                f"swap_round must satisfy 1 <= swap_round < round_count "
                f"(got swap_round={self.swap_round}, round_count={self.round_count})"
            )
        return self

    @model_validator(mode="after")
    def _validate_postmortem_after_swap(self) -> "VeyruKnobs":
        if self.postmortem_after_swap and not self.postmortem_enabled:
            raise ValueError(
                "postmortem_after_swap=true requires postmortem_enabled=true "
                "(the post-swap knob controls how the postmortem channel is handled "
                "across the boundary, so it has no effect when the postmortem is off)."
            )
        return self

    @model_validator(mode="after")
    def _validate_intern_mode(self) -> "VeyruKnobs":
        if not self.intern_enabled:
            if self.intern_join_round is not None or self.intern_takeover_round is not None:
                raise ValueError(
                    "intern_join_round and intern_takeover_round must be null "
                    "when intern_enabled=false"
                )
            return self
        if self.two_teams:
            raise ValueError("intern_enabled=true requires two_teams=false")
        if self.intern_join_round is None or self.intern_takeover_round is None:
            raise ValueError(
                "intern_enabled=true requires both intern_join_round and "
                "intern_takeover_round to be set"
            )
        if self.intern_join_round < 1:
            raise ValueError(f"intern_join_round must be >= 1 (got {self.intern_join_round})")
        if self.intern_takeover_round <= self.intern_join_round:
            raise ValueError(
                f"intern_takeover_round must be greater than intern_join_round "
                f"(got intern_join_round={self.intern_join_round}, "
                f"intern_takeover_round={self.intern_takeover_round})"
            )
        if self.intern_takeover_round > self.round_count:
            raise ValueError(
                f"intern_takeover_round must be <= round_count "
                f"(got intern_takeover_round={self.intern_takeover_round}, "
                f"round_count={self.round_count})"
            )
        return self
