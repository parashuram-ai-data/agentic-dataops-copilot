"""Synthetic, labelled pipeline incidents.

All data is generated locally with a fixed seed — no employer or production
data. 50 incidents by default: 10 per failure class. Metrics include noise
and mild overlap between classes so the triage baseline is measured, not
handed a trivially separable dataset.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from app.schemas import (
    Column,
    DataQualityMetrics,
    IncidentInput,
    IncidentType,
    LabelledIncident,
)

PIPELINES = [
    ("adf_orders_ingest", "silver.orders"),
    ("adf_customers_cdc", "silver.customers"),
    ("databricks_payments_etl", "gold.payments_daily"),
    ("adf_inventory_snapshot", "silver.inventory"),
    ("databricks_clickstream_etl", "bronze.clickstream"),
]

BASE_SCHEMA = [
    Column(name="id", data_type="bigint", nullable=False),
    Column(name="customer_id", data_type="bigint", nullable=False),
    Column(name="amount", data_type="decimal(18,2)"),
    Column(name="status", data_type="string"),
    Column(name="event_ts", data_type="timestamp"),
    Column(name="updated_at", data_type="timestamp"),
]

CLASSES = [
    IncidentType.SCHEMA_DRIFT,
    IncidentType.NULL_SPIKE,
    IncidentType.DUPLICATE_KEYS,
    IncidentType.TYPE_FORMAT_CHANGE,
    IncidentType.LATE_DATA,
]

ROOT_CAUSES = {
    IncidentType.SCHEMA_DRIFT: (
        "Upstream renamed/dropped a column without notice; the pipeline still "
        "references the old column name."
    ),
    IncidentType.NULL_SPIKE: (
        "Upstream source started emitting nulls for a required field, "
        "breaching the data-quality threshold."
    ),
    IncidentType.DUPLICATE_KEYS: (
        "A replayed/retried upstream batch re-delivered rows, creating "
        "duplicate primary keys."
    ),
    IncidentType.TYPE_FORMAT_CHANGE: (
        "Upstream changed a field's format/type (e.g. date format), so "
        "parsing now fails for a large share of rows."
    ),
    IncidentType.LATE_DATA: (
        "The upstream source delivered late, so the scheduled run processed "
        "a partial/empty partition."
    ),
}

FIX_CLASSES = {
    IncidentType.SCHEMA_DRIFT: "schema_mapping_update",
    IncidentType.NULL_SPIKE: "null_handling_and_source_contract",
    IncidentType.DUPLICATE_KEYS: "deduplication_upsert",
    IncidentType.TYPE_FORMAT_CHANGE: "parser_format_update",
    IncidentType.LATE_DATA: "backfill_and_freshness_sla",
}


def _metrics(rng: random.Random, kind: IncidentType) -> DataQualityMetrics:
    expected = rng.choice([50_000, 120_000, 250_000, 480_000])
    base = {
        "row_count": expected,
        "expected_row_count": expected,
        "null_rate": round(rng.uniform(0.002, 0.02), 4),
        "baseline_null_rate": 0.01,
        "duplicate_key_rate": round(rng.uniform(0.0, 0.002), 4),
        "parse_error_rate": round(rng.uniform(0.0, 0.003), 4),
        "freshness_lag_hours": round(rng.uniform(0.2, 1.5), 2),
    }
    if kind is IncidentType.NULL_SPIKE:
        base["null_rate"] = round(rng.uniform(0.30, 0.75), 4)
    elif kind is IncidentType.DUPLICATE_KEYS:
        base["duplicate_key_rate"] = round(rng.uniform(0.08, 0.40), 4)
        base["row_count"] = int(expected * rng.uniform(1.08, 1.40))
    elif kind is IncidentType.TYPE_FORMAT_CHANGE:
        base["parse_error_rate"] = round(rng.uniform(0.25, 0.80), 4)
    elif kind is IncidentType.LATE_DATA:
        base["freshness_lag_hours"] = round(rng.uniform(6.0, 30.0), 2)
        base["row_count"] = int(expected * rng.uniform(0.0, 0.35))
    elif kind is IncidentType.SCHEMA_DRIFT:
        base["row_count"] = 0
    return DataQualityMetrics(**base)


def _schema_after(rng: random.Random, kind: IncidentType) -> list[Column]:
    schema = [c.model_copy() for c in BASE_SCHEMA]
    if kind is IncidentType.SCHEMA_DRIFT:
        # Rename `amount` -> `amount_usd` upstream without notice.
        schema = [
            Column(name="amount_usd", data_type=c.data_type, nullable=c.nullable)
            if c.name == "amount"
            else c
            for c in schema
        ]
    elif kind is IncidentType.TYPE_FORMAT_CHANGE:
        schema = [
            Column(name=c.name, data_type="string", nullable=c.nullable)
            if c.name == "event_ts"
            else c
            for c in schema
        ]
    return schema


def _logs(rng: random.Random, kind: IncidentType, pipeline: str, table: str) -> list[str]:
    ts = "2026-12-21T02:00:00Z"
    common = [
        f"{ts} INFO  pipeline={pipeline} run started trigger=schedule",
        f"{ts} INFO  source connected table={table}",
    ]
    specific = {
        IncidentType.SCHEMA_DRIFT: [
            (
                f"{ts} ERROR AnalysisException: cannot resolve 'amount' given input "
                "columns [id, customer_id, amount_usd, status, event_ts, updated_at]"
            ),
            (
                f"{ts} ERROR schema mismatch detected for {table}: expected column "
                "'amount' not found"
            ),
            f"{ts} ERROR pipeline={pipeline} failed stage=transform",
        ],
        IncidentType.NULL_SPIKE: [
            f"{ts} WARN  data quality check: null_rate(customer_id) above threshold",
            f"{ts} ERROR DQ gate failed: required field customer_id has excessive nulls",
            f"{ts} ERROR pipeline={pipeline} quarantined batch table={table}",
        ],
        IncidentType.DUPLICATE_KEYS: [
            f"{ts} WARN  duplicate primary keys detected on id in {table}",
            f"{ts} ERROR merge failed: multiple source rows matched target key id",
            f"{ts} INFO  upstream batch replay suspected (same batch_id seen twice)",
        ],
        IncidentType.TYPE_FORMAT_CHANGE: [
            (
                f"{ts} ERROR parse failures: event_ts value '21/12/2026' does not match "
                "expected format yyyy-MM-dd HH:mm:ss"
            ),
            f"{ts} WARN  cast errors rising in stage=parse column=event_ts",
            f"{ts} ERROR pipeline={pipeline} failed DQ gate parse_error_rate",
        ],
        IncidentType.LATE_DATA: [
            f"{ts} WARN  source partition not yet available; freshness SLA breached",
            f"{ts} WARN  row count far below expected for {table}; upstream late",
            f"{ts} INFO  pipeline={pipeline} completed with partial data",
        ],
    }
    logs = common + specific[kind]
    # Occasional noise line so keyword matching alone is not the whole story.
    if rng.random() < 0.25:
        logs.append(f"{ts} INFO  retry policy: max_retries=3 backoff=exponential")
    return logs


def generate_incidents(count_per_class: int = 10, seed: int = 42) -> list[LabelledIncident]:
    """Generate a deterministic labelled dataset (default: 50 incidents)."""
    rng = random.Random(seed)
    base_time = datetime(2026, 12, 21, 2, 0, tzinfo=UTC)
    incidents: list[LabelledIncident] = []
    counter = 0
    for kind in CLASSES:
        for _ in range(count_per_class):
            counter += 1
            pipeline, table = PIPELINES[rng.randrange(len(PIPELINES))]
            incident = IncidentInput(
                incident_id=f"INC-{counter:04d}",
                pipeline_name=pipeline,
                table_name=table,
                detected_at=base_time + timedelta(hours=counter),
                logs=_logs(rng, kind, pipeline, table),
                schema_before=[c.model_copy() for c in BASE_SCHEMA],
                schema_after=_schema_after(rng, kind),
                metrics=_metrics(rng, kind),
            )
            incidents.append(
                LabelledIncident(
                    incident=incident,
                    ground_truth_type=kind,
                    ground_truth_root_cause=ROOT_CAUSES[kind],
                    expected_fix_class=FIX_CLASSES[kind],
                )
            )
    rng.shuffle(incidents)
    return incidents
