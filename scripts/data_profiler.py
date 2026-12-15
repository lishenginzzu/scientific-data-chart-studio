#!/usr/bin/env python3
"""Source-data profiler for scientific data charts.

Loads CSV, TSV, JSON, or XLSX tables, computes SHA-256 provenance hashes,
detects missing values, Inf values, scale extremes, long category labels,
and Excel-corrupted biological gene-date symbols (e.g. '1-Mar', '1-Sep').
Works with pure Python stdlib for CSV/TSV/JSON; uses pandas/openpyxl if available for XLSX.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "nd", "n.d."}
EXCEL_GENE_DATE_RE = re.compile(
    r"^(?:\d{1,2}-(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)-\d{1,2})$",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_float(val: Any) -> Tuple[Optional[float], bool]:
    """Return (float_value_or_None, is_missing)."""
    if val is None:
        return None, True
    if isinstance(val, (int, float)):
        if isinstance(val, bool):
            return None, False
        if math.isnan(val):
            return None, True
        return float(val), False
    s = str(val).strip()
    if s.lower() in MISSING_TOKENS:
        return None, True
    try:
        f = float(s.replace(",", ""))
        if math.isnan(f):
            return None, True
        return f, False
    except ValueError:
        return None, False


def list_excel_sheets(path: Path) -> List[str]:
    """List sheet names of an .xlsx/.xls workbook (openpyxl -> pandas -> stdlib zipfile fallback)."""
    suffix = path.suffix.lower()
    if suffix not in {".xlsx", ".xls"}:
        return []
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        names = list(wb.sheetnames)
        wb.close()
        return names
    except Exception:
        pass
    try:
        import pandas as pd  # type: ignore

        return list(pd.ExcelFile(path).sheet_names)
    except Exception:
        pass
    if suffix == ".xlsx":
        try:
            with zipfile.ZipFile(path, "r") as zf:
                root = ET.fromstring(zf.read("xl/workbook.xml"))
                return [
                    elem.attrib["name"]
                    for elem in root.iter()
                    if elem.tag.endswith("sheet") and "name" in elem.attrib
                ]
        except Exception:
            pass
    return []


def load_table(path: Path, sheet_name: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]], List[int]]:
    """Return (columns, rows_as_dicts, 1_based_source_row_numbers)."""
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv", ".txt"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            sample = fh.read(4096)
            fh.seek(0)
            if suffix == ".txt":
                delimiter = "\t" if "\t" in sample else ","
            reader = csv.DictReader(fh, delimiter=delimiter)
            columns = [c.strip() if c is not None else "" for c in (reader.fieldnames or [])]
            rows: List[Dict[str, Any]] = []
            row_nums: List[int] = []
            for idx, raw_row in enumerate(reader, start=2):  # header is row 1
                clean_row = {
                    (k.strip() if k is not None else ""): (v.strip() if isinstance(v, str) else v)
                    for k, v in raw_row.items()
                }
                rows.append(clean_row)
                row_nums.append(idx)
            return columns, rows, row_nums

    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(payload, list):
            records = payload
        elif isinstance(payload, dict):
            # Pick first list-of-dicts field if present
            records = None
            for v in payload.values():
                if isinstance(v, list) and (not v or isinstance(v[0], dict)):
                    records = v
                    break
            if records is None:
                records = [payload]
        else:
            raise ValueError(f"Unsupported JSON table root type: {type(payload).__name__}")
        columns: List[str] = []
        for rec in records:
            if isinstance(rec, dict):
                for k in rec.keys():
                    if k not in columns:
                        columns.append(str(k))
        rows = [
            {str(k): v for k, v in rec.items()} if isinstance(rec, dict) else {"value": rec}
            for rec in records
        ]
        row_nums = list(range(1, len(rows) + 1))
        return columns, rows, row_nums

    if suffix in {".xlsx", ".xls"}:
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            ws = wb[sheet_name] if sheet_name else wb.active
            it = ws.iter_rows(values_only=True)
            header = next(it, None)
            if not header:
                return [], [], []
            columns = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(header)]
            rows = []
            row_nums = []
            for idx, vals in enumerate(it, start=2):
                if all(v is None or str(v).strip() == "" for v in vals):
                    continue
                rows.append({columns[i]: (vals[i] if i < len(vals) else None) for i in range(len(columns))})
                row_nums.append(idx)
            wb.close()
            return columns, rows, row_nums
        except ImportError:
            try:
                import pandas as pd  # type: ignore

                df = pd.read_excel(path, sheet_name=sheet_name or 0)
                columns = [str(c).strip() for c in df.columns]
                rows = df.to_dict(orient="records")
                row_nums = list(range(2, len(rows) + 2))
                return columns, rows, row_nums
            except ImportError as exc:
                raise RuntimeError(
                    "Reading .xlsx requires openpyxl or pandas. Convert to CSV or install openpyxl."
                ) from exc

    raise ValueError(f"Unsupported file format: {suffix}")


def profile_table(path: Path, sheet_name: Optional[str] = None) -> Dict[str, Any]:
    columns, rows, row_nums = load_table(path, sheet_name=sheet_name)
    warnings: List[Dict[str, Any]] = []
    col_profiles: Dict[str, Dict[str, Any]] = {}

    for col in columns:
        numeric_vals: List[float] = []
        inf_rows: List[int] = []
        missing_rows: List[int] = []
        string_vals: List[str] = []
        gene_date_hits: List[Tuple[int, str]] = []

        for rnum, row in zip(row_nums, rows):
            raw = row.get(col)
            fval, is_miss = parse_float(raw)
            if is_miss:
                missing_rows.append(rnum)
                continue
            if fval is not None:
                if math.isinf(fval):
                    inf_rows.append(rnum)
                else:
                    numeric_vals.append(fval)
            else:
                sval = str(raw).strip()
                string_vals.append(sval)
                if EXCEL_GENE_DATE_RE.match(sval):
                    gene_date_hits.append((rnum, sval))

        non_missing = len(numeric_vals) + len(inf_rows) + len(string_vals)
        is_numeric = non_missing > 0 and len(string_vals) == 0

        profile: Dict[str, Any] = {
            "inferred_type": "numeric" if is_numeric else ("empty" if non_missing == 0 else "categorical"),
            "non_missing_count": non_missing,
            "missing_count": len(missing_rows),
            "missing_row_indices": missing_rows[:25],
        }

        if is_numeric and numeric_vals:
            mn = min(numeric_vals)
            mx = max(numeric_vals)
            mean = sum(numeric_vals) / len(numeric_vals)
            pos_vals = [v for v in numeric_vals if v > 0]
            magnitude_ratio = (max(pos_vals) / min(pos_vals)) if len(pos_vals) >= 2 else 1.0
            profile.update(
                {
                    "min": mn,
                    "max": mx,
                    "mean": round(mean, 6),
                    "has_zero_or_negative": any(v <= 0 for v in numeric_vals),
                    "inf_row_indices": inf_rows,
                    "positive_magnitude_ratio": round(magnitude_ratio, 3),
                }
            )
            if inf_rows:
                warnings.append(
                    {"code": "INF_VALUES", "column": col, "rows": inf_rows, "message": "Infinite values detected."}
                )
            if magnitude_ratio >= 1000.0:
                warnings.append(
                    {
                        "code": "EXTREME_SCALE",
                        "column": col,
                        "ratio": round(magnitude_ratio, 2),
                        "message": "Values span >=3 orders of magnitude; consider scientific notation or log scale (if strictly positive).",
                    }
                )
        elif string_vals:
            unique_vals = sorted(set(string_vals))
            max_len = max(len(s) for s in unique_vals)
            profile.update(
                {
                    "unique_count": len(unique_vals),
                    "sample_values": unique_vals[:15],
                    "max_label_length": max_len,
                }
            )
            if max_len > 18:
                warnings.append(
                    {
                        "code": "LONG_LABELS",
                        "column": col,
                        "max_length": max_len,
                        "message": "Category labels exceed 18 characters; use wrapping, rotation, or horizontal bars.",
                    }
                )
            if gene_date_hits:
                warnings.append(
                    {
                        "code": "POSSIBLE_EXCEL_GENE_DATE",
                        "column": col,
                        "hits": gene_date_hits[:10],
                        "message": "Possible Excel date-corrupted gene symbol detected; verify against original source.",
                    }
                )

        if missing_rows:
            warnings.append(
                {
                    "code": "MISSING_VALUES",
                    "column": col,
                    "count": len(missing_rows),
                    "rows": missing_rows[:15],
                    "message": "Missing values found; do NOT silently impute as 0. Log handling explicitly.",
                }
            )

        col_profiles[col] = profile

    available_sheets = list_excel_sheets(path)
    return {
        "source_file": str(path),
        "file_name": path.name,
        "sha256": sha256_file(path),
        "sheet_name": sheet_name or (available_sheets[0] if available_sheets else None),
        "available_sheets": available_sheets,
        "row_count": len(rows),
        "column_count": len(columns),
        "columns": columns,
        "column_profiles": col_profiles,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Profile a scientific data table and compute provenance.")
    parser.add_argument("input_file", help="Path to CSV, TSV, JSON, or XLSX data file")
    parser.add_argument("--sheet", default=None, help="Optional sheet name for XLSX files")
    parser.add_argument("--list-sheets", action="store_true", help="List available Excel sheet names and exit")
    parser.add_argument("--out", default=None, help="Optional JSON output file path")
    args = parser.parse_args()

    if args.list_sheets:
        out_obj: Any = {"source_file": args.input_file, "available_sheets": list_excel_sheets(Path(args.input_file))}
    else:
        out_obj = profile_table(Path(args.input_file), sheet_name=args.sheet)
    rendered = json.dumps(out_obj, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
