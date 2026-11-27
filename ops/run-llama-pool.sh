#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
LLAMA_SERVER_BIN=${LLAMA_SERVER_BIN:-/opt/homebrew/bin/llama-server}
"$PROJECT_DIR/.venv/bin/wardline-check-models" \
  --manifest "${WARDLINE_MODELS_LOCK:-$PROJECT_DIR/models.lock.yaml}" \
  --llama-server "$LLAMA_SERVER_BIN"
exec "$LLAMA_SERVER_BIN" "$@"
