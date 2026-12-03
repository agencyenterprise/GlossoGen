"""Knobs for signal_game: grid shape, the items on it, move budget and visibility."""

from enum import StrEnum
from typing import Self

from pydantic import Field, model_validator

from glossogen.scenario_contract.base_knobs import BaseKnobs
from glossogen.scenarios.signal_game.ids import FILLS, PALETTE, SHAPES
from glossogen.scenarios.signal_game.word_list import WORDS


class PartnerFraming(StrEnum):
    """What the system prompt tells a player about who its partner is."""

    UNSPECIFIED = "unspecified"
    HUMAN = "human"
    AI = "ai"


class ProtocolHelp(StrEnum):
    """How much of a move code the system prompt hands both players, from none to a
    whole worked round."""

    NONE = "none"
    HINT = "hint"
    CODE = "code"
    CODE_AND_ROLES = "code_and_roles"
    CODE_ROLES_AND_EXAMPLE = "code_roles_and_example"


class SignalGameKnobs(BaseKnobs):
    """The factors of one embodied-signalling run.

    Each player's grid is ``grid_size`` squares on a side. Each square holds an
    item: a colour from the first ``colour_count`` colours of the palette, and,
    when ``shape_count`` is above 0, a shape from the first ``shape_count``
    shapes, and, when ``fill_count`` is above 0, a fill from the first
    ``fill_count`` fills. With ``word_count`` above 0 each square holds a word
    instead, from the first ``word_count`` words of the vocabulary, and the colour
    knob is not read. A round scores when both players finish on the same item.
    ``moves_per_round`` caps the moves one player makes in a round, and
    ``max_moves_per_call`` the moves one ``move`` call makes.
    ``partner_colours_visible`` shows each player the partner's items too,
    which removes the private information and is the control condition.
    ``move_reasoning`` makes every ``move`` and ``end_round`` call carry one
    sentence on why the player acts that way, logged and never shown to the partner.
    ``partner_framing`` adds one sentence to both players' prompts saying the partner
    is a human or an AI agent, whatever the partner actually is; ``unspecified`` says
    nothing about it.
    ``protocol_help`` adds instructions for signalling with moves to both players'
    prompts: ``hint`` says that moves can carry a code, ``code`` gives a code for
    coloured shapes, ``code_and_roles`` also says which player sends and which
    answers, and ``code_roles_and_example`` also walks through one round.
    ``name_seats`` tells each player whether it is player A or player B.

    ``shape_count``, ``fill_count``, ``word_count`` and ``max_moves_per_call`` default
    to the game played before they were knobs (no shapes, fills or words, 10 steps a
    call), ``partner_framing`` to ``unspecified``, ``protocol_help`` to ``none`` and
    ``name_seats`` to false, so a config recorded without them forks and resumes as that
    game.
    """

    grid_size: int = Field(ge=2, le=5)
    colour_count: int = Field(ge=2, le=len(PALETTE))
    shape_count: int = Field(default=0, ge=0, le=len(SHAPES))
    fill_count: int = Field(default=0, ge=0, le=len(FILLS))
    word_count: int = Field(default=0, ge=0, le=len(WORDS))
    moves_per_round: int = Field(ge=1, le=1000)
    max_moves_per_call: int = Field(default=10, ge=1, le=1000)
    partner_colours_visible: bool
    move_reasoning: bool
    partner_framing: PartnerFraming = Field(default=PartnerFraming.UNSPECIFIED)
    protocol_help: ProtocolHelp = Field(default=ProtocolHelp.NONE)
    name_seats: bool = Field(default=False)
    seed: int

    @model_validator(mode="after")
    def _validate_combinations(self) -> Self:
        """Refuse a debrief channel, compaction, fills on squares without shapes, words
        mixed with shapes, a move code for items other than coloured shapes, and a
        vocabulary too small to fill a grid with different words."""
        if self.postmortem_enabled:
            raise ValueError("postmortem_enabled must be false: a debrief is a channel")
        if self.compaction.enabled:
            raise ValueError(
                "compaction.enabled must be false: the platform's compaction prompt talks "
                "about channels, and this scenario has none"
            )
        if self.fill_count > 0 and self.shape_count == 0:
            raise ValueError("fill_count needs shape_count above 0: a fill is a shape's")
        if self.word_count > 0 and (self.shape_count > 0 or self.fill_count > 0):
            raise ValueError("word_count cannot be combined with shape_count or fill_count")
        code_help = self.protocol_help not in (ProtocolHelp.NONE, ProtocolHelp.HINT)
        if code_help and (self.shape_count == 0 or self.fill_count > 0):
            raise ValueError(
                "protocol_help code, code_and_roles and code_roles_and_example need "
                "coloured shapes without fills: the code sends a colour and a shape"
            )
        if 0 < self.word_count < self.grid_size * self.grid_size:
            raise ValueError(
                "word_count must be at least the number of squares in a grid: each grid "
                "holds different words"
            )
        return self
