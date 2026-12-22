"""Command-line interface.

Examples:
    dataops-copilot demo                 # diagnose one incident (Phase 1 pipeline)
    dataops-copilot demo --graph         # LangGraph + tools + runbook RAG (Phase 2)
    dataops-copilot demo --graph --provider azure_openai
    dataops-copilot search-runbooks "schema drift column renamed"
    dataops-copilot tools                # MCP-compatible tool descriptors
    dataops-copilot eval-baseline        # triage accuracy on 50 labelled incidents
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.incidents import generate_incidents
from app.llm import get_provider
from app.pipeline import DiagnosisPipeline
from app.rag import default_runbook_store
from app.schemas import IncidentType
from app.tools.registry import build_default_registry


def _demo(args: argparse.Namespace) -> int:
    incidents = generate_incidents(seed=args.seed)
    labelled = next(
        (i for i in incidents if i.incident.incident_id == args.incident_id),
        incidents[0],
    )
    if args.graph:
        from app.graph import run_graph

        decision = True if args.approve else (False if args.reject else None)
        result = run_graph(
            labelled.incident,
            provider=get_provider(args.provider),
            auto_decision=decision,
        )
    else:
        result = DiagnosisPipeline().run(labelled.incident)

    if args.json:
        print(result.model_dump_json(indent=2))
        return 0

    inc = labelled.incident
    print(f"Incident {inc.incident_id}: pipeline={inc.pipeline_name} table={inc.table_name}")
    print("\nAgent trace:")
    for step in result.agent_trace:
        print(f"  - {step}")
    print(f"\nClassification: {result.classification.incident_type.value} "
          f"(severity={result.classification.severity.value}, "
          f"confidence={result.classification.confidence:.2f})")
    print(f"Root cause: {result.report.root_cause}")
    print("\nEvidence:")
    for ev in result.report.evidence:
        print(f"  [{ev.source}] {ev.detail}")
    if result.evidence_bundle and result.evidence_bundle.runbook_hits:
        print("\nRunbook citations:")
        for hit in result.evidence_bundle.runbook_hits:
            print(f"  [{hit.citation_id}] score={hit.score:.3f}")
    print(f"\nRecommended fix class: {result.report.recommended_fix_class}")
    print("Next steps:")
    for step in result.report.next_steps:
        print(f"  - {step}")
    if result.patch:
        print(f"\nProposed patch ({result.patch.fix_class}):")
        print(f"  {result.patch.sql}")
        print(f"  {result.patch.explanation}")
    if result.validation:
        status = "PASSED" if result.validation.passed else "FAILED"
        print(f"\nSandbox validation: {status} "
              f"(rows {result.validation.sandbox_rows_before} -> "
              f"{result.validation.sandbox_rows_after})")
        for check in result.validation.checks:
            mark = "ok " if check.passed else "FAIL"
            print(f"  [{mark}] {check.name}: {check.detail}")
    print(f"\nApproval status: {result.approval_status.value} "
          f"(diagnosed in {result.duration_ms} ms)")
    if result.approval_status.value == "awaiting_approval":
        print("Run paused at human approval. Re-run with --approve or --reject, "
              "or use the API/UI to decide.")
    return 0


def _eval_baseline(args: argparse.Namespace) -> int:
    incidents = generate_incidents(seed=args.seed)
    pipeline = DiagnosisPipeline()
    correct = 0
    per_class: dict[IncidentType, list[int]] = {}
    for labelled in incidents:
        result = pipeline.run(labelled.incident)
        ok = result.classification.incident_type is labelled.ground_truth_type
        correct += int(ok)
        bucket = per_class.setdefault(labelled.ground_truth_type, [0, 0])
        bucket[0] += int(ok)
        bucket[1] += 1

    print(f"Baseline triage accuracy: {correct}/{len(incidents)} "
          f"= {correct / len(incidents):.1%} (seed={args.seed})")
    for kind in sorted(per_class, key=lambda k: k.value):
        hits, total = per_class[kind]
        print(f"  {kind.value:20s} {hits}/{total}")
    print("\nNote: synthetic dataset; this is the deterministic baseline the "
          "Phase 2 LLM agent must beat.")
    return 0


def _generate(args: argparse.Namespace) -> int:
    incidents = generate_incidents(count_per_class=args.per_class, seed=args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = [i.model_dump(mode="json") for i in incidents]
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {len(incidents)} labelled incidents to {out}")
    return 0


def _search_runbooks(args: argparse.Namespace) -> int:
    hits = default_runbook_store().search(args.query, top_k=args.top_k)
    for hit in hits:
        print(f"[{hit.citation_id}] score={hit.score:.3f} file={hit.source_file}")
        print(f"  {hit.text.splitlines()[0]}")
    return 0


def _tools(args: argparse.Namespace) -> int:
    incident = generate_incidents(seed=42)[0].incident
    registry = build_default_registry(incident)
    print(json.dumps(registry.descriptors(), indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dataops-copilot")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="Diagnose one incident end-to-end")
    demo.add_argument("--incident-id", default=None)
    demo.add_argument("--seed", type=int, default=42)
    demo.add_argument("--json", action="store_true")
    demo.add_argument("--graph", action="store_true", help="Use the LangGraph workflow")
    demo.add_argument(
        "--provider",
        default="deterministic",
        choices=["deterministic", "azure_openai"],
    )
    demo.add_argument("--approve", action="store_true", help="Approve the patch")
    demo.add_argument("--reject", action="store_true", help="Reject the patch")
    demo.set_defaults(func=_demo)

    search = sub.add_parser("search-runbooks", help="Search runbooks via RAG")
    search.add_argument("query")
    search.add_argument("--top-k", type=int, default=3)
    search.set_defaults(func=_search_runbooks)

    tools = sub.add_parser("tools", help="Print MCP-compatible tool descriptors")
    tools.set_defaults(func=_tools)

    ev = sub.add_parser("eval-baseline", help="Measure baseline triage accuracy")
    ev.add_argument("--seed", type=int, default=42)
    ev.set_defaults(func=_eval_baseline)

    gen = sub.add_parser("generate", help="Write the labelled incident dataset to JSON")
    gen.add_argument("--per-class", type=int, default=10)
    gen.add_argument("--seed", type=int, default=42)
    gen.add_argument("--out", default="data/generated/incidents.json")
    gen.set_defaults(func=_generate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
