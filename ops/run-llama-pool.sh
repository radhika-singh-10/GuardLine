#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
LLAMA_SERVER_BIN=${LLAMA_SERVER_BIN:-/opt/homebrew/bin/llama-server}
"$PROJECT_DIR/.venv/bin/wardline-check-models" \
  --manifest "${WARDLINE_MODELS_LOCK:-$PROJECT_DIR/models.lock.yaml}" \
  --llama-server "$LLAMA_SERVER_BIN"
CACHE_CONFIG_DIR=${WARDLINE_CONFIG_DIR:-$PROJECT_DIR/configs}
LLAMA_CACHE_RAM_MB=${WARDLINE_LLAMA_CACHE_RAM_MB:-$("$PROJECT_DIR/.venv/bin/python" -c \
  'import sys, yaml; print(yaml.safe_load(open(sys.argv[1], encoding="utf-8")).get("llama_cache_ram_mb", 0))' \
  "$CACHE_CONFIG_DIR/cache.yaml")}
if [ "$LLAMA_CACHE_RAM_MB" -gt 0 ]; then
  exec "$LLAMA_SERVER_BIN" --cache-ram "$LLAMA_CACHE_RAM_MB" "$@"
fi
exec "$LLAMA_SERVER_BIN" "$@"
