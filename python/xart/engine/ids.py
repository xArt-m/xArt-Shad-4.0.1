"""Stable, collision-resistant identities for campaigns and send operations."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def message_key(text: str) -> str:
    return "sha256:" + hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def public_hash(text: str) -> str:
    # Kept for the existing UI and old campaign files.
    return hashlib.md5((text or "").encode("utf-8")).hexdigest()[:8]


def legacy_key(hash_value: str) -> str:
    return "legacy:" + str(hash_value or "unknown")


def operation_key(account: str, contact_guid: str, campaign_key: str, kind: str) -> str:
    raw = "\x1f".join((account, contact_guid, campaign_key, kind))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def request_number(operation_id: str) -> int:
    """A deterministic numeric rnd for darkob's sendMessage input.

    The full operation id remains in our DB; the numeric value is only the
    server-side idempotency hint expected by darkob's rnd field.
    """
    value = int(hashlib.sha256(("rnd:" + operation_id).encode("utf-8")).hexdigest()[:12], 16)
    # Match darkob's sendMessage rnd range (100000..999999), while remaining
    # deterministic for the lifetime of the stored operation identity.
    return 100000 + value % 900000


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
