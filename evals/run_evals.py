"""Full eval suite (Phase 4) — run in CI with quality gates.

    python -m evals.run_evals [--json] [--provider deterministic]

Measures, on the clean set and the harder ambiguous set:
classification accuracy, fix-class match, runbook top-1 retrieval,
sandbox patch-validation pass rate, and latency p50/p95.
Exits non-zero if a gate fails, so CI blocks regressions.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time

from app.graph import run_graph
from app.incidents import generate_incidents
from app.incidents_hard import generate_hard_incidents
from app.llm import get_provider
from app.schemas import LabelledIncident

GATES = {
    "clean_classification_accuracy": 0.95,
    "clean_patch_validation_rate": 0.95,
    "clean_runbook_top1_rate": 0.90,
    "hard_classification_accuracy": 0.50,  # honest floor; raise as it improves
}


def evaluate(labelled_incidents: list[LabelledIncident], provider) -> dict:
    classification_hits = 0
    fix_hits = 0
    runbook_hits = 0
    validation_hits = 0
    latencies_ms: list[float] = []
    failures: list[dict] = []

    for labelled in labelled_incidents:
        start = time.perf_counter()
        result = run_graph(labelled.incident, provider=provider, auto_decision=True)
        latencies_ms.append((time.perf_counter() - start) * 1000)

        correct = result.classification.incident_type is labelled.ground_truth_type
        classification_hits += correct
        fix_hits += result.report.recommended_fix_class == labelled.expected_fix_class
        hits = result.evidence_bundle.runbook_hits if result.evidence_bundle else []
        runbook_hits += bool(hits) and labelled.ground_truth_type.value in hits[0].source_file
        validation_hits += bool(result.validation and result.validation.passed)
        if not correct:
            failures.append(
                {
                    "incident_id": labelled.incident.incident_id,
                    "expected": labelled.ground_truth_type.value,
                    "predicted": result.classification.incident_type.value,
                    "confidence": result.classification.confidence,
                }
            )

    n = len(labelled_incidents)
    ordered = sorted(latencies_ms)
    return {
        "n": n,
        "classification_accuracy": round(classification_hits / n, 4),
        "fix_class_match_rate": round(fix_hits / n, 4),
        "runbook_top1_rate": round(runbook_hits / n, 4),
        "patch_validation_rate": round(validation_hits / n, 4),
        "latency_p50_ms": round(statistics.median(ordered), 2),
        "latency_p95_ms": round(ordered[min(n - 1, int(n * 0.95))], 2),
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the full eval suite")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--provider", default="deterministic")
    args = parser.parse_args(argv)

    provider = get_provider(args.provider)
    report = {
        "provider": provider.name,
        "clean": evaluate(generate_incidents(), provider),
        "hard": evaluate(generate_hard_incidents(), provider),
    }
    checks = {
        "clean_classification_accuracy": report["clean"]["classification_accuracy"],
        "clean_patch_validation_rate": report["clean"]["patch_validation_rate"],
        "clean_runbook_top1_rate": report["clean"]["runbook_top1_rate"],
        "hard_classification_accuracy": report["hard"]["classification_accuracy"],
    }
    gate_results = {
        name: {"value": checks[name], "gate": gate, "passed": checks[name] >= gate}
        for name, gate in GATES.items()
    }
    report["gates"] = gate_results
    all_passed = all(g["passed"] for g in gate_results.values())

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for name in ("clean", "hard"):
            r = report[name]
            print(
                f"{name}: n={r['n']} accuracy={r['classification_accuracy']:.2%} "
                f"fix_match={r['fix_class_match_rate']:.2%} "
                f"runbook_top1={r['runbook_top1_rate']:.2%} "
                f"patch_validation={r['patch_validation_rate']:.2%} "
                f"p50={r['latency_p50_ms']}ms p95={r['latency_p95_ms']}ms"
            )
            for failure in r["failures"]:
                print(f"  miss {failure}")
        for name, gate in gate_results.items():
            mark = "ok " if gate["passed"] else "FAIL"
            print(f"[{mark}] {name}: {gate['value']:.2%} (gate {gate['gate']:.0%})")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
