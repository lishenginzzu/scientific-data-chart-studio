#!/usr/bin/env python3
"""Environment & resource probe for scientific data chart generation.

Inspects container environment/resources.yaml (if present), installed Python
plotting/data packages, CLI utilities, and available Latin/CJK system fonts.
Zero third-party dependencies required.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List


CANDIDATE_MODULES = [
    "matplotlib",
    "numpy",
    "pandas",
    "seaborn",
    "scipy",
    "openpyxl",
    "PIL",
    "cairosvg",
    "pdf2image",
    "pypdf",
    "pptx",
    "yaml",
]

CANDIDATE_CLIS = [
    "fc-list",
    "pdftoppm",
    "gs",
    "rsvg-convert",
    "inkscape",
    "libreoffice",
]

CJK_HINTS = (
    "noto sans cjk",
    "noto serif cjk",
    "source han",
    "wenquanyi",
    "wqy",
    "simhei",
    "simsun",
    "microsoft yahei",
    "pingfang",
    "heiti",
    "songti",
    "droid sans fallback",
    "ar pl",
    "sarasa",
    "harmonyos",
)

LATIN_HINTS = (
    "helvetica",
    "arial",
    "liberation sans",
    "dejavu sans",
    "times new roman",
    "liberation serif",
    "dejavu serif",
    "nimbus sans",
)


def probe_modules() -> Dict[str, Dict[str, Any]]:
    results: Dict[str, Dict[str, Any]] = {}
    for name in CANDIDATE_MODULES:
        try:
            mod = importlib.import_module(name)
            version = getattr(mod, "__version__", "unknown")
            results[name] = {"available": True, "version": str(version)}
        except Exception as exc:
            results[name] = {"available": False, "error": type(exc).__name__}
    return results


def probe_clis() -> Dict[str, Any]:
    return {cmd: shutil.which(cmd) for cmd in CANDIDATE_CLIS}


def probe_fonts() -> Dict[str, List[str]]:
    families: List[str] = []
    # 1. Prefer matplotlib.font_manager if installed
    try:
        from matplotlib import font_manager

        families = sorted({f.name for f in font_manager.fontManager.ttflist if f.name})
    except Exception:
        pass

    # 2. Supplement with fc-list if available
    if not families and shutil.which("fc-list"):
        try:
            proc = subprocess.run(
                ["fc-list", ":", "family"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                found = set()
                for line in proc.stdout.splitlines():
                    for part in line.split(","):
                        name = part.strip()
                        if name:
                            found.add(name)
                families = sorted(found)
        except Exception:
            pass

    cjk_fonts = [
        f for f in families if any(hint in f.lower() for hint in CJK_HINTS)
    ]
    latin_fonts = [
        f for f in families if any(hint in f.lower() for hint in LATIN_HINTS)
    ]
    return {
        "total_detected": len(families),
        "cjk_candidates": cjk_fonts[:30],
        "latin_candidates": latin_fonts[:30],
    }


def read_resources_yaml(custom_path: str | None = None) -> Dict[str, Any]:
    candidates = []
    if custom_path:
        candidates.append(Path(custom_path))
    candidates.extend(
        [
            Path("/app/environment/resources.yaml"),
            Path("/environment/resources.yaml"),
            Path("environment/resources.yaml"),
        ]
    )
    for path in candidates:
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
                return {"found": True, "path": str(path), "preview": text[:4000]}
            except Exception as exc:
                return {"found": True, "path": str(path), "error": str(exc)}
    return {"found": False, "checked": [str(p) for p in candidates]}


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe runtime environment for scientific charting.")
    parser.add_argument("--resources-yaml", default=None, help="Optional explicit path to resources.yaml")
    parser.add_argument("--out", default=None, help="Optional JSON output file path")
    args = parser.parse_args()

    report: Dict[str, Any] = {
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "modules": probe_modules(),
        "clis": probe_clis(),
        "fonts": probe_fonts(),
        "resources_yaml": read_resources_yaml(args.resources_yaml),
    }

    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
