#!/usr/bin/env python3
"""Editable SVG Inspector, Bidirectional Traceability Query, and Surgical Editor.

Pure Python stdlib (xml.etree.ElementTree). Supports:
  - inspect: summarize canvas dimensions, <text> count, <g id> groups, fonts, and
             detect text-to-path outlining defects.
  - query:   bidirectional traceability lookup between SVG element gid and
             raw source table (source_file, row_index, column_name).
  - edit:    apply surgical JSON edits (text replacement, hex color remap,
             font-family update, font-size scale) while preserving all layers
             and emitting a structured revision diff.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional


SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def extract_text_content(elem: ET.Element) -> str:
    return "".join(elem.itertext()).strip()


def inspect_svg(svg_path: Path) -> Dict[str, Any]:
    tree = ET.parse(svg_path)
    root = tree.getroot()
    texts: List[Dict[str, Any]] = []
    gids: List[str] = []
    fonts_seen = set()
    path_count = 0

    for elem in root.iter():
        tag = strip_ns(elem.tag)
        gid = elem.attrib.get("id")
        if gid:
            gids.append(gid)
        style = elem.attrib.get("style", "")
        ff = elem.attrib.get("font-family", "")
        if ff:
            fonts_seen.add(ff)
        for m in re.finditer(r"font-family\s*:\s*([^;]+)", style):
            fonts_seen.add(m.group(1).strip())

        if tag == "text":
            content = extract_text_content(elem)
            if content:
                texts.append({"id": gid, "text": content, "style": style})
        elif tag == "path":
            path_count += 1

    outlined_suspected = len(texts) == 0 and path_count > 20
    return {
        "svg_file": str(svg_path),
        "width": root.attrib.get("width"),
        "height": root.attrib.get("height"),
        "viewBox": root.attrib.get("viewBox"),
        "text_element_count": len(texts),
        "path_element_count": path_count,
        "named_id_count": len(gids),
        "outlined_text_suspected": outlined_suspected,
        "fonts_referenced": sorted(fonts_seen),
        "sample_texts": [t["text"] for t in texts[:40]],
        "data_gids": [g for g in gids if "__" in g][:100],
    }


def query_traceability(
    trace_path: Path,
    gid: Optional[str] = None,
    source_file: Optional[str] = None,
    row: Optional[int] = None,
    column: Optional[str] = None,
) -> Dict[str, Any]:
    trace = json.loads(trace_path.read_text(encoding="utf-8-sig"))
    if gid:
        matches = [p for p in trace.get("primitives", []) if p.get("svg_gid") == gid or gid in p.get("svg_gid", "")]
        return {"direction": "primitive_to_data", "query_gid": gid, "match_count": len(matches), "matches": matches}

    reverse = trace.get("reverse_index", {})
    found_gids: List[str] = []
    for key, gid_list in reverse.items():
        parts = key.split("::")
        if len(parts) != 3:
            continue
        k_file, k_row, k_col = parts
        if source_file and Path(source_file).name != k_file:
            continue
        if row is not None and str(row) != k_row:
            continue
        if column and column != k_col:
            continue
        for g in gid_list:
            if g not in found_gids:
                found_gids.append(g)

    prim_map = {p["svg_gid"]: p for p in trace.get("primitives", [])}
    return {
        "direction": "data_to_primitive",
        "query": {"source_file": source_file, "row": row, "column": column},
        "match_count": len(found_gids),
        "svg_gids": found_gids,
        "primitives": [prim_map[g] for g in found_gids if g in prim_map],
    }


def edit_svg(svg_path: Path, edits_path: Path, out_path: Path) -> Dict[str, Any]:
    edits = json.loads(edits_path.read_text(encoding="utf-8-sig"))
    tree = ET.parse(svg_path)
    root = tree.getroot()

    text_replacements: Dict[str, str] = edits.get("replace_text", {})
    color_replacements: Dict[str, str] = {k.lower(): v for k, v in edits.get("replace_color", {}).items()}
    new_font_family: Optional[str] = edits.get("set_font_family")
    changes: List[Dict[str, Any]] = []

    for elem in root.iter():
        tag = strip_ns(elem.tag)
        # 1. Text replacements
        if tag in {"text", "tspan"} and elem.text:
            orig = elem.text
            updated = orig
            for old_s, new_s in text_replacements.items():
                if old_s in updated:
                    updated = updated.replace(old_s, new_s)
            if updated != orig:
                elem.text = updated
                changes.append({"type": "text", "id": elem.attrib.get("id"), "before": orig, "after": updated})

        # 2. Color replacements in fill/stroke attributes and inline style
        if color_replacements:
            for attr in ("fill", "stroke"):
                val = elem.attrib.get(attr)
                if val and val.lower() in color_replacements:
                    new_c = color_replacements[val.lower()]
                    elem.attrib[attr] = new_c
                    changes.append({"type": f"attr_{attr}", "id": elem.attrib.get("id"), "before": val, "after": new_c})
            style = elem.attrib.get("style")
            if style:
                new_style = style
                for old_c, new_c in color_replacements.items():
                    new_style = re.sub(re.escape(old_c), new_c, new_style, flags=re.IGNORECASE)
                if new_style != style:
                    elem.attrib["style"] = new_style
                    changes.append({"type": "style_color", "id": elem.attrib.get("id"), "before": style, "after": new_style})

        # 3. Font-family override
        if new_font_family and tag in {"text", "tspan"}:
            style = elem.attrib.get("style", "")
            if "font-family" in style:
                updated_style = re.sub(r"font-family\s*:\s*[^;]+", f"font-family: {new_font_family}", style)
                if updated_style != style:
                    elem.attrib["style"] = updated_style
                    changes.append({"type": "font_family", "id": elem.attrib.get("id"), "before": style, "after": updated_style})
            elif elem.attrib.get("font-family"):
                old_f = elem.attrib["font-family"]
                elem.attrib["font-family"] = new_font_family
                changes.append({"type": "font_family", "id": elem.attrib.get("id"), "before": old_f, "after": new_font_family})

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_path, encoding="utf-8", xml_declaration=True)

    return {
        "edited_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "input_svg": str(svg_path),
        "output_svg": str(out_path),
        "change_count": len(changes),
        "changes": changes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect, query traceability, or surgically edit an editable SVG.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect SVG editability, texts, IDs, and fonts.")
    p_ins.add_argument("svg", help="Path to SVG file")

    p_qry = sub.add_parser("query", help="Bidirectional lookup between SVG gid and raw source row/column.")
    p_qry.add_argument("--trace", required=True, help="Path to traceability_map.json")
    p_qry.add_argument("--gid", default=None, help="SVG element gid to resolve back to source data")
    p_qry.add_argument("--source-file", default=None, help="Source filename for data -> SVG lookup")
    p_qry.add_argument("--row", type=int, default=None, help="1-based source row index")
    p_qry.add_argument("--column", default=None, help="Source column name")

    p_ed = sub.add_parser("edit", help="Apply surgical edits JSON to an SVG file.")
    p_ed.add_argument("svg", help="Input SVG path")
    p_ed.add_argument("--edits", required=True, help="Path to edits JSON")
    p_ed.add_argument("--out", required=True, help="Output SVG path")

    args = parser.parse_args()
    if args.cmd == "inspect":
        res = inspect_svg(Path(args.svg))
    elif args.cmd == "query":
        res = query_traceability(
            Path(args.trace),
            gid=args.gid,
            source_file=args.source_file,
            row=args.row,
            column=args.column,
        )
    else:
        res = edit_svg(Path(args.svg), Path(args.edits), Path(args.out))

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
