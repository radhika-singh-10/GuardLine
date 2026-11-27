# SPDX-License-Identifier: Apache-2.0
"""Verify pinned model artifacts before exposing the API."""

import hashlib
import re
from pathlib import Path
from typing import Any

import yaml


class ModelManifestError(RuntimeError):
    """The model lock is incomplete or a local artifact checksum differs."""


def verify_model_manifest(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as stream:
        manifest = yaml.safe_load(stream)
    if not isinstance(manifest, dict) or not re.fullmatch(
        r"[0-9a-f]{40}", str(manifest.get("llama_cpp_commit", "")).lower()
    ):
        raise ModelManifestError("models.lock.yaml must pin a 40-character llama.cpp commit")
    artifacts = []
    for section in ("pools", "adapters"):
        records = manifest.get(section)
        if not isinstance(records, dict) or not records:
            raise ModelManifestError(f"models.lock.yaml is missing {section}")
        for name, record in records.items():
            if not isinstance(record, dict):
                raise ModelManifestError(f"Invalid artifact record: {section}.{name}")
            artifact_path, expected = str(record.get("path", "")), str(record.get("sha256", ""))
            if not artifact_path.startswith("/") or not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
                raise ModelManifestError(f"Set an absolute path and SHA-256 for {section}.{name}")
            required = (
                ("source_revision",)
                if section == "adapters"
                else ("source_revision", "quantization", "eval_report")
            )
            if any(not record.get(field) or "REPLACE_" in str(record[field]) for field in required):
                raise ModelManifestError(f"Complete provenance metadata for {section}.{name}")
            artifacts.append((name, Path(artifact_path), expected.lower()))
    for name, artifact, expected in artifacts:
        if not artifact.is_file():
            raise ModelManifestError(f"Model artifact is missing: {name} ({artifact})")
        with artifact.open("rb") as model_file:
            digest = hashlib.file_digest(model_file, "sha256").hexdigest()
        if digest != expected:
            raise ModelManifestError(f"SHA-256 mismatch for model artifact: {name}")
    return manifest
