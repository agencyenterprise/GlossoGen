"""The base pool of the grid decoder: player-rounds of base-model games, in a JSONL file.

The ``counterfactual_info`` reward fits its decoder (grid_decoder.py) on this pool and on the
run's recent steps. A base game is a finished signal_game run with these properties:

- its labels name a run and adapter 0, or ``step=0`` in runs without an ``adapter=`` label;
- it has no ``partner=`` label, or one that names the base model;
- its config has the same board knobs as the training config: the grid size, the counts of
  colours, shapes, fills and words, and ``protocol_help``. A knob that an older run's config
  does not record takes its default.

Build the pool once, before the training run starts, so that the run's own games are not in it.
From the repository root:

    uv run --no-sync python modal/grpo/decoder_pool.py \\
      --runs-dir runs/rl_training --game-config <signal_game config> --out <pool.jsonl>
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from grid_decoder import DecoderExample, DecoderTable, decoder_examples, decoder_table
from grpo_records import BASE_MODEL
from loop_services import SCENARIO
from signal_game_rewards import game_outcome

from glossogen.models.event import SimulationEvent, SimulationStarted
from glossogen.run_storage.event_log_reader import load_events
from glossogen.run_storage.run_file_paths import event_log_path
from glossogen.run_storage.run_labels_file import read_run_labels
from glossogen.scenario_contract.scenario_sources import (
    load_configured_scenario_catalog_unless_loaded,
)
from glossogen.scenarios.signal_game.knobs import SignalGameKnobs

BOARD_KNOBS = (
    "grid_size",
    "colour_count",
    "shape_count",
    "fill_count",
    "word_count",
    "protocol_help",
)


def write_pool(*, path: Path, examples: list[DecoderExample]) -> None:
    """Write the examples to ``path``, one JSON line each."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(example._asdict()) + "\n" for example in examples))


def read_pool(*, path: Path) -> list[DecoderExample]:
    """The examples in the pool file at ``path``."""
    examples: list[DecoderExample] = []
    for line in path.read_text().splitlines():
        entry = json.loads(line)
        examples.append(DecoderExample(**{**entry, "grid_items": tuple(entry["grid_items"])}))
    return examples


def pool_table(*, path: Path) -> DecoderTable:
    """The pool file at ``path`` as a decoder table, its items the items on its grids."""
    examples = read_pool(path=path)
    if not examples:
        raise ValueError(f"{path} holds no player-round")
    items = tuple(sorted({item for example in examples for item in example.grid_items}))
    return decoder_table(examples=examples, items=items)


def knob_value(*, config: dict[str, Any], name: str) -> object:
    """The config's value of a signal_game knob, or the knob's default when it records none."""
    if name in config:
        return config[name]
    field = SignalGameKnobs.model_fields[name]
    if field.is_required():
        raise ValueError(f"the config records no {name}, and the knob has no default")
    return field.default


def same_board(*, config: dict[str, Any], target: dict[str, Any]) -> bool:
    """Whether the two configs have the same board knobs."""
    return all(
        knob_value(config=config, name=name) == knob_value(config=target, name=name)
        for name in BOARD_KNOBS
    )


def played_by_base_model(*, labels: list[str]) -> bool:
    """Whether a run's labels name a training run, adapter 0, and no partner but the base
    model."""
    named = dict(label.split("=", 1) for label in labels if "=" in label)
    if "run" not in named or named.get("partner", BASE_MODEL) != BASE_MODEL:
        return False
    if "adapter" in named:
        return named["adapter"] == "0"
    return named.get("step") == "0"


def base_game_examples(
    *, events: list[SimulationEvent], run_id: str, target: dict[str, Any]
) -> list[DecoderExample]:
    """The game's player-rounds when the game finished on the target's board knobs, else none."""
    started = next(event for event in events if isinstance(event, SimulationStarted))
    if not same_board(config=started.scenario_config, target=target):
        return []
    outcome = game_outcome(events=events)
    if not outcome.finished:
        return []
    return decoder_examples(outcome=outcome, run_id=run_id, seed=started.scenario_config["seed"])


async def base_examples(*, runs_dir: Path, target: dict[str, Any]) -> list[DecoderExample]:
    """The player-rounds of every base game in ``runs_dir`` on the target's board knobs."""
    examples: list[DecoderExample] = []
    for run_dir in sorted((runs_dir / SCENARIO).iterdir()):
        log_path = event_log_path(run_dir=run_dir, scenario_name=SCENARIO)
        if not log_path.exists() or not played_by_base_model(
            labels=read_run_labels(run_dir=run_dir)
        ):
            continue
        events = await load_events(log_path=log_path)
        examples.extend(
            base_game_examples(events=events, run_id=f"{SCENARIO}/{run_dir.name}", target=target)
        )
    return examples


def main() -> None:
    """Build the base pool file from the runs directory."""
    root = argparse.ArgumentParser(
        description="Build the base pool of the counterfactual_info decoder."
    )
    root.add_argument("--runs-dir", required=True, type=Path, help="GlossoGen runs dir")
    root.add_argument("--game-config", required=True, type=Path, help="the training config")
    root.add_argument("--out", required=True, type=Path, help="the pool file to write")
    arguments = root.parse_args()
    load_configured_scenario_catalog_unless_loaded()
    target = json.loads(arguments.game_config.read_text())
    examples = asyncio.run(base_examples(runs_dir=arguments.runs_dir, target=target))
    write_pool(path=arguments.out, examples=examples)
    games = len({example.run_id for example in examples})
    seeds = len({example.seed for example in examples})
    print(f"{arguments.out}: {len(examples)} player-rounds of {games} games on {seeds} seeds")


if __name__ == "__main__":
    main()
