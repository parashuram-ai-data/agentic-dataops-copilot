"""Validator agent (Phase 3): executes the patch in a DuckDB sandbox.

Builds a small synthetic ``source_data`` table exhibiting the incident's
defect, runs the proposed patch, and checks the output: it executes, the
contract columns exist, required fields have no nulls, and primary keys
are unique. Nothing touches a real warehouse.
"""

from __future__ import annotations

import duckdb

from app.schemas import (
    IncidentInput,
    IncidentType,
    PatchProposal,
    ValidationCheck,
    ValidationResult,
)

_CONTRACT_COLUMNS = {"id", "customer_id", "amount", "status", "event_ts", "updated_at"}


def _seed_sandbox(conn: duckdb.DuckDBPyConnection, kind: IncidentType) -> int:
    """Create source_data with the defect for this incident class."""
    if kind is IncidentType.SCHEMA_DRIFT:
        conn.execute(
            "CREATE TABLE source_data (id BIGINT, customer_id BIGINT, "
            "amount_usd DECIMAL(18,2), status VARCHAR, event_ts TIMESTAMP, "
            "updated_at TIMESTAMP)"
        )
        conn.execute(
            "INSERT INTO source_data SELECT i, 1000 + i, 10.0 * i, 'ok', "
            "TIMESTAMP '2026-12-21 02:00:00', TIMESTAMP '2026-12-21 02:00:00' "
            "FROM range(1, 21) AS t(i)"
        )
    elif kind is IncidentType.TYPE_FORMAT_CHANGE:
        conn.execute(
            "CREATE TABLE source_data (id BIGINT, customer_id BIGINT, "
            "amount DECIMAL(18,2), status VARCHAR, event_ts VARCHAR, "
            "updated_at TIMESTAMP)"
        )
        conn.execute(
            "INSERT INTO source_data SELECT i, 1000 + i, 10.0 * i, 'ok', "
            "'21/12/2026', TIMESTAMP '2026-12-21 02:00:00' "
            "FROM range(1, 21) AS t(i)"
        )
    else:
        conn.execute(
            "CREATE TABLE source_data (id BIGINT, customer_id BIGINT, "
            "amount DECIMAL(18,2), status VARCHAR, event_ts TIMESTAMP, "
            "updated_at TIMESTAMP)"
        )
        conn.execute(
            "INSERT INTO source_data SELECT i, 1000 + i, 10.0 * i, 'ok', "
            "TIMESTAMP '2026-12-21 02:00:00', TIMESTAMP '2026-12-21 02:00:00' "
            "FROM range(1, 21) AS t(i)"
        )
        if kind is IncidentType.NULL_SPIKE:
            conn.execute("UPDATE source_data SET customer_id = NULL WHERE id <= 12")
        elif kind is IncidentType.DUPLICATE_KEYS:
            conn.execute("INSERT INTO source_data SELECT * FROM source_data WHERE id <= 8")
    return conn.execute("SELECT count(*) FROM source_data").fetchone()[0]


class ValidatorAgent:
    name = "validator"

    def run(
        self, incident: IncidentInput, patch: PatchProposal, kind: IncidentType
    ) -> ValidationResult:
        checks: list[ValidationCheck] = []
        checks.append(
            ValidationCheck(
                name="guardrails",
                passed=patch.guardrail_ok,
                detail="; ".join(patch.guardrail_notes) or "read-only SELECT, no forbidden SQL",
            )
        )
        if not patch.guardrail_ok:
            return ValidationResult(
                passed=False, checks=checks, sandbox_rows_before=0, sandbox_rows_after=0
            )

        conn = duckdb.connect(":memory:")
        try:
            rows_before = _seed_sandbox(conn, kind)
            try:
                cursor = conn.execute(patch.sql)
                columns = [d[0] for d in cursor.description]
                rows = cursor.fetchall()
                checks.append(
                    ValidationCheck(
                        name="patch_executes",
                        passed=True,
                        detail=f"returned {len(rows)} rows",
                    )
                )
            except Exception as exc:  # noqa: BLE001 - reported as a failed check
                checks.append(
                    ValidationCheck(name="patch_executes", passed=False, detail=str(exc))
                )
                return ValidationResult(
                    passed=False,
                    checks=checks,
                    sandbox_rows_before=rows_before,
                    sandbox_rows_after=0,
                )

            missing = _CONTRACT_COLUMNS - set(columns)
            checks.append(
                ValidationCheck(
                    name="contract_columns",
                    passed=not missing,
                    detail=f"missing={sorted(missing)}" if missing else "all contract columns present",
                )
            )
            checks.append(
                ValidationCheck(
                    name="non_empty_output",
                    passed=len(rows) > 0,
                    detail=f"{len(rows)} rows after patch",
                )
            )
            if "customer_id" in columns:
                idx = columns.index("customer_id")
                nulls = sum(1 for row in rows if row[idx] is None)
                checks.append(
                    ValidationCheck(
                        name="no_null_customer_id",
                        passed=nulls == 0,
                        detail=f"{nulls} null customer_id rows",
                    )
                )
            if "id" in columns:
                idx = columns.index("id")
                ids = [row[idx] for row in rows]
                checks.append(
                    ValidationCheck(
                        name="unique_primary_key",
                        passed=len(ids) == len(set(ids)),
                        detail=f"{len(ids) - len(set(ids))} duplicate ids",
                    )
                )
            return ValidationResult(
                passed=all(check.passed for check in checks),
                checks=checks,
                sandbox_rows_before=rows_before,
                sandbox_rows_after=len(rows),
            )
        finally:
            conn.close()
