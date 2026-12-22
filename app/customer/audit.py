"""Append-only, hash-chained audit log (FDE Phase A).

Every agent and human action in a customer deployment is recorded here:
who acted, in what role, on which incident, and what happened. Each event
carries the hash of the previous event, so editing or deleting a past event
breaks the chain and is detected by ``verify()``. There is deliberately no
update or delete API.

Storage is JSON Lines on disk (one event per line), or in-memory when no
path is given (tests, ephemeral demos). A production deployment would ship
the same events to the customer's SIEM / immutable storage.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

GENESIS_HASH = "0" * 64


class AuditEvent(BaseModel):
    event_id: str
    timestamp: datetime
    customer_id: str
    actor_id: str
    actor_role: str
    action: str
    incident_id: str | None = None
    thread_id: str | None = None
    details: dict = Field(default_factory=dict)
    prev_hash: str
    event_hash: str

    def compute_hash(self) -> str:
        payload = self.model_dump(mode="json", exclude={"event_hash"})
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditLog:
    """Append-only audit trail with tamper-evident hash chaining."""

    def __init__(self, customer_id: str, path: str | Path | None = None) -> None:
        self.customer_id = customer_id
        self.path = Path(path) if path is not None else None
        self._lock = threading.Lock()
        self._memory: list[AuditEvent] = []
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def _stored_events(self) -> list[AuditEvent]:
        if self.path is None:
            return list(self._memory)
        if not self.path.exists():
            return []
        events = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(AuditEvent.model_validate_json(line))
        return events

    def append(
        self,
        *,
        actor_id: str,
        actor_role: str,
        action: str,
        incident_id: str | None = None,
        thread_id: str | None = None,
        details: dict | None = None,
    ) -> AuditEvent:
        with self._lock:
            existing = self._stored_events()
            prev_hash = existing[-1].event_hash if existing else GENESIS_HASH
            event = AuditEvent(
                event_id=uuid.uuid4().hex,
                timestamp=datetime.now(UTC),
                customer_id=self.customer_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action=action,
                incident_id=incident_id,
                thread_id=thread_id,
                details=details or {},
                prev_hash=prev_hash,
                event_hash="",
            )
            event.event_hash = event.compute_hash()
            if self.path is None:
                self._memory.append(event)
            else:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(event.model_dump_json() + "\n")
            return event

    def events(self, *, incident_id: str | None = None) -> list[AuditEvent]:
        stored = self._stored_events()
        if incident_id is None:
            return stored
        return [e for e in stored if e.incident_id == incident_id]

    def verify(self) -> bool:
        """True if every event hash and chain link is intact."""
        prev_hash = GENESIS_HASH
        for event in self._stored_events():
            if event.prev_hash != prev_hash:
                return False
            if event.compute_hash() != event.event_hash:
                return False
            prev_hash = event.event_hash
        return True
