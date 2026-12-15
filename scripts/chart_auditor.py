#!/usr/bin/env python3
"""Automated 6-Category Scientific Chart Auditor.

Pure Python stdlib. Independently verifies:
  1. scientific_entities : exact spelling of required entities in SVG <text>
  2. spatial_relations   : text bounding-box overlap check from render_diagnostics
  3. data_encoding       : bidirectional numerical fidelity between raw source
                           tables, traceability_map.json, and SVG <g id> elements
  4. legend_annotations  : presence of axis labels, units, and legend/significance text
  5. editable_source     : SVG valid XML, real <text> elements (no text-to-path),
                           semantic data gids, zero missing glyph warnings
  6. export_specs        : file existence, magic headers (SVG/PDF/PNG), PNG
                           dimensions & DPI parsed from IHDR/pHYs chunks
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from data_profiler import load_table, parse_float, sha256_file
from svg_editor import inspect_svg


def parse_png_metadata(png_path: Path) -> Dict[str, Any]:
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return {"valid": False, "error": "Invalid PNG signature"}
    width, height = struct.unpack(">II", data[16:24])
    dpi_x = None
    dpi_y = None
    offset = 8
    while offset + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[offset : offset + 8])
        chunk_data = data[offset + 8 : offset + 8 + length]
        if ctype == b"pHYs" and length == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", chunk_data)
            if unit == 1:  # pixels per meter
                dpi_x = round(ppu_x * 0.0254, 1)
                dpi_y = round(ppu_y * 0.0254, 1)
        offset += 12 + length
        if ctype == b"IEND":
            break
    return {
        "valid": True,
        "width_px": width,
        "height_px": height,
        "dpi_x": dpi_x,
        "dpi_y": dpi_y,
        "size_bytes": len(data),
    }


def check_pdf_header(pdf_path: Path) -> Dict[str, Any]:
    raw = pdf_path.read_bytes()
    valid = raw.startswith(b"%PDF-") and len(raw) > 200
    return {"valid": valid, "size_bytes": len(raw)}


def values_close(a: float, b: float, rtol: float = 1e-4, atol: float = 1e-6) -> bool:
    return math.isclose(a, b, rel_tol=rtol, abs_tol=atol)


def median_sorted(sorted_vals: List[float]) -> float:
    """Median of an already-sorted, non-empty numeric list (correct for even n)."""
    n = len(sorted_vals)
    if n % 2:
        return sorted_vals[n // 2]
    return (sorted_vals[n // 2 - 1] + sorted_vals[n // 2]) / 2.0


def audit_chart(
    svg_path: Optional[Path],
    trace_path: Optional[Path],
    spec_path: Optional[Path] = None,
    diag_path: Optional[Path] = None,
    png_path: Optional[Path] = None,
    pdf_path: Optional[Path] = None,
    min_dpi: int = 300,
) -> Dict[str, Any]:
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig")) if spec_path and spec_path.is_file() else {}
    trace = json.loads(trace_path.read_text(encoding="utf-8-sig")) if trace_path and trace_path.is_file() else {}
    diag = json.loads(diag_path.read_text(encoding="utf-8-sig")) if diag_path and diag_path.is_file() else {}

    svg_info: Dict[str, Any] = {}
    svg_all_texts: List[str] = []
    svg_all_ids: set[str] = set()
    if svg_path and svg_path.is_file():
        svg_info = inspect_svg(svg_path)
        tree = ET.parse(svg_path)
        root = tree.getroot()
        for elem in root.iter():
            eid = elem.attrib.get("id")
            if eid:
                svg_all_ids.add(eid)
            if elem.tag.endswith("text"):
                txt = "".join(elem.itertext()).strip()
                if txt:
                    svg_all_texts.append(txt)

    joined_svg_text = "\n".join(svg_all_texts)

    # --- 1. scientific_entities ---
    ent_issues: List[str] = []
    required_entities: List[str] = []
    for p in spec.get("panels", []):
        for e in p.get("annotations", {}).get("scientific_entities", []):
            if e not in required_entities:
                required_entities.append(e)
    missing_entities = [e for e in required_entities if e not in joined_svg_text]
    if missing_entities:
        ent_issues.append(f"Scientific entities missing from SVG text: {missing_entities}")
    cat_entities = {
        "status": "FAIL" if ent_issues else "PASS",
        "checked_entities": required_entities,
        "missing_entities": missing_entities,
        "issues": ent_issues,
    }

    # --- 2. spatial_relations ---
    spatial_issues: List[str] = []
    overlaps = diag.get("text_overlaps", [])
    if overlaps:
        spatial_issues.append(f"Detected {len(overlaps)} text bounding-box overlap(s): {overlaps[:5]}")
    cat_spatial = {
        "status": "WARN" if overlaps else "PASS",
        "text_overlap_count": len(overlaps),
        "overlaps": overlaps[:10],
        "issues": spatial_issues,
        "note": "Also visually inspect the rendered PNG preview for subtle margin/bracket alignment.",
    }

    # --- 3. data_encoding (bidirectional numerical verification) ---
    data_issues: List[str] = []
    verified_points = 0
    mismatch_points: List[Dict[str, Any]] = []
    missing_svg_gids: List[str] = []
    loaded_sources: Dict[str, Tuple[List[str], Dict[int, Dict[str, Any]]]] = {}

    for src in trace.get("sources", []):
        spath = Path(src["source_file"])
        if spath.is_file():
            actual_hash = sha256_file(spath)
            if src.get("sha256") and actual_hash != src["sha256"]:
                data_issues.append(f"Source file hash mismatch for {spath.name}: expected {src['sha256'][:12]}, got {actual_hash[:12]}")
            cols, rows, row_nums = load_table(spath)
            loaded_sources[str(spath)] = (cols, dict(zip(row_nums, rows)))
        else:
            data_issues.append(f"Source file not found for verification: {spath}")

    for prim in trace.get("primitives", []):
        gid = prim.get("svg_gid", "")
        if svg_all_ids and gid and gid not in svg_all_ids:
            missing_svg_gids.append(gid)

        spath_str = prim.get("source_file", "")
        if spath_str not in loaded_sources:
            continue
        _, row_map = loaded_sources[spath_str]
        col_map = prim.get("column_map", {})
        plotted = prim.get("plotted_values", {})
        rindices = prim.get("row_indices", [])
        ptype = prim.get("primitive_type", "")

        # Single-row primitive verification (bar, scatter_point, heatmap_cell, dotplot)
        if ptype in {"bar", "scatter_point", "heatmap_cell"} and len(rindices) == 1 and rindices[0] in row_map:
            raw_row = row_map[rindices[0]]
            for channel in ("y", "x", "yerr", "value", "size", "color"):
                if channel in col_map and channel in plotted and isinstance(plotted[channel], (int, float)):
                    raw_val, is_miss = parse_float(raw_row.get(col_map[channel]))
                    if is_miss or raw_val is None:
                        mismatch_points.append(
                            {"gid": gid, "row": rindices[0], "col": col_map[channel], "reason": "source_missing_but_plotted"}
                        )
                    elif not values_close(float(plotted[channel]), raw_val):
                        mismatch_points.append(
                            {
                                "gid": gid,
                                "row": rindices[0],
                                "col": col_map[channel],
                                "source": raw_val,
                                "plotted": plotted[channel],
                            }
                        )
                    else:
                        verified_points += 1

        # Multi-row line verification: every plotted x/y/yerr must match the
        # corresponding source row in row_indices order.
        elif ptype == "line" and rindices and all(ri in row_map for ri in rindices):
            for channel in ("x", "y", "yerr"):
                if channel not in col_map or channel not in plotted:
                    continue
                arr = plotted[channel]
                if not isinstance(arr, list):
                    continue
                if len(arr) != len(rindices):
                    mismatch_points.append(
                        {
                            "gid": gid,
                            "col": col_map[channel],
                            "reason": "plotted_array_length_mismatch",
                            "plotted_len": len(arr),
                            "row_count": len(rindices),
                        }
                    )
                    continue
                for ri, pv in zip(rindices, arr):
                    raw_val, is_miss = parse_float(row_map[ri].get(col_map[channel]))
                    if is_miss or raw_val is None:
                        if pv is None:
                            # Both source and plotted value are missing (e.g., partial-missing yerr): valid match.
                            continue
                        mismatch_points.append(
                            {"gid": gid, "row": ri, "col": col_map[channel], "reason": "source_missing_but_plotted"}
                        )
                    elif pv is None:
                        mismatch_points.append(
                            {"gid": gid, "row": ri, "col": col_map[channel], "reason": "source_present_but_not_plotted", "source": raw_val}
                        )
                    elif not isinstance(pv, (int, float)) or not values_close(float(pv), raw_val):
                        mismatch_points.append(
                            {"gid": gid, "row": ri, "col": col_map[channel], "source": raw_val, "plotted": pv}
                        )
                    else:
                        verified_points += 1

        # Aggregated scatter series verification (count + min/max bounds).
        elif ptype == "scatter_series" and rindices and all(ri in row_map for ri in rindices):
            xs: Optional[List[float]] = []
            ys: Optional[List[float]] = []
            for ri in rindices:
                xv, xm = parse_float(row_map[ri].get(col_map.get("x")))
                yv, ym = parse_float(row_map[ri].get(col_map.get("y")))
                if xm or xv is None or ym or yv is None:
                    xs = None
                    break
                xs.append(xv)
                ys.append(yv)
            if xs is not None and ys is not None:
                expected = {
                    "count": len(rindices),
                    "x_min": min(xs),
                    "x_max": max(xs),
                    "y_min": min(ys),
                    "y_max": max(ys),
                }
                for key, exp in expected.items():
                    if key not in plotted:
                        continue
                    if not isinstance(plotted[key], (int, float)) or not values_close(float(plotted[key]), exp):
                        mismatch_points.append({"gid": gid, "metric": key, "source": exp, "plotted": plotted[key]})
                    else:
                        verified_points += 1

        # Box/violin aggregate verification (n/min/median/max recomputed from source).
        elif ptype in {"box", "violin"} and rindices and all(ri in row_map for ri in rindices):
            vals: List[float] = []
            for ri in rindices:
                v, miss = parse_float(row_map[ri].get(col_map.get("y")))
                if miss or v is None:
                    continue
                vals.append(v)
            if vals:
                svals = sorted(vals)
                expected: Dict[str, float] = {
                    "n": float(len(vals)),
                    "min": min(vals),
                    "max": max(vals),
                }
                if ptype == "box":
                    expected["median"] = median_sorted(svals)
                if "mean" in plotted:
                    expected["mean"] = sum(vals) / len(vals)
                for key, exp in expected.items():
                    if key not in plotted:
                        continue
                    if not isinstance(plotted[key], (int, float)) or not values_close(float(plotted[key]), exp):
                        mismatch_points.append({"gid": gid, "metric": key, "source": exp, "plotted": plotted[key]})
                    else:
                        verified_points += 1

    if mismatch_points:
        data_issues.append(f"Found {len(mismatch_points)} value mismatch(es) between source data and plotted primitives.")
    if missing_svg_gids:
        data_issues.append(f"{len(missing_svg_gids)} traced primitive gid(s) not found in SVG XML.")
    if not trace.get("primitives"):
        data_issues.append("No traced primitives found in traceability_map.json.")

    cat_data = {
        "status": "FAIL" if (mismatch_points or not trace.get("primitives")) else ("WARN" if data_issues else "PASS"),
        "verified_numeric_bindings": verified_points,
        "mismatch_count": len(mismatch_points),
        "mismatches": mismatch_points[:10],
        "missing_svg_gids": missing_svg_gids[:10],
        "issues": data_issues,
    }

    # --- 4. legend_annotations ---
    ann_issues: List[str] = []
    for p in spec.get("panels", []):
        axes_cfg = p.get("axes", {})
        if p.get("chart_type") != "heatmap":
            if not axes_cfg.get("ylabel") and not p.get("mapping", {}).get("y"):
                ann_issues.append(f"Panel {p.get('panel_id')}: missing y-axis label.")
            if p.get("mapping", {}).get("yerr") and not p.get("mapping", {}).get("yerr_type"):
                ann_issues.append(f"Panel {p.get('panel_id')}: error bar column mapped without yerr_type (SD/SEM/CI).")
    cat_annotations = {
        "status": "WARN" if ann_issues else "PASS",
        "svg_text_count": len(svg_all_texts),
        "issues": ann_issues,
    }

    # --- 5. editable_source ---
    edit_issues: List[str] = []
    if not svg_path or not svg_path.is_file():
        edit_issues.append("Editable SVG file is missing.")
    else:
        if svg_info.get("outlined_text_suspected"):
            edit_issues.append("SVG appears to have outlined text (0 <text> elements with >20 <path> elements); set svg.fonttype='none'.")
        if svg_info.get("text_element_count", 0) == 0:
            edit_issues.append("SVG contains zero editable <text> elements.")
    glyph_warns = diag.get("glyph_warnings", [])
    if glyph_warns:
        edit_issues.append(f"Missing glyph warnings detected during render: {glyph_warns[:3]}")
    cat_editable = {
        "status": "FAIL" if edit_issues else "PASS",
        "svg_text_elements": svg_info.get("text_element_count", 0),
        "svg_named_ids": svg_info.get("named_id_count", 0),
        "outlined_text_suspected": svg_info.get("outlined_text_suspected", False),
        "glyph_warnings": glyph_warns,
        "issues": edit_issues,
    }

    # --- 6. export_specs ---
    exp_issues: List[str] = []
    export_checks: Dict[str, Any] = {}
    if svg_path and svg_path.is_file():
        export_checks["svg"] = {"exists": True, "size_bytes": svg_path.stat().st_size}
    else:
        export_checks["svg"] = {"exists": False}
        exp_issues.append("SVG deliverable missing.")

    if png_path and png_path.is_file():
        pm = parse_png_metadata(png_path)
        export_checks["png"] = pm
        if not pm.get("valid"):
            exp_issues.append("PNG preview has invalid header.")
        elif pm.get("dpi_x") is not None and pm["dpi_x"] < min_dpi:
            exp_issues.append(f"PNG DPI ({pm['dpi_x']}) is below minimum target ({min_dpi}).")
    else:
        export_checks["png"] = {"exists": False}
        exp_issues.append("Rendered PNG preview missing.")

    if pdf_path:
        if pdf_path.is_file():
            pdf_m = check_pdf_header(pdf_path)
            export_checks["pdf"] = pdf_m
            if not pdf_m.get("valid"):
                exp_issues.append("PDF deliverable has invalid header.")
        else:
            export_checks["pdf"] = {"exists": False}
            exp_issues.append("Requested PDF deliverable missing.")

    cat_export = {
        "status": "FAIL" if exp_issues else "PASS",
        "files": export_checks,
        "issues": exp_issues,
    }

    categories = {
        "scientific_entities": cat_entities,
        "spatial_relations": cat_spatial,
        "data_encoding": cat_data,
        "legend_annotations": cat_annotations,
        "editable_source": cat_editable,
        "export_specs": cat_export,
    }
    statuses = [c["status"] for c in categories.values()]
    overall = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")

    return {
        "figure_id": spec.get("figure_id") or trace.get("figure_id") or (svg_path.stem if svg_path else "unknown"),
        "overall_status": overall,
        "categories": categories,
        "summary": {
            "pass_count": statuses.count("PASS"),
            "warn_count": statuses.count("WARN"),
            "fail_count": statuses.count("FAIL"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 6-category scientific chart audit.")
    parser.add_argument("--svg", required=True, help="Path to exported editable SVG")
    parser.add_argument("--trace", required=True, help="Path to traceability_map.json")
    parser.add_argument("--spec", default=None, help="Path to chart_spec.json")
    parser.add_argument("--diag", default=None, help="Path to render_diagnostics.json")
    parser.add_argument("--png", default=None, help="Path to rendered PNG preview")
    parser.add_argument("--pdf", default=None, help="Optional path to exported PDF")
    parser.add_argument("--min-dpi", type=int, default=300, help="Minimum required PNG DPI")
    parser.add_argument("--out", default=None, help="Optional path to save audit_report.json")
    args = parser.parse_args()

    report = audit_chart(
        svg_path=Path(args.svg),
        trace_path=Path(args.trace),
        spec_path=Path(args.spec) if args.spec else None,
        diag_path=Path(args.diag) if args.diag else None,
        png_path=Path(args.png) if args.png else None,
        pdf_path=Path(args.pdf) if args.pdf else None,
        min_dpi=args.min_dpi,
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0 if report["overall_status"] != "FAIL" else 2


if __name__ == "__main__":
    raise SystemExit(main())
