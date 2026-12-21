"""SQL guardrails: a generated patch must be read-only and non-destructive.

The Fix Generator (and any future LLM-generated patch) passes through here
before the Validator executes it in the sandbox, and again before a human
is asked to approve it.
"""

from __future__ import annotations

import re

_FORBIDDEN = [
    r"\bdrop\b",
    r"\btruncate\b",
    r"\balter\b",
    r"\bgrant\b",
    r"\brevoke\b",
    r"\bcreate\s+user\b",
    r"\bcopy\b.*\bto\b",
    r"\battach\b",
    r"\bpragma\b",
    r"\binstall\b",
    r"\bload\b",
]
_DELETE_OR_UPDATE = re.compile(r"\b(delete|update)\b", re.IGNORECASE)
_HAS_WHERE = re.compile(r"\bwhere\b", re.IGNORECASE)


def check_sql_safety(sql: str) -> tuple[bool, list[str]]:
    """Return (ok, notes). Only a single read-only SELECT/WITH is allowed."""
    notes: list[str] = []
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        return False, ["empty SQL"]
    if ";" in stripped:
        notes.append("multiple statements are not allowed")
    lowered = stripped.lower()
    if not (lowered.startswith(("select", "with"))):
        notes.append("patch must be a single SELECT/WITH query")
    for pattern in _FORBIDDEN:
        if re.search(pattern, lowered):
            notes.append(f"forbidden keyword matched: {pattern}")
    if _DELETE_OR_UPDATE.search(lowered) and not _HAS_WHERE.search(lowered):
        notes.append("DELETE/UPDATE without WHERE is blocked")
    elif _DELETE_OR_UPDATE.search(lowered):
        notes.append("DELETE/UPDATE is not allowed in a read-only patch")
    return (len(notes) == 0), notes
