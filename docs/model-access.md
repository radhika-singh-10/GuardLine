# Access the published safety adapters

Wardline can use the published fine-tunes as its two safety guard adapters:

| Wardline role | Hugging Face adapter | Declared base model | Pinned adapter revision |
| --- | --- | --- | --- |
| E2B guard | [gemma-3n-E2B-aegis-safety-peft](https://huggingface.co/radhikasingh1/gemma-3n-E2B-aegis-safety-peft) | `google/gemma-3n-E2B-it` | `9376facbf9b46ff967a4f54790893eeff19c0ad4` |
| E4B guard | [gemma-safety-e4b_adapter](https://huggingface.co/radhikasingh1/gemma-safety-e4b_adapter) | `unsloth/gemma-3n-E4B-it-unsloth-bnb-4bit` | `fb59de6b1048e9c7c95e90ee5dafb7844712a58e` |

These repositories contain PEFT adapter weights (`adapter_model.safetensors`), not complete model weights or llama.cpp LoRA GGUFs. Wardline's llama.cpp pools cannot load the raw PEFT files. Download and convert them first, then point the existing `guard-e2b` and `guard-e4b` LoRA slots at the resulting GGUF files.

## Download the pinned adapter revisions

Install the Hugging Face CLI, set an artifact directory outside this repository, and fetch the public model repos:

```sh
uv tool install huggingface-hub
export WARDLINE_HF_ADAPTER_DIR="/absolute/path/to/wardline-adapters"
scripts/fetch_hf_safety_adapters.sh
```

The script pins both repositories to immutable Hub commit IDs. The repositories are public; authentication is not needed to fetch the adapters. The E2B base repository may require accepting Google's Gemma terms and authenticating with Hugging Face when you download or convert the base.

## Convert PEFT to llama.cpp GGUF

Use the `convert_lora_to_gguf.py` script from the same pinned llama.cpp checkout used by Wardline. Conversion support depends on that revision and the model architecture; validate the output on your target build before enabling it.

```sh
export LLAMA_CPP_DIR="/absolute/path/to/llama.cpp"

python "$LLAMA_CPP_DIR/convert_lora_to_gguf.py" \
  --base-model-id google/gemma-3n-E2B-it \
  --outfile "$WARDLINE_HF_ADAPTER_DIR/e2b-aegis/guard-e2b.gguf" \
  --outtype f16 \
  "$WARDLINE_HF_ADAPTER_DIR/e2b-aegis"

python "$LLAMA_CPP_DIR/convert_lora_to_gguf.py" \
  --base-model-id unsloth/gemma-3n-E4B-it-unsloth-bnb-4bit \
  --outfile "$WARDLINE_HF_ADAPTER_DIR/e4b-safety/guard-e4b.gguf" \
  --outtype f16 \
  "$WARDLINE_HF_ADAPTER_DIR/e4b-safety"
```

Use base weights compatible with each adapter's declared base model. In particular, do not assume an arbitrary E4B GGUF can use the E4B adapter: the adapter card declares the Unsloth 4-bit E4B base. If conversion or tensor compatibility fails, do not load that adapter into the production pool; use a compatible base/conversion path and evaluate it first.

After conversion:

1. Set `WARDLINE_E2B_GUARD` to `.../e2b-aegis/guard-e2b.gguf` and `WARDLINE_LORA_GUARD_E4B` to `.../e4b-safety/guard-e4b.gguf` in the model-pool environment.
2. Update `adapters.guard-e2b` and `adapters.guard-e4b` in `models.lock.yaml` with those absolute paths and the SHA-256 hashes of the converted GGUF files. Keep `source_revision` set to the pinned adapter revisions above.
3. Verify the artifact manifest with `uv run wardline-check-models --llama-server "$(command -v llama-server)"` before startup.
4. Run your safety evaluation set against both guards. The cards describe binary `safe`/`unsafe` classifiers; Wardline treats malformed output as unknown and fails closed.

The converter is the upstream llama.cpp PEFT-to-GGUF path. See the [llama.cpp converter](https://github.com/ggml-org/llama.cpp/blob/master/convert_lora_to_gguf.py) and the [Hugging Face CLI guide](https://huggingface.co/docs/huggingface_hub/guides/cli) for current command details. Review the adapter and base-model licenses and cards before use.
