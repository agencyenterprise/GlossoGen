# `modal/` — Self-Hosted LLM Endpoint on Modal

This folder packages a self-hosted, OpenAI-compatible LLM endpoint that the glossogen simulation runner consumes through the `--provider self-hosted` path.

The current deployment serves **`meta-llama/Llama-3.3-70B-Instruct`** at bf16 on `H100:2` via [vLLM](https://docs.vllm.ai/), with native tool calling enabled (`--enable-auto-tool-choice --tool-call-parser llama3_json`). Modal is one possible host for this pattern. The same `serve_llama.py` skeleton works on RunPod, fly.io GPU, or any environment that runs vLLM behind an HTTP server.

## Available deployments

Each Modal app here serves one model under its own URL, and they run in parallel. They share the `vllm-api-key` and `huggingface-glossogen` secrets and the `huggingface-cache` / `vllm-cache` Modal Volumes.

In a workspace other people deploy to, check `modal app list` and `modal app history <app-name>` first. Deploying under an app name someone else already uses replaces their deployment, so pick a name nobody uses and pass it at deploy time: `modal deploy --name <app-name> modal/serve_qwen3_8.py`. The URL then carries that name.

| Modal app | Model | GPU | Tool-call parser | URL |
| --- | --- | --- | --- | --- |
| `llama-3-3-70b-instruct` | `meta-llama/Llama-3.3-70B-Instruct` (dense, gated) | `H100:2` bf16 | `llama3_json` | `https://<workspace>--llama-3-3-70b-instruct-serve.modal.run/v1` |
| `qwen-3-32b` | `Qwen/Qwen3-32B` (dense, ungated) | `H100:1` bf16 | `hermes` | `https://<workspace>--qwen-3-32b-serve.modal.run/v1` |
| `qwen-3-8-27b` | `Qwen/Qwen3.8-27B` (dense, ungated) | `H100:2` bf16, else `H200:2` or `A100-80GB:2` | `qwen3_coder` | `https://<workspace>--qwen-3-8-27b-serve.<region>.modal.run/v1` |
| `gpt-oss-120b` | `openai/gpt-oss-120b` (MoE, MXFP4) | `H100:1`, else `H200:1` or `A100-80GB:1` | `openai` | `https://<workspace>--gpt-oss-120b-serve.<region>.modal.run/v1` |

In some workspaces the hostname includes the region, shown as `<region>` in the table (`us-east` for the schmidt-sciences workspace). Copy the URL `modal deploy` prints rather than building it by hand.

GlossoGen's `--provider self-hosted` reads `SELF_HOSTED_BASE_URLS` (a JSON object mapping model name → `/v1` URL) and looks up the URL for the model the run is launched with. List the entries you want available in `.env` to switch from the UI without redeploying.

The simulation runner forces `stream=False` on the OpenAI-compatible endpoint for `--provider self-hosted` to work around [vLLM issue #31871](https://github.com/vllm-project/vllm/issues/31871): vLLM's `hermes` tool parser drops `<tool_call>` XML on the floor in streaming mode. Tool execution events still stream from pydantic-ai's `CallToolsNode`, so logging is unaffected.

## Files

| File | Purpose |
| --- | --- |
| `serve_llama.py` | Modal app for Llama 3.3 70B Instruct (vLLM, `H100:2` bf16). |
| `serve_qwen.py` | Modal app for Qwen3-32B dense (vLLM, `H100:1` bf16). |
| `serve_qwen3_8.py` | Modal app for Qwen3.8-27B (vLLM 0.31.0, `H100:2` bf16, 262,144-token context). |
| `serve_gpt_oss.py` | Modal app for gpt-oss-120b (vLLM 0.31.0, `H100:1`, 131,072-token context). |
| `tool_chat_template_llama3.1_json.jinja` | Llama 3.1/3.3 tool-calling chat template (baked into the Llama image only; Qwen uses its bundled `tokenizer_config.json` template). |
| `smoke_test_llama.py` | Ephemeral end-to-end test against the Llama endpoint. |
| `smoke_test_qwen.py` | Ephemeral end-to-end test against the Qwen3-32B endpoint. |
| `grpo/` | Reinforcement learning of Qwen3.8-27B on signal_game: a LoRA trainer, a vLLM server that serves each new adapter, and the loop that plays the games on your machine. See [grpo/README.md](grpo/README.md) and [Training a model with RL](../docs/rl-training.md). |
| `platoon/` | Reinforcement learning of Qwen3.8-27B on signal_game with platoon: a uv project of its own, with the harness that plays the games on your machine and a Tinker-API service that trains LoRA adapters and serves them with vLLM on Modal. See [platoon/README.md](platoon/README.md) and [Training a model with RL through platoon](../docs/rl-training-platoon.md). |

## Prerequisites

- A [Modal](https://modal.com/) account, `modal` CLI installed and authenticated (`modal token new`).
- A HuggingFace account with **the Llama 3.3 license accepted** at https://huggingface.co/meta-llama/Llama-3.3-70B-Instruct, and a read token.

## One-time setup

Create the two Modal Secrets the app depends on:

```bash
# 1. HuggingFace token for downloading the gated Llama 3.3 weights.
modal secret create huggingface-glossogen HF_TOKEN=hf_xxx

# 2. The bearer token clients (including glossogen) use to authenticate.
modal secret create vllm-api-key VLLM_API_KEY=$(openssl rand -hex 32)
```

If you change the secret names, update [serve_llama.py](serve_llama.py) accordingly.

## Deploy

```bash
modal deploy modal/serve_llama.py
```

Modal prints the public URL on success, e.g.:

```
✓ Created web function serve =>
    https://<workspace>--llama-3-3-70b-instruct-serve.modal.run
```

The first deploy downloads ~140 GB of weights into the `huggingface-cache` Modal Volume, so expect 2–4 minutes before the container is ready. Subsequent deploys hit the warm cache and start in ~30–90 s.

## Wire to a local client

GlossoGen's `--provider self-hosted` reads two environment variables:

### `SELF_HOSTED_BASE_URLS` (required)

A **JSON object** mapping each served model name to its OpenAI-compatible `/v1` base URL. GlossoGen looks the model up by exact name (the same string passed as `--model` or chosen in the frontend) and routes the request to the matching URL.

| Field | Value |
| --- | --- |
| **Key** | The model identifier as known to vLLM — the same string passed to `vllm serve <MODEL>`. For the deployments here that is the HuggingFace model ID (e.g. `meta-llama/Llama-3.3-70B-Instruct`, `Qwen/Qwen3-32B`). |
| **Value** | The fully-qualified base URL **including the `/v1` suffix**. Modal returns a hostname per app (`https://<workspace>--<app-name>-serve.modal.run`); append `/v1` to reach vLLM's OpenAI-compatible chat-completions API. |

The frontend reads this map to populate the model dropdown. To add a new self-hosted model, deploy it (any host) and add a key/value pair here. No code change needed.

### `SELF_HOSTED_API_KEY` (required)

A single bearer token shared across **every** entry in `SELF_HOSTED_BASE_URLS`. GlossoGen sends it as `Authorization: Bearer $SELF_HOSTED_API_KEY` on every request. Each Modal app reads the same value from the `vllm-api-key` Modal Secret, so all deployments here naturally share one token. If you wire in a deployment with a different key, you currently need to align the two (one shared key per environment).

### Example `.env`

```bash
SELF_HOSTED_BASE_URLS={"meta-llama/Llama-3.3-70B-Instruct":"https://<workspace>--llama-3-3-70b-instruct-serve.modal.run/v1","Qwen/Qwen3-32B":"https://<workspace>--qwen-3-32b-serve.modal.run/v1"}
SELF_HOSTED_API_KEY=<the VLLM_API_KEY value you generated above>
```

The JSON value must be on a single line, because `.env` files do not support multi-line strings without escaping. If glossogen can't parse the JSON it logs a warning and treats the map as empty (no self-hosted models will appear in the frontend).

### Launch a simulation

```bash
VIRTUAL_ENV= uv run --no-sync python -m glossogen run veyru \
  --model meta-llama/Llama-3.3-70B-Instruct --provider self-hosted \
  --runs-dir ./runs \
  --config src/glossogen/scenarios/veyru/knobs_default.json \
  > ./runs/veyru_stdout.log 2>&1 &
```

If you can't recover the `VLLM_API_KEY` from Modal (the CLI does not expose secret values), generate a new one and `modal secret create vllm-api-key VLLM_API_KEY=<new> --force`, then redeploy so the container picks it up.

## Verify

Each smoke test reads its endpoint from the environment, since the hostname is
namespaced by your Modal workspace. Set the variable for the app you are testing,
with no trailing slash and no `/v1` suffix:

```bash
export MODAL_LLAMA_ENDPOINT_BASE=https://<workspace>--llama-3-3-70b-instruct-serve.modal.run
modal run modal/smoke_test_llama.py

export MODAL_QWEN_ENDPOINT_BASE=https://<workspace>--qwen-3-32b-serve.modal.run
modal run modal/smoke_test_qwen.py
```

The value is resolved in the local entrypoint and passed into the remote
function, because Modal re-imports the module inside the container where your
shell environment does not exist. An unset variable fails immediately with a
message naming the variable.

Runs an ephemeral function inside Modal (the API key never leaves Modal) that hits both a plain chat completion and a tool-calling chat completion. Pass = HTTP 200 plus a `tool_calls[0].function.name = "get_weather"` in the second response. The function retries on HTTP 303 with exponential backoff for up to 12 minutes while vLLM finishes loading the model.

## Stop the deployment when finished

All apps run with `min_containers=1`, so Modal keeps the GPUs warm and **bills continuously** until you stop them (rough order of magnitude: ~$8/hr for the Llama `H100:2` deploy, ~$4/hr for the Qwen3-32B `H100:1` deploy). When you are done iterating, stop the apps you no longer need:

```bash
modal app stop llama-3-3-70b-instruct --yes
modal app stop qwen-3-32b --yes
modal app stop qwen-3-8-27b --yes   # ~$8/hr on H100:2
modal app stop gpt-oss-120b --yes   # ~$4/hr on H100:1
```

To confirm:

```bash
modal app list | grep -E 'llama-3-3|qwen-3-32b'   # status should read "stopped"
```

The `huggingface-cache` and `vllm-cache` Modal Volumes survive `app stop`, so the next `modal deploy` cold-starts in ~30–90 s instead of re-downloading 140–160 GB of weights. Stopping does not delete the Modal Secrets either. `huggingface-glossogen` and `vllm-api-key` persist in the workspace.

## Operating notes

- **Warm pool**: `min_containers=1` keeps one replica always warm. Stop the apps as shown above when you're done iterating.
- **Configuration**: GPU type, model name, `--max-model-len`, and `--gpu-memory-utilization` are all parameters in `serve_llama.py`. Llama 3.3 70B at bf16 fits 16384 ctx comfortably on H100:2 at 0.95 utilization; 24576 ctx is the practical ceiling before KV cache OOMs.
- **Context budget for replace-agent / swap / cross-run runs**: these flows hand the self-hosted agent a *reconstructed, accumulating* message history. For veyru the swapped-in observer's history grows from ~9k tokens at the swap to **~18k tokens by the end of a 10-round swap**. With `--max-model-len 24576`, the default agent output cap of `16384` (`agent_model_settings.max_tokens` in `BaseKnobs`) pushes input+output past the limit and vLLM 400s with a context-length error (the run stalls while rounds appear flat). **Set `"agent_model_settings": {"max_tokens": 2048}` in the `--knobs` for self-hosted runs** (not `judge_model_settings`, which caps the round judge only) so input+output stays under `--max-model-len`; veyru outputs are short tool calls, so a low cap truncates nothing. Prefer this over raising `--max-model-len`, which risks KV-cache OOM on H100:2 (the 70B weights leave ~20GB for KV, and one 24576-token sequence already needs several GB).
- **Multi-tool-call history**: vLLM's tool parsers (`llama3_json`, `hermes`) reject any request whose history contains a turn with **more than one tool call** (`"This model only supports single tool-calls at once!"`). Frontier baselines (Anthropic/OpenAI) routinely emit parallel tool calls, so swapping a self-hosted agent onto their history would 400 on every call. The platform handles this automatically: `build_message_history(..., split_parallel_tool_calls=True)` serializes multi-call turns into one call per turn for self-hosted agents (gated on `provider == "self-hosted"` at every call site). No action needed when launching, but keep it in mind if you add a new history-reconstruction path.
- **Redeploys**: when you change `vllm serve` flags, Modal launches the new container alongside the old one. With `min_containers=1` the swap can take several minutes — clients may see HTTP 303 (vLLM still loading) responses during the transition. To force a clean swap, run `modal app stop <app-name> --yes` before `modal deploy` so there is no live container to compete with the new one.

## Qwen3.8-27B and gpt-oss-120b

- **Client version.** A workspace on image builder `2025.06` refuses older `modal` clients. Deploy with the repo's own client: `VIRTUAL_ENV= uv run --no-sync modal deploy modal/serve_qwen3_8.py`. The `vllm/vllm-openai` image fails Modal's Python detection, so both apps install vLLM 0.31.0 on `nvidia/cuda:13.0.2-devel`: vLLM 0.31.0 pins torch 2.13.0, which requires CUDA 13.0.
- **Qwen3.8-27B's prompt grows with its reasoning.** The platform runs each agent as one long turn (one user message, then tool calls and their results), so every reasoning block stays in the prompt. Turning `preserve_thinking` off, as the app does, only drops reasoning from before the last user message, so it changes little here. In run `spot_the_intersection/1792766941` (8×8 boards), viewer_a_2's prompt reached at least 245,761 tokens in round 8, and vLLM answered with HTTP 400 for exceeding the 262,144-token context. In that run and in 1792764584, a request stopped at the `agent_model_settings.max_tokens` output cap of 16,384 before answering and was retried.
- **gpt-oss-120b tool calls through chat completions.** vLLM fails to parse part of gpt-oss's replies. Some come back as HTTP 500 `Unexpected token 200002 while expecting start token 200006`: eight of nine spot_the_intersection runs logged it, up to 19 retried requests in one run's debug log. Across the nine runs, 15.7% to 22.2% of replies per run contained no tool call. Some of those hold a board list or reply written for the link channel, which was never sent; the rest are narration, and the logs do not separate the two.
- **One container, one run at a time.** `min_containers=1` and `max_containers=1` keep a second container from cold-starting mid-run. Every agent of every run shares that container (up to 32 concurrent requests, `max_inputs=32`), so these runs were launched one at a time per model.
