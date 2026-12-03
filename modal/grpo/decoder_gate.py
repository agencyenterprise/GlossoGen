"""The offline gate of the ``counterfactual_info`` decoder, run before a training run.

It scores three sets of player-rounds with the decoder as the loop fits it (grid_decoder.py),
each seed by a decoder fitted on the other seeds:

- held-out: finished games of a trained adapter, from a loop's ``games.jsonl``. The pool is the
  base pool plus these games, as when they are a step's games;
- base: the base pool's own player-rounds, with the base pool as the pool;
- shuffled: the held-out player-rounds with their grids shuffled among them, so that moves and
  grids are unrelated. The pool is the base pool plus these.

The gate passes when the decoder saves at least MIN_HELD_OUT_BITS bits per player-round on the
held-out games and at most MAX_NULL_BITS on the other two; the script exits 1 when it fails.
From the repository root:

    uv run --no-sync python modal/grpo/decoder_gate.py --runs-dir runs/rl_training \\
      --base-pool <pool.jsonl> --ledger <records>/<run>/games.jsonl \\
      --adapter 72 --game-set grpo_eval_step72
"""

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

import numpy as np
from decoder_pool import pool_table
from grid_decoder import (
    DecoderExample,
    DecoderTable,
    cross_fit_bits,
    decoder_examples,
    decoder_table,
    stacked,
)
from loop_services import SCENARIO

from glossogen.models.event import SimulationEnded
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.scenario_contract.scenario_sources import (
    load_configured_scenario_catalog_unless_loaded,
)

MIN_HELD_OUT_BITS = 0.3
MAX_NULL_BITS = 0.02
SHUFFLE_SEED = 0


async def ledger_examples(
    *, runs_dir: Path, ledger: Path, adapter: int, game_set: str
) -> list[DecoderExample]:
    """The player-rounds of the ledger's finished games of ``game_set`` played by ``adapter``."""
    examples: list[DecoderExample] = []
    seen: set[str] = set()
    for line in ledger.read_text().splitlines():
        entry = json.loads(line)
        if entry["adapter"] != adapter or entry["game_set"] != game_set:
            continue
        if entry["run_id"] in seen:
            continue
        seen.add(entry["run_id"])
        log_path = event_log_path(run_dir=runs_dir / entry["run_id"], scenario_name=SCENARIO)
        events = await load_events(log_path=log_path)
        if any(isinstance(event, SimulationEnded) for event in events):
            examples.extend(
                decoder_examples(events=events, run_id=entry["run_id"], seed=entry["seed"])
            )
    return examples


def shuffled_grids(*, examples: list[DecoderExample]) -> list[DecoderExample]:
    """The examples with their grids shuffled among them."""
    grids = [example.grid_items for example in examples]
    random.Random(SHUFFLE_SEED).shuffle(grids)
    return [
        example._replace(grid_items=grid) for example, grid in zip(examples, grids, strict=True)
    ]


def mean_bits(*, base: DecoderTable, scored: DecoderTable) -> float:
    """The mean bits saved per scored player-round, with the base pool plus the scored rows as
    the pool."""
    return float(np.mean(cross_fit_bits(pool=stacked(tables=[base, scored]), scored=scored)))


def report(*, name: str, bits: float, rows: int, passed: bool) -> None:
    """Print one set's result."""
    verdict = "pass"
    if not passed:
        verdict = "FAIL"
    print(f"{name}: {rows} player-rounds, {bits:+.4f} bits per player-round, {verdict}", flush=True)


def main() -> None:
    """Run the three checks and exit 1 when one fails."""
    root = argparse.ArgumentParser(
        description="The offline gate of the counterfactual_info decoder."
    )
    root.add_argument("--runs-dir", required=True, type=Path, help="GlossoGen runs dir")
    root.add_argument("--base-pool", required=True, type=Path, help="the decoder's base pool")
    root.add_argument("--ledger", required=True, type=Path, help="a loop's games.jsonl")
    root.add_argument("--adapter", required=True, type=int, help="the held-out games' adapter")
    root.add_argument("--game-set", required=True, help="the held-out games' set in the ledger")
    arguments = root.parse_args()
    load_configured_scenario_catalog_unless_loaded()
    base = pool_table(path=arguments.base_pool)
    held_out = asyncio.run(
        ledger_examples(
            runs_dir=arguments.runs_dir,
            ledger=arguments.ledger,
            adapter=arguments.adapter,
            game_set=arguments.game_set,
        )
    )
    held_out_table = decoder_table(examples=held_out, items=base.items)
    shuffled_table = decoder_table(examples=shuffled_grids(examples=held_out), items=base.items)
    held_out_bits = mean_bits(base=base, scored=held_out_table)
    base_bits = float(np.mean(cross_fit_bits(pool=base, scored=base)))
    shuffled_bits = mean_bits(base=base, scored=shuffled_table)
    results = [
        ("held-out", held_out_bits, len(held_out), held_out_bits >= MIN_HELD_OUT_BITS),
        ("base", base_bits, len(base.seeds), base_bits <= MAX_NULL_BITS),
        ("shuffled", shuffled_bits, len(held_out), shuffled_bits <= MAX_NULL_BITS),
    ]
    for name, bits, rows, passed in results:
        report(name=name, bits=bits, rows=rows, passed=passed)
    if not all(passed for _, _, _, passed in results):
        print("the gate failed", flush=True)
        sys.exit(1)
    print("the gate passed", flush=True)


if __name__ == "__main__":
    main()
