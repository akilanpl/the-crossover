"""Stable identity primitives shared by Phase 5 domain modules.

Encoding rule: for each part (tag first), an 8-hex-digit ASCII byte
length followed by the raw UTF-8 bytes. Length prefixes make
concatenation unambiguous without separators. Datetimes are formatted
by callers via ISO-8601; all inputs must be text.
"""
from __future__ import annotations

import hashlib

IDENTITY_SCHEMA_VERSION = "IDENTITY_V1"
POLICY_VERSION = "POLICY_V1"


class PolicyError(Exception):
    pass


def encode_canonical(tag: str, *fields: str) -> bytes:
    out = []
    for part in (tag,) + fields:
        if not isinstance(part, str):
            raise PolicyError(f"identity field must be text, got {type(part).__name__}")
        raw = part.encode("utf-8")
        out.append(f"{len(raw):08x}".encode("ascii") + raw)
    return b"".join(out)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
