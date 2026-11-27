#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Download the pinned PEFT adapters outside the source tree.
set -euo pipefail

: "${WARDLINE_HF_ADAPTER_DIR:?Set WARDLINE_HF_ADAPTER_DIR to an external artifact directory}"

if ! command -v hf >/dev/null 2>&1; then
  printf '%s\n' 'Missing Hugging Face CLI. Install it with: uv tool install huggingface-hub' >&2
  exit 1
fi

mkdir -p "$WARDLINE_HF_ADAPTER_DIR/e2b-aegis" "$WARDLINE_HF_ADAPTER_DIR/e4b-safety"

hf download radhikasingh1/gemma-3n-E2B-aegis-safety-peft \
  --repo-type model \
  --revision 9376facbf9b46ff967a4f54790893eeff19c0ad4 \
  --local-dir "$WARDLINE_HF_ADAPTER_DIR/e2b-aegis"

hf download radhikasingh1/gemma-safety-e4b_adapter \
  --repo-type model \
  --revision fb59de6b1048e9c7c95e90ee5dafb7844712a58e \
  --local-dir "$WARDLINE_HF_ADAPTER_DIR/e4b-safety"

printf '\nDownloaded pinned PEFT adapters to %s\n' "$WARDLINE_HF_ADAPTER_DIR"
printf 'They must be converted to GGUF before loading in the Wardline llama.cpp pools.\n'
