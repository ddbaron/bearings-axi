"""Shared TOON and JSON output boundary for bearings-axi."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import BinaryIO

import toon_format

from .contracts import CliError


def _sanitize_text(text: str) -> str:
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _sanitize(value: object) -> object:
    if isinstance(value, str):
        return _sanitize_text(value)
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize(item) for item in value]
    if isinstance(value, Mapping):
        return {
            (_sanitize_text(k) if isinstance(k, str) else k): _sanitize(v) for k, v in value.items()
        }
    return value


def encode_document(document: Mapping[str, object]) -> bytes:
    """Encode one JSON-shaped document as TOON plus a trailing newline."""
    clean = _sanitize(dict(document))
    assert isinstance(clean, dict)
    text = toon_format.encode(clean)
    return (text + "\n").encode("utf-8", "backslashreplace")


def encode_json(document: Mapping[str, object]) -> bytes:
    """Encode one document as formatted JSON plus a trailing newline."""
    clean = _sanitize(dict(document))
    text = json.dumps(clean, indent=2, ensure_ascii=False)
    return (text + "\n").encode("utf-8", "backslashreplace")


def error_document(error: CliError) -> dict[str, object]:
    """Structured error document with a message and corrective help lines."""
    return {"error": error.message, "help": list(error.help_lines)}


def write_document(
    document: Mapping[str, object],
    *,
    as_json: bool = False,
    stream: BinaryIO | None = None,
) -> None:
    target = sys.stdout.buffer if stream is None else stream
    payload = encode_json(document) if as_json else encode_document(document)
    target.write(payload)
    target.flush()
