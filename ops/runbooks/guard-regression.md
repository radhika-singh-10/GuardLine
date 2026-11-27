# Runbook: guard evaluation regressed

1. Stop the candidate from receiving requests; the gateway must fail closed when a guard is unavailable.
2. Record model and adapter hashes, llama.cpp commit, quantization, guard config, and eval dataset revision.
3. Compare false negatives, false positives, unknown rate, p50/p95 latency, and prompt-length buckets against the last approved report.
4. Check whether regression came from adapter conversion, tokenizer mismatch, label grammar, threshold routing, or long-input truncation.
5. Restore the last approved model lock and config together, restart pools, and verify `/readyz` before returning to service.
