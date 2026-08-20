"""
Append-only, hash-chained audit ledger (PRD §11.5, §12.1, §12.2).

    hash = SHA256(seq || ts || actor || event_type || payload_hash || prev_hash)

This is tamper-*evidence*, not tamper-*prevention*: nothing stops a row being
edited in whatever store holds it. What the chain buys is that an edit —
including one made by someone with direct database access — breaks
`verify()` from that point forward, because every entry's hash commits to
the previous entry's hash. That is what turns "we log things" into "the
record is tamper-evident" (PRD §11.5), which matters once an automated
recommendation's provenance may later be reviewed by an inquiry (PRD §12.1
principle 6, "Auditable").

`ts` is real wall-clock time, deliberately — unlike the sensing pipeline
(see app/pipeline.py's module docstring), an audit trail's question is "when,
in the real world, did an operator see and act on this", not "how many
simulated seconds have elapsed". A scenario replayed at 8x still produces a
ledger whose timestamps are when it was actually replayed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional

from app.schemas import AuditEntry

GENESIS_HASH = "0" * 64


def _hash_payload(payload: dict[str, Any]) -> str:
    """A canonical (sorted-key) JSON encoding so the same payload always
    hashes the same way regardless of dict insertion order."""
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _chain_hash(seq: int, ts: datetime, actor: str, event_type: str, payload_hash: str, prev_hash: str) -> str:
    material = "|".join([str(seq), ts.isoformat(), actor, event_type, payload_hash, prev_hash])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class Ledger:
    """In-memory chain — PRD §3.2 names SQLite as the persistence layer for
    the demo; this class's job is the hashing and verification logic, and it
    would sit unchanged behind a real store (append is the only write)."""

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []

    def reset(self) -> None:
        """Called alongside every other pipeline component on a simulator
        seek/reset (PRD: 'the repo is demo-able every night', not 'the audit
        trail survives a scrubbed rehearsal') — a fresh replay starts a fresh
        chain rather than appending to one from a discarded timeline."""
        self._entries.clear()

    def append(
        self, actor: str, event_type: str, payload: dict[str, Any], ts: Optional[datetime] = None
    ) -> AuditEntry:
        seq = len(self._entries) + 1
        ts = ts or datetime.now(timezone.utc)
        prev_hash = self._entries[-1].hash if self._entries else GENESIS_HASH
        payload_hash = _hash_payload(payload)
        entry = AuditEntry(
            seq=seq,
            ts=ts,
            actor=actor,
            event_type=event_type,
            payload=payload,
            payload_hash=payload_hash,
            prev_hash=prev_hash,
            hash=_chain_hash(seq, ts, actor, event_type, payload_hash, prev_hash),
        )
        self._entries.append(entry)
        return entry

    @property
    def entries(self) -> list[AuditEntry]:
        return list(self._entries)

    def verify(self) -> tuple[bool, int]:
        """Walk the chain and recompute every hash from its own fields —
        PRD §11.5's `GET /v1/audit/verify`. Returns `(intact, entries)`; a
        tampered entry, a reordered one, or a hole cut out of the middle all
        fail starting at the point of tampering, not silently."""
        prev_hash = GENESIS_HASH
        for i, entry in enumerate(self._entries):
            if entry.seq != i + 1:
                return False, len(self._entries)
            if entry.prev_hash != prev_hash:
                return False, len(self._entries)
            if entry.payload_hash != _hash_payload(entry.payload):
                return False, len(self._entries)
            expected = _chain_hash(entry.seq, entry.ts, entry.actor, entry.event_type, entry.payload_hash, prev_hash)
            if entry.hash != expected:
                return False, len(self._entries)
            prev_hash = entry.hash
        return True, len(self._entries)
