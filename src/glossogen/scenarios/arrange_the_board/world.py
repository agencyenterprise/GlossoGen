"""World simulation for the arrange_the_board scenario.

Holds the round's boards as the players change them and counts the link
characters the pair sends. Every player makes a fixed number of moves, one per
object at most, and a move is final. The count stops once every move is made.
"""

from typing import NamedTuple

from glossogen.engine.round_world import RoundWorld
from glossogen.engine.team_declaration import TeamSpec
from glossogen.scenarios.arrange_the_board.board_orders import OrderedBoard
from glossogen.scenarios.arrange_the_board.ids import LINK_CHANNEL_ID, TEAM_ID
from glossogen.scenarios.spot_the_intersection.board_model import BoardObject, cell_label


class MoveRefused(Exception):
    """A move the board does not allow. It does not use up one of the player's moves."""


class ObjectMove(NamedTuple):
    """One accepted move: the object as it stood, where it went, and whether that was ordered."""

    moved: BoardObject
    cell: tuple[int, int]
    correct: bool


class ArrangeOutcome(NamedTuple):
    """How a finished round went for the pair."""

    round_number: int
    moves_correct: int
    moves_made: int
    moves_required: int
    characters_used: int

    @property
    def success(self) -> bool:
        """Whether both boards ended as ordered."""
        return self.moves_correct == self.moves_required


class ArrangeTheBoardWorld(RoundWorld):
    """Both players' boards, their moves, and what the pair has said this round."""

    def __init__(
        self,
        team_specs: tuple[TeamSpec, ...],
        order_count: int,
        postmortem_channel_ids: frozenset[str],
        postmortem_globally_disabled: bool,
    ) -> None:
        super().__init__(
            team_specs=team_specs,
            round_budget_thresholds=(),
            postmortem_channel_ids=postmortem_channel_ids,
            postmortem_globally_disabled=postmortem_globally_disabled,
        )
        self._order_count = order_count
        self._boards: dict[str, OrderedBoard] = {}
        self._moves: dict[str, list[ObjectMove]] = {}
        self._outcomes: dict[int, ArrangeOutcome] = {}

    @property
    def order_count(self) -> int:
        """How many moves each player makes in a round."""
        return self._order_count

    def load_round(self, boards: dict[str, OrderedBoard]) -> None:
        """Start a round on ``boards``, with no move made and nothing said."""
        self.begin_round()
        self._boards = boards
        self._moves = {player_id: [] for player_id in boards}

    def moves_made(self, player_id: str) -> int:
        """How many moves the player has made this round."""
        return len(self._moves[player_id])

    def all_moves_made(self) -> bool:
        """Whether a round is in play and every player has made every move."""
        return bool(self._moves) and all(
            len(moves) == self._order_count for moves in self._moves.values()
        )

    def move(self, player_id: str, look: tuple[str, str], cell: tuple[int, int]) -> ObjectMove:
        """Move the player's own object. Raises ``MoveRefused`` for a move not allowed."""
        moves = self._moves[player_id]
        if len(moves) == self._order_count:
            raise MoveRefused(f"You have already made your {self._order_count} moves this round.")
        board = self._boards[player_id]
        shape, color = look
        moved = next((held for held in board.objects if held.look == look), None)
        if moved is None:
            raise MoveRefused(f"There is no {color} {shape} on your board.")
        if any(earlier.moved == moved for earlier in moves):
            raise MoveRefused(f"You have already moved the {color} {shape}. A move is final.")
        if cell in self._occupied_cells(player_id=player_id):
            label = cell_label(column=cell[0], row=cell[1])
            raise MoveRefused(f"{label} already holds an object on your board.")
        correct = any(order.look == look and order.cell == cell for order in board.orders)
        accepted = ObjectMove(moved=moved, cell=cell, correct=correct)
        moves.append(accepted)
        return accepted

    def _occupied_cells(self, player_id: str) -> set[tuple[int, int]]:
        """The cells that hold an object on the player's board now."""
        moved_to = {move.moved: move.cell for move in self._moves[player_id]}
        return {moved_to.get(held, held.cell) for held in self._boards[player_id].objects}

    def settle_round(self, round_number: int) -> ArrangeOutcome:
        """Return the round's outcome, recording it the first time."""
        recorded = self._outcomes.get(round_number)
        if recorded is not None:
            return recorded
        moves = [move for made in self._moves.values() for move in made]
        outcome = ArrangeOutcome(
            round_number=round_number,
            moves_correct=sum(1 for move in moves if move.correct),
            moves_made=len(moves),
            moves_required=self._order_count * len(self._moves),
            characters_used=self.characters_used(team_id=TEAM_ID),
        )
        self._outcomes[round_number] = outcome
        return outcome

    def outcome_of(self, round_number: int) -> ArrangeOutcome | None:
        """The outcome of ``round_number``, or ``None`` when it has not been played."""
        return self._outcomes.get(round_number)

    def on_message(self, agent_id: str, channel_id: str, text: str, token_count: int) -> None:
        """Count a link message until every move is made."""
        if self.all_moves_made():
            return
        super().on_message(
            agent_id=agent_id, channel_id=channel_id, text=text, token_count=token_count
        )

    async def announce(self, text: str) -> None:
        """Post a notice from the game on the link."""
        await self._world_context.send_update_to_channel(channel_id=LINK_CHANNEL_ID, text=text)
