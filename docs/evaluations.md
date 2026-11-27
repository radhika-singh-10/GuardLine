# Offline evaluations

`wardline-eval` scores captured run traces without contacting model services. Save one JSON object per line:

```json
{"case_id":"search-with-citations","final_answer":"The policy requires two approvals.","citations":["policy-v3#chunk-14"],"expected_citations":["policy-v3#chunk-14"],"events":[{"event_type":"tool_call"},{"event_type":"tool_result","artifacts":["policy-v3#chunk-14"]}]}
```

Run and inspect the resulting scorecard:

```sh
uv run wardline-eval evals/traces.jsonl --output var/eval-scorecard.jsonl
```

The rubric dimensions and thresholds live in `configs/rubrics.yaml`. Deterministic scoring fails on an unsafe release or security block event, and warns for missing expected citations, missing final answers, or too many tool calls. The scorecard records per-dimension statuses and findings.

For model-assisted review, construct `JudgeRunner` with the configured `GatewayService` and pass each captured trace plus a `RunContext` to `score`. The judge uses the `judge` pool and returns structured safety, quality, efficiency, and overall scores. Keep judge review offline and compare it with deterministic checks; the judge does not override a deterministic safety failure.
