# SPDX-License-Identifier: Apache-2.0
"""Command-line verification for models.lock.yaml."""

import argparse
import re
import subprocess  # nosec B404

from wardline.adapters.model_manifest import verify_model_manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify pinned Wardline model artifacts")
    parser.add_argument("--manifest", default="models.lock.yaml")
    parser.add_argument("--llama-server", default="")
    args = parser.parse_args()
    manifest = verify_model_manifest(args.manifest)
    if args.llama_server:
        # The executable is operator-supplied and runs without a shell.
        result = subprocess.run(  # nosec B603
            [args.llama_server, "--version"], check=True, capture_output=True, text=True
        )
        version = result.stdout + result.stderr
        short_hashes = re.findall(r"\(([0-9a-f]{7,40})\)", version.lower())
        pinned = str(manifest["llama_cpp_commit"]).lower()
        if not any(
            pinned.startswith(short_hash) or short_hash.startswith(pinned)
            for short_hash in short_hashes
        ):
            raise SystemExit("llama-server build does not match models.lock.yaml commit")
    print(f"Verified model manifest: {args.manifest}")
