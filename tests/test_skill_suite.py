#!/usr/bin/env python3
"""Self-contained regression & fault-injection test suite for scientific-data-chart-studio.

Runs with Python 3.9+ stdlib only (zero mandatory third-party packages).
If matplotlib is installed, also runs an end-to-end rendering + 6-category audit test.

Usage:
    python3 -B -m unittest discover -s tests -v
"""

from __future__ import annotations

import importlib.util
import json
import py_compile
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parent.parent


def make_minimal_png(path: Path, width: int = 80, height: int = 60, dpi: int = 600) -> None:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ppm = int(round(dpi / 0.0254))
    phys = struct.pack(">IIB", ppm, ppm, 1)
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))
    idat = zlib.compress(raw)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"pHYs", phys) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    path.write_bytes(png)


def run_cli(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B"] + args, capture_output=True, text=True)


class TestSkillPackage(unittest.TestCase):
    def test_package_compliance_and_json_validity(self) -> None:
        files = [p for p in SKILL_ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        self.assertLessEqual(len(files), 50, "Exceeds 50-file submission limit")
        total = 0
        for f in files:
            self.assertFalse(f.is_symlink(), f"Symlink forbidden: {f}")
            sz = f.stat().st_size
            self.assertLessEqual(sz, 500 * 1024, f"File > 500KB: {f}")
            total += sz
            f.read_text(encoding="utf-8")
        self.assertLessEqual(total, 2 * 1024 * 1024, "Exceeds 2MB submission limit")

        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_md.startswith("---\n"))
        fm = skill_md.split("---\n", 2)[1]
        self.assertIn("name:", fm)
        self.assertIn("description:", fm)

        for jf in SKILL_ROOT.rglob("*.json"):
            json.loads(jf.read_text(encoding="utf-8"))

    def test_all_scripts_compile(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for pf in (SKILL_ROOT / "scripts").glob("*.py"):
                py_compile.compile(str(pf), cfile=str(Path(td) / (pf.stem + ".pyc")), doraise=True)

    def test_data_profiler_and_xlsx_sheet_listing(self) -> None:
        csv_path = SKILL_ROOT / "examples" / "sample_expression.csv"
        proc = run_cli([str(SKILL_ROOT / "scripts" / "data_profiler.py"), str(csv_path)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        prof = json.loads(proc.stdout)
        self.assertEqual(prof["row_count"], 12)
        self.assertTrue(any(w["code"] == "MISSING_VALUES" for w in prof["warnings"]))

        # Minimal synthetic .xlsx workbook XML to verify stdlib sheet listing
        with tempfile.TemporaryDirectory() as td:
            xlsx_path = Path(td) / "sheets.xlsx"
            with zipfile.ZipFile(xlsx_path, "w") as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheets><sheet name="Summary" sheetId="1"/><sheet name="Figure03_Raw" sheetId="2"/></sheets>'
                    "</workbook>",
                )
            p2 = run_cli([str(SKILL_ROOT / "scripts" / "data_profiler.py"), str(xlsx_path), "--list-sheets"])
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertEqual(json.loads(p2.stdout)["available_sheets"], ["Summary", "Figure03_Raw"])

    def test_auditor_pass_tamper_and_partial_missing_yerr(self) -> None:
        csv_path = SKILL_ROOT / "examples" / "sample_expression.csv"
        prof = json.loads(run_cli([str(SKILL_ROOT / "scripts" / "data_profiler.py"), str(csv_path)]).stdout)

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            svg_p = tdir / "c.svg"
            svg_p.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<svg xmlns="http://www.w3.org/2000/svg" width="400pt" height="300pt">'
                '<g id="line__pB__TP53"></g><g id="box__pC__TP53"></g>'
                "<text>TP53</text><text>BRCA1</text></svg>",
                encoding="utf-8",
            )
            png_p = tdir / "c.png"
            make_minimal_png(png_p, dpi=600)
            pdf_p = tdir / "c.pdf"
            pdf_p.write_bytes(b"%PDF-1.4\n" + b"0" * 300 + b"\n%%EOF\n")

            # 1) Valid line + even-n box -> PASS
            trace_ok = tdir / "trace_ok.json"
            trace_ok.write_text(
                json.dumps(
                    {
                        "figure_id": "t_ok",
                        "sources": [{"source_file": str(csv_path), "sha256": prof["sha256"], "row_count": 12, "columns": prof["columns"]}],
                        "primitives": [
                            {
                                "svg_gid": "line__pB__TP53",
                                "panel_id": "pB",
                                "primitive_type": "line",
                                "source_file": str(csv_path),
                                "row_indices": [2, 4, 6],
                                "column_map": {"x": "time_h", "y": "rel_expr", "yerr": "sd"},
                                "plotted_values": {"x": [0.0, 12.0, 24.0], "y": [1.00, 1.05, 1.03], "yerr": [0.08, 0.10, 0.11]},
                            },
                            {
                                "svg_gid": "box__pC__TP53",
                                "panel_id": "pC",
                                "primitive_type": "box",
                                "source_file": str(csv_path),
                                "row_indices": [2, 3, 4, 5],
                                "column_map": {"x": "gene", "y": "rel_expr"},
                                "plotted_values": {"n": 4, "min": 1.00, "median": 1.035, "max": 2.45},
                            },
                        ],
                        "reverse_index": {},
                    }
                ),
                encoding="utf-8",
            )
            p_ok = run_cli(
                [
                    str(SKILL_ROOT / "scripts" / "chart_auditor.py"),
                    "--svg", str(svg_p), "--trace", str(trace_ok),
                    "--png", str(png_p), "--pdf", str(pdf_p),
                ]
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)
            self.assertEqual(json.loads(p_ok.stdout)["overall_status"], "PASS")

            # 2) Partial-missing yerr on line -> PASS (no false positive)
            edge_csv = tdir / "edge.csv"
            edge_csv.write_text("t,y,sd\n0,1.0,0.1\n12,2.0,NA\n", encoding="utf-8")
            eprof = json.loads(run_cli([str(SKILL_ROOT / "scripts" / "data_profiler.py"), str(edge_csv)]).stdout)
            trace_edge = tdir / "trace_edge.json"
            trace_edge.write_text(
                json.dumps(
                    {
                        "figure_id": "t_edge",
                        "sources": [{"source_file": str(edge_csv), "sha256": eprof["sha256"], "row_count": 2, "columns": eprof["columns"]}],
                        "primitives": [
                            {
                                "svg_gid": "line__pB__TP53",
                                "panel_id": "pB",
                                "primitive_type": "line",
                                "source_file": str(edge_csv),
                                "row_indices": [2, 3],
                                "column_map": {"x": "t", "y": "y", "yerr": "sd"},
                                "plotted_values": {"x": [0.0, 12.0], "y": [1.0, 2.0], "yerr": [0.1, None]},
                            }
                        ],
                        "reverse_index": {},
                    }
                ),
                encoding="utf-8",
            )
            p_edge = run_cli(
                [
                    str(SKILL_ROOT / "scripts" / "chart_auditor.py"),
                    "--svg", str(svg_p), "--trace", str(trace_edge),
                    "--png", str(png_p), "--pdf", str(pdf_p),
                ]
            )
            self.assertEqual(p_edge.returncode, 0, p_edge.stdout)

            # 3) Tampered median + ghost heatmap gid -> FAIL
            trace_bad = tdir / "trace_bad.json"
            trace_bad.write_text(
                json.dumps(
                    {
                        "figure_id": "t_bad",
                        "sources": [{"source_file": str(csv_path), "sha256": prof["sha256"], "row_count": 12, "columns": prof["columns"]}],
                        "primitives": [
                            {
                                "svg_gid": "box__pC__TP53",
                                "panel_id": "pC",
                                "primitive_type": "box",
                                "source_file": str(csv_path),
                                "row_indices": [2, 3, 4, 5],
                                "column_map": {"x": "gene", "y": "rel_expr"},
                                "plotted_values": {"n": 4, "min": 1.00, "median": 9.99, "max": 2.45},
                            },
                            {
                                "svg_gid": "cell__ghost__r2",
                                "panel_id": "pD",
                                "primitive_type": "heatmap_cell",
                                "source_file": str(csv_path),
                                "row_indices": [2],
                                "column_map": {"value": "rel_expr"},
                                "plotted_values": {"value": 1.00},
                            },
                        ],
                        "reverse_index": {},
                    }
                ),
                encoding="utf-8",
            )
            p_bad = run_cli(
                [
                    str(SKILL_ROOT / "scripts" / "chart_auditor.py"),
                    "--svg", str(svg_p), "--trace", str(trace_bad),
                    "--png", str(png_p), "--pdf", str(pdf_p),
                ]
            )
            self.assertEqual(p_bad.returncode, 2)
            bad_doc = json.loads(p_bad.stdout)
            self.assertEqual(bad_doc["overall_status"], "FAIL")
            self.assertGreaterEqual(bad_doc["categories"]["data_encoding"]["mismatch_count"], 1)
            self.assertIn("cell__ghost__r2", bad_doc["categories"]["data_encoding"]["missing_svg_gids"])

    def test_contract_packager_preserves_output_contract(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            case_p = tdir / "case.json"
            case_p.write_text(
                json.dumps({"case_id": "case_01", "output_contract": {"required": ["case_id", "figure_svg", "summary"]}}),
                encoding="utf-8",
            )
            ov_p = tdir / "ov.json"
            ov_p.write_text(json.dumps({"figure_svg": "fig.svg", "summary": "ok"}), encoding="utf-8")
            p = run_cli(
                [
                    str(SKILL_ROOT / "scripts" / "contract_packager.py"),
                    "--case-json", str(case_p),
                    "--output-dir", str(tdir / "out"),
                    "--overrides", str(ov_p),
                    "--script", "/app/output/generate_chart.py",
                ]
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            res = json.loads(p.stdout)
            self.assertTrue(res["valid"])
            manifest = json.loads((tdir / "out" / "provenance_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["reproducible_script"], "/app/output/generate_chart.py")

    @unittest.skipUnless(importlib.util.find_spec("matplotlib") is not None, "matplotlib not installed")
    def test_end_to_end_matplotlib_build_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            spec = json.loads((SKILL_ROOT / "examples" / "sample_chart_spec.json").read_text(encoding="utf-8"))
            for p in spec["panels"]:
                p["source_file"] = str((SKILL_ROOT / "examples" / p["source_file"]).resolve())
            spec["export"]["output_dir"] = str(tdir)
            spec_p = tdir / "spec.json"
            spec_p.write_text(json.dumps(spec), encoding="utf-8")
            p1 = run_cli([str(SKILL_ROOT / "scripts" / "chart_builder.py"), str(spec_p)])
            self.assertEqual(p1.returncode, 0, p1.stderr)
            p2 = run_cli(
                [
                    str(SKILL_ROOT / "scripts" / "chart_auditor.py"),
                    "--svg", str(tdir / "demo_expr.svg"),
                    "--trace", str(tdir / "demo_expr_traceability_map.json"),
                    "--spec", str(spec_p),
                    "--diag", str(tdir / "demo_expr_render_diagnostics.json"),
                    "--png", str(tdir / "demo_expr.png"),
                    "--pdf", str(tdir / "demo_expr.pdf"),
                ]
            )
            self.assertEqual(p2.returncode, 0, p2.stdout)
            self.assertEqual(json.loads(p2.stdout)["overall_status"], "PASS")


if __name__ == "__main__":
    unittest.main()
