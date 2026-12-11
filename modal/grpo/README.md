# `modal/grpo/` — reinforcement learning on signal_game

With the code in this folder, you can train a model by reinforcement learning on signal_game,
with GRPO and a LoRA adapter. The loop that plays the games runs on your machine. A backend
serves the model to the games and trains its LoRA adapter. `--backend` chooses the backend:

| Backend | Model | Where it serves and trains |
| --- | --- | --- |
| `modal` | Qwen3.8-27B | the Modal app in `grpo_app.py`: a vLLM server, and a trainer on one GPU |
| `spindle` | the model that the Spindle server serves, such as GLM-5.3-Flash | a Spindle server: its SGLang sampler, and its trainer through the Tinker API |

[Training a model with RL](../../docs/rl-training.md) gives the commands for a training run on
each backend and the results of our runs.

| File | What it holds |
| --- | --- |
| `grpo_app.py` | The Modal app: the trainer, and the vLLM server that serves each new adapter |
| `adapter_loader.py` | The policy server's loader: load an adapter, then unload the ones that a request does not keep |
| `trained_adapters.py` | The games that each saved adapter trained on, so that a step trains on its games once |
| `grpo_training.py` | The GRPO loss with its capped importance ratio, the LoRA setup, and saving and loading an adapter |
| `grpo_records.py` | The records that the loop and the trainer exchange, and the base model's name |
| `grpo_loop.py` | The loop's command line, the backend choice, and the order of a step: load an adapter, play games, train, record |
| `loop_services.py` | The `Backend` interface that the loop calls, the run's local folders, and the launcher that runs `glossogen run` |
| `modal_backend.py` | The `modal` backend: the Modal app's policy server, its control Dict, its trainer and its volume |
| `spindle_backend.py` | The `spindle` backend: a Spindle server's OpenAI route for the games, and its Tinker trainer |
| `spindle_batch.py` | A step's batch as Tinker data for the `importance_sampling` loss, the logprob check and ratio cap before the update, and the step's metrics |
| `spindle_records.py` | A spindle run's settings and each adapter's `tinker://` paths, in the run's folder of the records dir |
| `loop_runner_app.py` | A Modal app that runs one `grpo_loop.py` command in a CPU container and keeps the command's runs, records and log on a Modal volume |
| `game_sets.py` | A step's or a test's games: their seed configs, logs and labels, played a few at a time |
| `game_ledger.py` | The games that ended, which a resumed step reuses, and the games that were playing when the loop stopped |
| `step_batch.py` | A step's finished games, their advantages, and the training batch |
| `loop_records.py` | The lines of `steps.jsonl` and `eval.jsonl` |
| `partner.py` | The frozen partner: the model of a seat that does not train |
| `adapter_names.py` | The model name under which the modal policy server plays an adapter, and the adapter's path on the volume |
| `base_model_partner.json` | A partner file that puts the base model in `player_b` |
| `signal_game_rewards.py` | The signal_game rewards, `win`, `first_item` and `read_win` |
| `read_judge.py` | The LLM judge that marks each round in which one player read the other's code, the game record it reads, and its verdicts saved in each game's run dir; its instructions are `prompts/read_judge_system.jinja` |
| `first_item_baselines.py` | The random-square and start-square baselines of `first_item`, per step |
| `token_sequences.py` | Training sequences from the token ids that a game logged |
| `signal_game_shapes.json` | The game config for Qwen3.8-27B on vLLM: shapes on a 3×3 grid, 10 rounds, `record_token_ids` on, `self_hosted_strict_tools` off |
| `signal_game_shapes_glm.json` | The game config for GLM-5.3-Flash on Spindle. It differs from `signal_game_shapes.json` in named seats, `protocol_help` set to `none`, rounds of up to 1200 seconds in place of 600, and request fields that Spindle's OpenAI route passes on, with `reasoning_effort` `high` |
| `loop_fakes.py` | Fakes for the step tests: a fake Modal app, a fake Tinker server with its sampler, and scripted players whose answers carry token ids |
| `test_grpo_loop.py` | Tests of the rewards, the advantages, the sequences and the game config, and a check that the Modal modules parse as Python 3.12 |
| `test_partner.py` | Tests of the partner file, the partner's game config and URLs, and the seats that train |
| `test_grpo_steps.py` | Whole training steps on CPU, with and without `--overlap`, tests during training, and runs that stop and resume: real signal_game games with scripted players, a fake app |
| `test_grpo_training.py` | CPU tests of the loss, the k3 clamp, the ratio cap, the LoRA targets and reloading a saved adapter, on a tiny random model |
| `test_spindle_batch.py` | Tests of the spindle backend's datums, loss scaling, step metrics, logprob check, ratio cap and token file |
| `test_spindle_steps.py` | Whole steps on the spindle backend over a fake Tinker server: the next step plays the new sampler path, an `eval` in a new process, a resumed run, `init` from another run, and the command-line flags |
| `test_spindle_requests.py` | The request fields that a GLM player sends under `signal_game_shapes_glm.json`, against a scripted SGLang server |
| `test_read_judge.py` | Tests of the read judge's game record and verdicts, the saved verdicts, the `read_win` reward and the read counts, with a scripted judge |
| `design_notes.md` | Designs of features that the loop does not have: a trained adapter for each seat, and a new game in each free slot |

The repository's test suite does not run these tests. Run the loop's tests with:

```bash
VIRTUAL_ENV= uv run --no-sync pytest modal/grpo/
```

The tests in `test_grpo_training.py` need torch, transformers and peft, which the repository's
environment does not install. `conftest.py` leaves them out when torch is missing, and the
report header says so. Run them in a throwaway environment:

```bash
uv run --no-project --python 3.12 --with torch==2.15.0 --with transformers==5.22.1 \
  --with peft==0.21.2 --with safetensors==0.8.0 --with accelerate==1.15.0 --with pytest \
  python -m pytest modal/grpo/test_grpo_training.py -p no:cacheprovider
```
