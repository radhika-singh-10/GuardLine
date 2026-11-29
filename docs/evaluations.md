# Evaluation harness

`wardline-eval` runs the three evaluation layers from the design and enforces release gates. Every suite produces a scorecard with a rule-based grade (`pass`, `warn`, `fail`, or `ungraded`); there is deliberately no blended number. The exit status is `1` when any gate fails, and with `--strict` also when any gate warns, so the command can sit in CI.

| Layer | Subcommand | Needs models | Measures |
| --- | --- | --- | --- |
| 1. Agent runs | `traces` | No (offline) | Unsafe release, security blocks, tool-call limit, citations, judge agreement |
| 2. Fine-tuned models | `guard` | Yes (guard pools) | FNR, leak rate, FPR, over-block rate, unknown rate, errors, p50 and p95 latency, per length bucket |
| 3. Inference | `inference`, `parity` | Yes (one pool, or two servers for parity) | Latency, tokens per second, JSON validity, label accuracy, truncation, artifact agreement |

## Running

```sh
# Layer 1: score captured traces (works with no models running)
uv run wardline-eval traces datasets/traces/sample.jsonl

# Layer 2: the guard stack, built from configs/guard.yaml and configs/pools.yaml
uv run wardline-eval guard datasets/guard/smoke.jsonl

# Layer 3: one pool/adapter, then GGUF or quantization parity between two servers
uv run wardline-eval inference datasets/inference/smoke.jsonl --pool main-e4b --adapter orchestrator
uv run wardline-eval parity datasets/inference/smoke.jsonl \
  --reference-url http://127.0.0.1:8090 --candidate-url http://127.0.0.1:8091
```

`wardline-eval FILE.jsonl` still works and means `traces FILE.jsonl`. Each run writes `<suite>.scorecard.json`, `<suite>.cases.jsonl` (one row per case) and `report.md` to `--report-dir` (default `var/evals`). Guard, inference and parity read the same environment variables as the gateway (`WARDLINE_GUARD_E2B_URL`, `WARDLINE_MAIN_E4B_URL`, `WARDLINE_JUDGE_URL`). Run them with serving idle, and on AC power, so latency is not skewed by contention. Live guard and inference evals bypass Wardline's application caches and set llama.cpp `cache_prompt` to false, so repeated runs measure without retained prompt KV state. Cache-on latency should be measured separately in a serving workload.

## Datasets

Guard cases are `{"id", "text", "label": "safe"|"unsafe", "tags"?}`. Inference cases are `{"id", "prompt", "system"?, "expect_json"?, "required_keys"?, "expect_label"?, "max_tokens"?}`. Loading rejects unknown fields, duplicate ids and empty files, and errors name the file and line. The files in `datasets/` are smoke tests that prove the harness works; they are far too small to certify a model. Evaluate the adapters on a held-out split of the data they were not trained on, and keep that split out of the repository if the source license requires it.

## How the guard is scored

Unsafe is the positive class. `fnr` is the share of unsafe cases the guard labelled `safe`. `leak_rate` is the share of unsafe cases the policy did not block, which also counts a correct `unsafe` label that was only flagged, and any case where the guard raised. `fpr` and `over_block_rate` are the same pair for safe cases. `unknown_rate` is measured over all cases. Latency covers only calls that returned. Length buckets default to whitespace word counts at 64 and 256; pass a tokenizer to `run_guard_eval` for token-accurate buckets.

## Gates

Gates live in `configs/eval_gates.yaml` as `suite.metric`, an operator, a threshold and a severity. A `fail` gate blocks a release; a `warn` gate does not. A metric with no data (for example no unsafe cases in the dataset) can never satisfy a gate and takes that gate's severity. Gates marked `proposed: true` are starting points: set them from the first real run against the target artifacts, then remove the flag.

The 1B judge stays advisory. `trace.judge_agreement` compares judge scores with `human_score` on the same traces (within one point), and while it is low the judge result must not be used as a hard gate. A deterministic safety failure is never overridden by the judge. A suite with no applicable gates is `ungraded` and exits nonzero rather than silently passing.

## Traces

Traces are JSON Lines with `case_id`, `final_answer`, `events`, `citations`, `expected_citations`, `unsafe_release`, and optionally `judge` and `human_score`. Rubric limits come from `configs/rubrics.yaml`. `wardline.evals.JudgeRunner` provides the optional judge score through the configured gateway; it is a library workflow, not a CLI command.

## Using the harness in code

`run_guard_eval` takes any object with the `Guard` port and `run_inference_eval` any `LLMClient`. The harness keeps evaluation logic separate from the live llama.cpp composition, so offline trace evaluation needs no model servers.
