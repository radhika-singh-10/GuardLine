# Runbook: a model pool will not start

1. Check the launchd stderr log and run the same `llama-server` command in a terminal to see the full error.
2. Confirm the GGUF and adapter paths exist and match `models.lock.yaml` SHA-256 values (`wardline-check-models`).
3. Confirm the adapter order loaded by the E4B pool matches `configs/pools.yaml` IDs.
4. Check available unified memory and reduce context, slots, or GPU layers if model loading fails.
5. Check the pinned llama.cpp build's `llama-server --help`; do not silently upgrade only one pool.
6. Verify the pool responds on its configured localhost port before restarting Wardline.
