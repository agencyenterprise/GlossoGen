"""An LLM judge that marks the signal_game rounds in which one player read the other's code.

The judge reads one game at a time: a text record of every round, with the play of each round in
which a player made moves beyond the shortest path to its final square. It returns a verdict for
each of those rounds. A round is a read when one player's moves stood for an item or part of one,
the other player took them to mean that item, and went to it.
"""

from pathlib import Path
from typing import Literal

import aiofiles
import aiofiles.os
from pydantic import BaseModel
from pydantic_ai.exceptions import UnexpectedModelBehavior
from tenacity import retry, retry_if_exception_type, stop_after_attempt

from glossogen.llm.provider import LLMMessage, LLMProvider
from glossogen.models.event import LLMResponseReceived, SimulationEvent
from glossogen.scenarios.signal_game.events import (
    SignalGameMoveMade,
    SignalGameRoundResolved,
    SignalGameRoundStarted,
)
from glossogen.template_renderer import TemplateRenderer

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
SYSTEM_TEMPLATE = "read_judge_system.jinja"
READS_FILE = "read_judge.json"
THINKING_CHARS = 1500
TEXT_CHARS = 600
PLAYERS = ("player_a", "player_b")
JUDGE_ATTEMPTS = 3
"""How many times the judge is called on one game whose answers do not fit ``GameReads``. The step
stops after the last failed call."""


class RoundRead(BaseModel):
    """The judge's verdict on one round."""

    round_number: int
    sender: Literal["player_a", "player_b", "none"]
    what_the_moves_stood_for: str
    how_the_reader_read_them: str
    read: bool


class GameReads(BaseModel):
    """The judge's verdicts on every round of a game whose play the record lists."""

    rounds: list[RoundRead]


def grid_text(*, grid: list[list[str]]) -> str:
    """A grid as one line, rows split by ``/`` and squares by ``|``."""
    return " / ".join(" | ".join(row) for row in grid)


def extra_moves(
    *, started: SignalGameRoundStarted, resolved: SignalGameRoundResolved, player: str
) -> int:
    """The player's moves in the round beyond the shortest path from its start to its final
    square."""
    start = started.start_squares[player]
    end = resolved.final_squares[player]
    shortest = abs(start[0] - end[0]) + abs(start[1] - end[1])
    return resolved.moves_used[player] - shortest


def round_header(
    *,
    started: SignalGameRoundStarted,
    resolved: SignalGameRoundResolved,
    moves: list[SignalGameMoveMade],
) -> list[str]:
    """The round's result, and each player's grid, start, moves and final item."""
    result = "missed"
    if resolved.success:
        result = "SCORED"
    lines = [f"## Round {started.round_number}: {result}"]
    for player in PLAYERS:
        start = started.start_squares[player]
        trace = " ".join(move.direction for move in moves if move.agent_id == player)
        if trace == "":
            trace = "none"
        extra = extra_moves(started=started, resolved=resolved, player=player)
        lines.append(
            f"- {player} grid: {grid_text(grid=started.grids[player])}; "
            f"start r{start[0]}c{start[1]}; moves ({resolved.moves_used[player]}, {extra} extra): "
            f"{trace}; finished on {resolved.final_colours[player]}"
        )
    return lines


def response_lines(*, response: LLMResponseReceived) -> list[str]:
    """A response's thinking and text, each cut to its length limit."""
    lines: list[str] = []
    thinking = (response.thinking or "").strip()
    if thinking != "":
        cut = thinking[:THINKING_CHARS]
        if len(thinking) > THINKING_CHARS:
            cut += f" [... {len(thinking) - THINKING_CHARS} more characters]"
        lines.append(f"  [{response.agent_id} thinks] {cut}")
    text = (response.text or "").strip()
    if text != "":
        lines.append(f"  [{response.agent_id} writes] {text[:TEXT_CHARS]}")
    return lines


def play_lines(*, events: list[SimulationEvent]) -> list[str]:
    """A round's moves, thinking and text in the order they happened."""
    lines = ["Play, in order:"]
    for event in events:
        if isinstance(event, LLMResponseReceived):
            lines.extend(response_lines(response=event))
        elif isinstance(event, SignalGameMoveMade):
            row, column = event.to_square
            lines.append(f"  [{event.agent_id} moves {event.direction} to r{row}c{column}]")
    return lines


def rounds_with_play(*, events: list[SimulationEvent]) -> list[int]:
    """The resolved rounds in which either player made extra moves: the rounds the judge
    judges."""
    started = {e.round_number: e for e in events if isinstance(e, SignalGameRoundStarted)}
    return [
        event.round_number
        for event in events
        if isinstance(event, SignalGameRoundResolved)
        and any(
            extra_moves(started=started[event.round_number], resolved=event, player=player) > 0
            for player in PLAYERS
        )
    ]


def game_record(*, events: list[SimulationEvent]) -> str:
    """The text the judge reads: each resolved round's header, and the play of each round in
    which a player made extra moves."""
    judged = set(rounds_with_play(events=events))
    lines: list[str] = []
    for resolved in [e for e in events if isinstance(e, SignalGameRoundResolved)]:
        number = resolved.round_number
        in_round = [e for e in events if e.round_number == number]
        started = next(e for e in in_round if isinstance(e, SignalGameRoundStarted))
        moves = [e for e in in_round if isinstance(e, SignalGameMoveMade)]
        lines.extend(round_header(started=started, resolved=resolved, moves=moves))
        if number in judged:
            lines.extend(play_lines(events=in_round))
        lines.append("")
    return "\n".join(lines)


def system_prompt(*, events: list[SimulationEvent]) -> str:
    """The judge's instructions; they mention per-player orders when the game dealt them."""
    own_orders = any(
        isinstance(event, SignalGameRoundStarted) and event.colour_orders is not None
        for event in events
    )
    renderer = TemplateRenderer(prompts_dirs=[PROMPTS_DIR])
    return renderer.render(
        template_name=SYSTEM_TEMPLATE,
        template_variables={"own_orders": own_orders, "thinking_chars": THINKING_CHARS},
    )


@retry(
    retry=retry_if_exception_type(UnexpectedModelBehavior),
    stop=stop_after_attempt(JUDGE_ATTEMPTS),
    reraise=True,
)
async def judge_game(*, events: list[SimulationEvent], provider: LLMProvider) -> GameReads:
    """The judge's verdicts on the game's rounds with extra moves. A call whose answer does not
    fit ``GameReads`` is sent again, up to ``JUDGE_ATTEMPTS`` calls."""
    return await provider.generate_structured(
        system_prompt=system_prompt(events=events),
        messages=[LLMMessage(role="user", content=game_record(events=events))],
        output_schema=GameReads,
    )


async def saved_reads(*, run_dir: Path) -> GameReads | None:
    """The verdicts saved in the game's run dir, or None when the judge has not read the game."""
    path = run_dir / READS_FILE
    if not await aiofiles.os.path.exists(path):
        return None
    async with aiofiles.open(path) as handle:
        return GameReads.model_validate_json(await handle.read())


async def game_reads(
    *, run_dir: Path, events: list[SimulationEvent], provider: LLMProvider
) -> GameReads:
    """The verdicts saved in the game's run dir; otherwise the judge's verdicts, saved there, so
    that a resumed step pays the same rounds."""
    saved = await saved_reads(run_dir=run_dir)
    if saved is not None:
        return saved
    reads = await judge_game(events=events, provider=provider)
    async with aiofiles.open(run_dir / READS_FILE, mode="w") as handle:
        await handle.write(reads.model_dump_json(indent=2))
    return reads


def read_rounds(*, events: list[SimulationEvent], reads: GameReads) -> frozenset[int]:
    """The rounds the judge marked as reads, among the rounds it was asked to judge."""
    judged = set(rounds_with_play(events=events))
    return frozenset(
        verdict.round_number
        for verdict in reads.rounds
        if verdict.read and verdict.round_number in judged
    )
