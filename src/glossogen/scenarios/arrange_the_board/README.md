# arrange_the_board

Two players each hold the orders for the other's board. Each board is a grid of
colored shapes, and an order names an object and the cell it must end in. The players
tell each other the orders over a link, and each moves the objects on its own board.

It uses the board of [spot_the_intersection](../spot_the_intersection/README.md): the
same shapes, colors, grid and cell names. A pair that plays both games in
[interleaved_games](../interleaved_games/README.md) needs the same three facts in
each, "green square, F4". In one game they say what a board holds, and in the other
where an object goes.

```bash
VIRTUAL_ENV= uv run --no-sync python -m glossogen run arrange_the_board \
  --model claude-haiku-4-5-20251001 --provider anthropic --runs-dir ./runs \
  --config knobs_default \
  > ./runs/arrange_the_board_stdout.log 2>&1 &
```

## A round

1. Each player reads its own board ("green square at C3") and the orders for its
   partner's board ("green square to F4"). It never reads the orders for its own.
2. The players talk on the link. Every character counts, and fewer is better. There
   is no limit.
3. Each player calls `move_object(shape, color, to_cell)` once per order. An object
   moves at most once, and a move is final. A move to an occupied cell, of an object
   that is not on the board, or of one that has already moved is refused and does not
   use up a move.
4. The round ends once both players have made all their moves. It is won when every
   move was as ordered. The result says how many were, not which.

No two objects on a board have the same color and shape, so an order needs a color, a
shape and a target cell, and nothing about where the object stands. The target cells
are empty when the round starts, so the order of the moves does not matter.

Scoring is deterministic; there is no judge.

## Knobs

`BaseKnobs` supplies `round_count` and the other platform knobs. The scenario adds:

| Knob | Meaning | `knobs_default` |
|---|---|---|
| `seed` | The boards and the orders | 42 |
| `grid_size` | Squares per side of a board | 6 |
| `object_count` | Objects on each board | 8 |
| `order_count` | How many of them have to move | 4 |

## Reading a run

`arrange_the_board_round_started` holds both boards and the orders for each.
`board_object_moved` records each accepted move, and whether it was ordered.

## Limits

A run cannot be resumed or forked, and takes no scheduled agent swaps and no channel
noise. The run page has no panel for the boards.
