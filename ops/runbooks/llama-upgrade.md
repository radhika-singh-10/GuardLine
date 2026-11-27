# Runbook: upgrade llama.cpp

1. Pin the candidate commit and build a separate `llama-server` binary with the same backend.
2. Run model conversion parity and guard/tool-call evaluations against the previous approved build.
3. Run `wardline-check-models --llama-server /path/to/candidate/llama-server` with updated lock metadata.
4. Run a local smoke request, pool-failure drill, and load comparison before replacing the serving binary.
5. Update `models.lock.yaml` and `CHANGELOG.md` together, then restart the model wrappers and Wardline.
6. Roll back the binary, model lock, and configuration together if readiness or evaluation gates regress.
