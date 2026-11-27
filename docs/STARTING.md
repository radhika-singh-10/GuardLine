# Starting Wardline locally

This guide starts Wardline's gateway and multi-agent workflow on macOS. It assumes you already have converted model files and a llama.cpp build with the backend you want to use. Model weights and adapters are not included in this repository.

For the configured AI asset inventory and service communication diagram, see [docs/design.md](design.md). To fetch and convert the published E2B/E4B safety adapters, follow [docs/model-access.md](model-access.md).

## 1. Prepare llama.cpp and model files

Install `uv` and build or install `llama-server` from a pinned llama.cpp revision. On Apple Silicon, use a build with Metal support. Keep the server native on macOS when you want GPU offload. Verify the binary is available:

```sh
llama-server --version
```

You need these artifacts, with paths adapted to your installation:

- A Gemma 3n E2B base GGUF and its compatible E2B guard LoRA GGUF.
- A Gemma 3n E4B base GGUF and compatible LoRA GGUFs for `orchestrator`, `coder`, `analyst`, `writer`, `search`, and the E4B guard.
- A Llama 3.2 1B Instruct GGUF for offline judging. The current gateway has a `judge` route, but the judge is not run beside serving traffic.

The adapter files must match the base model, revision, conversion process, and adapter IDs recorded in your deployment. Read the applicable Gemma and Llama licenses before downloading or using weights. Evaluate every converted or quantized artifact before allowing it to serve traffic.

## 2. Pin and verify model artifacts

Fill `models.lock.yaml` with the exact absolute paths, SHA-256 hashes, upstream revisions, quantization, and eval report IDs for each model and adapter. Compute a file hash with `shasum -a 256 /absolute/path/to/model.gguf`. Then verify all artifacts before starting any server:

```sh
uv sync --locked
uv run wardline-check-models --llama-server "$(command -v llama-server)"
```

Both the launchd model wrapper and the Wardline API verify this manifest and refuse to start with missing or mismatched files. The wrapper also checks the running `llama-server` build against the pinned commit. The manifest also requires the pinned 40-character llama.cpp commit and pool provenance/evaluation metadata. Keep weights outside the repository.

## 3. Configure adapter paths and start the model pools

Open three terminals. Export model paths in each terminal (replace each placeholder with a real path):

```sh
export WARDLINE_E2B_BASE="/absolute/path/to/gemma-3n-e2b-base.gguf"
export WARDLINE_E2B_GUARD="/absolute/path/to/gemma-3n-e2b-guard-lora.gguf"
export WARDLINE_E4B_BASE="/absolute/path/to/gemma-3n-e4b-base.gguf"
export WARDLINE_LORA_ORCHESTRATOR="/absolute/path/to/orchestrator.gguf"
export WARDLINE_LORA_CODER="/absolute/path/to/coder.gguf"
export WARDLINE_LORA_ANALYST="/absolute/path/to/analyst.gguf"
export WARDLINE_LORA_WRITER="/absolute/path/to/writer.gguf"
export WARDLINE_LORA_SEARCH="/absolute/path/to/search.gguf"
export WARDLINE_LORA_GUARD_E4B="/absolute/path/to/gemma-3n-e4b-guard.gguf"
export WARDLINE_JUDGE_GGUF="/absolute/path/to/llama-3.2-1b-instruct.gguf"
```

Start the small guard pool in terminal 1. The LoRA ID is `0`, matching `configs/pools.yaml`:

```sh
ops/run-llama-pool.sh \
  --model "$WARDLINE_E2B_BASE" --alias guard-e2b \
  --lora "$WARDLINE_E2B_GUARD" \
  --host 127.0.0.1 --port 8081 \
  --ctx-size 2048 --parallel 1 --threads 2 --n-gpu-layers all
```

Start the shared E4B pool in terminal 2. The comma-separated adapter order must match the IDs in `configs/pools.yaml` exactly: orchestrator `0`, coder `1`, analyst `2`, writer `3`, search `4`, and E4B guard `5`.

```sh
ops/run-llama-pool.sh \
  --model "$WARDLINE_E4B_BASE" --alias main-e4b \
  --lora "$WARDLINE_LORA_ORCHESTRATOR,$WARDLINE_LORA_CODER,$WARDLINE_LORA_ANALYST,$WARDLINE_LORA_WRITER,$WARDLINE_LORA_SEARCH,$WARDLINE_LORA_GUARD_E4B" \
  --host 127.0.0.1 --port 8082 \
  --ctx-size 8192 --parallel 1 --threads 2 --n-gpu-layers all
```

The judge pool is only needed for offline evaluations. Start it when serving is idle, not alongside the gateway's model traffic:

```sh
ops/run-llama-pool.sh \
  --model "$WARDLINE_JUDGE_GGUF" --alias llama-3.2-1b-instruct \
  --host 127.0.0.1 --port 8083 \
  --ctx-size 4096 --parallel 1 --threads 2 --n-gpu-layers all
```

If your build or hardware does not support `--n-gpu-layers all`, use `--n-gpu-layers 0` for CPU-only or a measured numeric layer count. The thread and context values above are starter values; measure memory, latency, and thermal behavior on the target machine before increasing them. The design targets no more than six serving threads across concurrent pools as an initial tuning rule.

Check each pool before starting Wardline:

```sh
curl -fsS http://127.0.0.1:8081/health
curl -fsS http://127.0.0.1:8082/health
```

## 4. Start Wardline and connect LuminusRAG

Set `WARDLINE_LUMINUSRAG_URL` to the base URL of the separately deployed LuminusRAG service. Wardline posts `{query, filters, top_k, mode}` to `/search` and expects `{answer, citations, confidence, refused, used_web_fallback}`. Each citation has `chunk_id`, `source`, and `score`. Search is the only tool that requires LuminusRAG; other tools remain available if it is down.

Then configure `WARDLINE_API_KEY`, `WARDLINE_GUARD_E2B_URL`, and `WARDLINE_MAIN_E4B_URL`, and start the API with `uv run wardline`. The default `orchestrator` role runs the bounded tool loop. Code generation produces a draft and never executes code or shell commands; writing creates drafts without sending them.

## 5. Run offline evaluations

Export traces as JSON Lines with one case per line. Records can include `case_id`, `final_answer`, `events`, `citations`, `expected_citations`, and `unsafe_release`. Run:

```sh
uv run wardline-eval path/to/traces.jsonl --output var/eval-scorecard.jsonl
```

The scorecard uses deterministic checks from `configs/rubrics.yaml`: unsafe release or a block-severity security event fails; missing evidence or exceeded limits warns. `wardline.evals.JudgeRunner` provides optional rubric scoring through the configured judge role and pool. The CLI is offline and does not contact model services.
