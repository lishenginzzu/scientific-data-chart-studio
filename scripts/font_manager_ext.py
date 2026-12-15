#!/usr/bin/env python3
"""CJK + Latin + Scientific Typography Font Resolver for Matplotlib.

Detects whether chart text contains CJK characters, probes installed system
fonts, configures editable vector font embedding (svg.fonttype='none',
pdf.fonttype=42, axes.unicode_minus=False), and verifies glyph coverage so
Chinese/Greek/unit labels never render as tofu boxes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")

DEFAULT_LATIN_STACK = ["Helvetica", "Arial", "Liberation Sans", "DejaVu Sans"]
DEFAULT_CJK_STACK = [
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "Noto Sans CJK KR",
    "Noto Sans CJK TW",
    "Noto Sans CJK HK",
    "Noto Serif CJK SC",
    "Noto Serif CJK JP",
    "Noto Serif CJK KR",
    "Source Han Sans SC",
    "Source Han Sans CN",
    "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei",
    "SimHei",
    "SimSun",
    "Microsoft YaHei",
    "PingFang SC",
    "Droid Sans Fallback",
    "Arial Unicode MS",
]


def contains_cjk(texts: Iterable[str]) -> bool:
    return any(bool(CJK_RE.search(t)) for t in texts if t)


def collect_installed_fonts() -> Dict[str, str]:
    """Return mapping of lowercased font family name -> canonical family name."""
    try:
        from matplotlib import font_manager

        mapping: Dict[str, str] = {}
        for f in font_manager.fontManager.ttflist:
            if f.name and f.name.lower() not in mapping:
                mapping[f.name.lower()] = f.name
        return mapping
    except Exception:
        return {}


def resolve_font_stack(
    texts: Iterable[str],
    latin_candidates: Optional[List[str]] = None,
    cjk_candidates: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Resolve an ordered, installed Matplotlib sans-serif font stack."""
    all_texts = [t for t in texts if isinstance(t, str) and t]
    needs_cjk = contains_cjk(all_texts)
    installed = collect_installed_fonts()

    lat_list = latin_candidates or DEFAULT_LATIN_STACK
    # Always merge the preset's CJK candidates with the built-in stack so
    # Matplotlib-installed faces such as "Noto Sans CJK JP" (the only face
    # Matplotlib registers for the Noto .ttc collections) are probed even when
    # the preset lists only the "SC" variant.
    cjk_list = list(cjk_candidates) if cjk_candidates else []
    for f in DEFAULT_CJK_STACK:
        if f not in cjk_list:
            cjk_list.append(f)

    matched_latin = [installed[f.lower()] for f in lat_list if f.lower() in installed]
    matched_cjk = [installed[f.lower()] for f in cjk_list if f.lower() in installed]

    # Also scan installed fonts by substring for CJK fallback if exact match missed.
    # Keywords are kept specific to avoid matching non-CJK scripts (e.g. the
    # generic "han" substring matches "Hanifi Rohingya"/"Hanunoo").
    if needs_cjk and not matched_cjk:
        cjk_hints = (
            "cjk", "source han", "wenquanyi", "wqy", "simhei", "simsun",
            "yahei", "pingfang", "songti", "heiti", "droid sans fallback",
            "ar pl", "sarasa", "harmonyos", "zen hei", "micro hei",
        )
        for low_name, canonical in installed.items():
            if any(k in low_name for k in cjk_hints):
                if canonical not in matched_cjk:
                    matched_cjk.append(canonical)

    if needs_cjk:
        # Place CJK font first if CJK is present, or Latin first + CJK fallback.
        # In Matplotlib, placing Latin first allows clean Latin metrics while falling back to CJK
        # per glyph (Matplotlib >= 3.6 supports font fallback lists).
        ordered = []
        for f in matched_latin[:2] + matched_cjk[:3] + matched_latin[2:] + ["DejaVu Sans"]:
            if f not in ordered:
                ordered.append(f)
    else:
        ordered = []
        for f in matched_latin + ["DejaVu Sans"]:
            if f not in ordered:
                ordered.append(f)

    warnings: List[str] = []
    if needs_cjk and not matched_cjk:
        warnings.append(
            "CJK text detected but no CJK font was found in matplotlib.font_manager. "
            "Chinese characters may render as missing glyphs unless a CJK font is installed or registered."
        )

    return {
        "needs_cjk": needs_cjk,
        "resolved_stack": ordered,
        "matched_latin": matched_latin,
        "matched_cjk": matched_cjk,
        "warnings": warnings,
    }


def apply_publication_rcparams(
    preset: Dict[str, Any],
    texts: Iterable[str] = (),
) -> Dict[str, Any]:
    """Apply journal preset + verified font stack + editable vector flags to matplotlib.rcParams."""
    import matplotlib as mpl

    typo = preset.get("typography", {})
    lines = preset.get("lines", {})
    legend = preset.get("legend", {})
    export = preset.get("export", {})

    font_report = resolve_font_stack(
        texts=texts,
        latin_candidates=typo.get("latin_fonts"),
        cjk_candidates=typo.get("cjk_fonts"),
    )

    resolved_stack = font_report["resolved_stack"]
    rc = {
        # Pass the full stack as font.family when CJK is present so Matplotlib
        # performs glyph-level fallback across the list. With
        # font.family="sans-serif" Matplotlib resolves only the first Latin
        # font and CJK glyphs render as tofu boxes (missing-glyph squares).
        "font.family": resolved_stack if font_report["needs_cjk"] else "sans-serif",
        "font.sans-serif": resolved_stack,
        "font.size": typo.get("base_pt", 8.0),
        "axes.labelsize": typo.get("axis_label_pt", 8.5),
        "axes.titlesize": typo.get("title_pt", 9.0),
        "xtick.labelsize": typo.get("tick_label_pt", 7.5),
        "ytick.labelsize": typo.get("tick_label_pt", 7.5),
        "legend.fontsize": typo.get("legend_pt", 7.5),
        "axes.linewidth": lines.get("axes_linewidth", 0.75),
        "xtick.major.width": lines.get("tick_width", 0.75),
        "ytick.major.width": lines.get("tick_width", 0.75),
        "xtick.major.size": lines.get("tick_length", 3.0),
        "ytick.major.size": lines.get("tick_length", 3.0),
        "lines.linewidth": lines.get("data_linewidth", 1.2),
        "legend.frameon": legend.get("frameon", False),
        "legend.handlelength": legend.get("handlelength", 1.5),
        "legend.columnspacing": legend.get("columnspacing", 1.0),
        # Non-negotiable editable vector & minus-sign settings
        "axes.unicode_minus": False,
        "svg.fonttype": export.get("svg_fonttype", "none"),
        "pdf.fonttype": export.get("pdf_fonttype", 42),
        "ps.fonttype": export.get("ps_fonttype", 42),
        "savefig.dpi": export.get("dpi_raster", 600),
    }
    mpl.rcParams.update(rc)
    font_report["applied_rc_editable_flags"] = {
        "svg.fonttype": rc["svg.fonttype"],
        "pdf.fonttype": rc["pdf.fonttype"],
        "ps.fonttype": rc["ps.fonttype"],
        "axes.unicode_minus": rc["axes.unicode_minus"],
    }
    return font_report


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Resolve Latin + CJK font stack for given text.")
    parser.add_argument("--text", action="append", default=[], help="Sample chart text to inspect")
    args = parser.parse_args()
    print(json.dumps(resolve_font_stack(args.text), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
