# SPDX-License-Identifier: Apache-2.0
"""Validate model lock paths and SHA-256 values."""

import argparse

from wardline.adapters.model_manifest import verify_model_manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="models.lock.yaml")
    args = parser.parse_args()
    verify_model_manifest(args.manifest)
    print(f"Verified model manifest: {args.manifest}")


if __name__ == "__main__":
    main()
