#!/usr/bin/env python3
"""Provenance Manifest & Strict output_contract result.json Packager.

Pure Python stdlib. Preserves every field of the case's original output_contract
and case_id in /app/output/result.json while attaching honest status, provenance,
audit results, revision logs, and explicit uncertainties.
"""

from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_json(path: Optional[Path]) -> Dict[str, Any]:
    if not path or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8-sig"))


def build_provenance_manifest(
    case_id: str,
    trace_map: Dict[str, Any],
    diag: Dict[str, Any],
    audit: Dict[str, Any],
    script_path: Optional[str] = None,
    revisions: Optional[List[Dict[str, Any]]] = None,
    uncertainties: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "case_id": case_id,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "sources": trace_map.get("sources", []),
        "reproducible_script": script_path,
        "style_and_export": {
            "preset": diag.get("preset"),
            "palette": diag.get("palette"),
            "figsize_in": diag.get("figsize_in"),
            "font_resolution": diag.get("font_resolution"),
            "exported_files": diag.get("exported_files", {}),
        },
        "traceability_summary": {
            "primitive_count": len(trace_map.get("primitives", [])),
            "reverse_index_entries": len(trace_map.get("reverse_index", {})),
        },
        "audit_summary": {
            "overall_status": audit.get("overall_status"),
            "summary": audit.get("summary"),
        },
        "revisions": revisions or [],
        "uncertainties": uncertainties or [],
    }


def assemble_result_json(
    case_json_path: Optional[Path],
    output_dir: Path,
    audit_path: Optional[Path] = None,
    trace_path: Optional[Path] = None,
    diag_path: Optional[Path] = None,
    overrides_path: Optional[Path] = None,
    status: str = "completed",
    uncertainties: Optional[List[str]] = None,
    script_path: Optional[str] = None,
) -> Dict[str, Any]:
    case_doc = load_json(case_json_path)
    audit = load_json(audit_path)
    trace = load_json(trace_path)
    diag = load_json(diag_path)
    overrides = load_json(overrides_path)

    case_id = case_doc.get("case_id") or overrides.get("case_id") or "unknown_case"
    output_contract = case_doc.get("output_contract", {})

    # Start from output_contract skeleton so zero contract keys are ever dropped
    result: Dict[str, Any] = {}
    if isinstance(output_contract, dict):
        if "required" in output_contract and isinstance(output_contract["required"], list):
            for k in output_contract["required"]:
                result.setdefault(k, None)
        if "properties" in output_contract and isinstance(output_contract["properties"], dict):
            for k in output_contract["properties"].keys():
                result.setdefault(k, None)
        if "required" not in output_contract and "properties" not in output_contract:
            for k, v in output_contract.items():
                result[k] = v

    # Apply explicit case-specific field overrides
    for k, v in overrides.items():
        result[k] = v

    result["case_id"] = case_id
    result.setdefault("status", status)
    result.setdefault("exported_files", diag.get("exported_files", {}))
    result.setdefault("audit_status", audit.get("overall_status", "UNAUDITED"))
    result.setdefault("sources", [s.get("source_file") for s in trace.get("sources", [])])
    result.setdefault("uncertainties", uncertainties or [])

    # Validate that no required contract key is missing
    required_keys: List[str] = ["case_id"]
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required"), list):
            required_keys.extend(output_contract["required"])
        elif "properties" not in output_contract:
            required_keys.extend(output_contract.keys())

    missing_keys = [k for k in required_keys if k not in result]
    null_required = [k for k in required_keys if k in result and result[k] is None]

    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    manifest = build_provenance_manifest(
        case_id=case_id,
        trace_map=trace,
        diag=diag,
        audit=audit,
        script_path=script_path,
        uncertainties=uncertainties,
    )
    manifest_path = output_dir / "provenance_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "result_path": str(result_path),
        "manifest_path": str(manifest_path),
        "case_id": case_id,
        "missing_contract_keys": missing_keys,
        "null_required_keys": null_required,
        "valid": len(missing_keys) == 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble provenance_manifest.json and contract-compliant result.json.")
    parser.add_argument("--case-json", default=None, help="Path to /input/case.json")
    parser.add_argument("--output-dir", required=True, help="Output directory (e.g. /app/output)")
    parser.add_argument("--audit", default=None, help="Path to audit_report.json")
    parser.add_argument("--trace", default=None, help="Path to traceability_map.json")
    parser.add_argument("--diag", default=None, help="Path to render_diagnostics.json")
    parser.add_argument("--overrides", default=None, help="Optional JSON file with case-specific result.json fields")
    parser.add_argument("--status", default="completed", help="Execution status (completed/partial/failed)")
    parser.add_argument("--script", default=None, help="Optional reproducible script path to record in provenance")
    parser.add_argument("--uncertainty", action="append", default=[], help="Explicit uncertainty/limitation note")
    args = parser.parse_args()

    summary = assemble_result_json(
        case_json_path=Path(args.case_json) if args.case_json else None,
        output_dir=Path(args.output_dir),
        audit_path=Path(args.audit) if args.audit else None,
        trace_path=Path(args.trace) if args.trace else None,
        diag_path=Path(args.diag) if args.diag else None,
        overrides_path=Path(args.overrides) if args.overrides else None,
        status=args.status,
        uncertainties=args.uncertainty,
        script_path=args.script,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
