"""Proposal fingerprint: idempotency key and stale-approval detector (D09)."""

import hashlib
import json
from collections.abc import Mapping


def proposal_fingerprint(action: Mapping[str, str], data_version: str) -> str:
    """SHA-256 of the canonical JSON of the action plus the data version it was based on."""
    canonical = json.dumps(
        {"action": dict(action), "data_version": data_version},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
