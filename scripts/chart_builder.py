#!/usr/bin/env python3
"""Declarative Publication-Grade Scientific Chart Builder with Bidirectional Traceability.

Reads a chart_spec.json, loads raw source tables directly (zero hardcoded values),
applies journal presets + colorblind-safe palettes + CJK/Latin font resolution,
tags every Matplotlib data artist with deterministic semantic SVG gid attributes,
runs renderer-level bounding-box overlap detection, and exports:
  - Editable vector SVG (svg.fonttype='none')
  - Editable vector PDF (pdf.fonttype=42)
  - High-DPI raster PNG preview
  - traceability_map.json (forward & reverse data <-> SVG primitive index)
  - render_diagnostics.json (font resolution, bbox collisions, warnings)
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import textwrap
import warnings as py_warnings
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from data_profiler import load_table, parse_float, sha256_file
from font_manager_ext import apply_publication_rcparams


SKILL_ROOT = Path(__file__).resolve().parent.parent
PRESETS_PATH = SKILL_ROOT / "styles" / "journal_presets.json"
PALETTES_PATH = SKILL_ROOT / "styles" / "color_palettes.json"


def sanitize_id(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text).strip())
    return cleaned.strip("_") or "item"


def format_panel_label(index: int, case_style: str) -> str:
    """Format 0-based panel index safely for any count (a..z, aa..az, ...)."""
    letters: List[str] = []
    n = index
    while True:
        letters.append(chr(ord("a") + (n % 26)))
        n = n // 26 - 1
        if n < 0:
            break
    label = "".join(reversed(letters))
    if case_style == "upper":
        return label.upper()
    if case_style == "lower_paren":
        return f"({label})"
    return label


def collect_spec_texts(spec: Dict[str, Any]) -> List[str]:
    texts: List[str] = []
    for panel in spec.get("panels", []):
        for key in ("title",):
            if panel.get(key):
                texts.append(str(panel[key]))
        axes = panel.get("axes", {})
        for key in ("xlabel", "ylabel", "xunit", "yunit"):
            if axes.get(key):
                texts.append(str(axes[key]))
        ann = panel.get("annotations", {})
        if ann.get("sample_size_note"):
            texts.append(str(ann["sample_size_note"]))
        for ent in ann.get("scientific_entities", []):
            texts.append(str(ent))
    return texts


def apply_filters(
    rows: List[Dict[str, Any]],
    row_nums: List[int],
    filters: Optional[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[int]]:
    if not filters:
        return rows, row_nums
    kept_rows: List[Dict[str, Any]] = []
    kept_nums: List[int] = []
    for r, num in zip(rows, row_nums):
        ok = True
        for col, expected in filters.items():
            val = str(r.get(col, "")).strip()
            if isinstance(expected, list):
                if val not in [str(e) for e in expected]:
                    ok = False
                    break
            elif val != str(expected):
                ok = False
                break
        if ok:
            kept_rows.append(r)
            kept_nums.append(num)
    return kept_rows, kept_nums


def add_significance_brackets(
    ax: Any,
    sig_list: List[Dict[str, Any]],
    x_positions: Dict[str, float],
    y_top: float,
    y_span: float,
    fontsize: float,
    panel_id: str,
) -> None:
    if not sig_list:
        return
    step = max(y_span * 0.08, 1e-6)
    h = max(y_span * 0.025, 1e-6)
    current_y = y_top + step * 0.5
    for idx, item in enumerate(sig_list):
        x1_raw, x2_raw = item["x1"], item["x2"]
        x1 = float(x1_raw) if isinstance(x1_raw, (int, float)) else x_positions.get(str(x1_raw))
        x2 = float(x2_raw) if isinstance(x2_raw, (int, float)) else x_positions.get(str(x2_raw))
        if x1 is None or x2 is None:
            continue
        label = str(item["label"])
        line = ax.plot(
            [x1, x1, x2, x2],
            [current_y, current_y + h, current_y + h, current_y],
            color="#222222",
            linewidth=0.75,
            clip_on=False,
        )[0]
        line.set_gid(f"sig_bracket__{sanitize_id(panel_id)}__{idx}")
        txt = ax.text(
            (x1 + x2) / 2.0,
            current_y + h + step * 0.12,
            label,
            ha="center",
            va="bottom",
            fontsize=fontsize,
            color="#111111",
        )
        txt.set_gid(f"sig_label__{sanitize_id(panel_id)}__{idx}")
        current_y += step * 1.15
    ymin, ymax = ax.get_ylim()
    if current_y + step > ymax:
        ax.set_ylim(ymin, current_y + step * 0.6)


def check_text_overlaps(fig: Any) -> List[Dict[str, Any]]:
    """Detect bounding-box overlaps among rendered text artists."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    boxes: List[Tuple[str, Any]] = []
    for ax in fig.axes:
        candidates = (
            list(ax.texts)
            + list(ax.get_xticklabels())
            + list(ax.get_yticklabels())
            + [ax.xaxis.label, ax.yaxis.label, ax.title]
        )
        leg = ax.get_legend()
        if leg is not None:
            candidates.extend(leg.get_texts())
        for artist in candidates:
            txt = artist.get_text().strip() if hasattr(artist, "get_text") else ""
            if not txt or not artist.get_visible():
                continue
            try:
                bb = artist.get_window_extent(renderer=renderer)
                if bb.width > 0 and bb.height > 0:
                    boxes.append((txt[:40], bb))
            except Exception:
                continue

    overlaps: List[Dict[str, Any]] = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            t1, b1 = boxes[i]
            t2, b2 = boxes[j]
            if b1.overlaps(b2):
                # Compute overlap area ratio to ignore 1px hairline touches
                ix0 = max(b1.x0, b2.x0)
                iy0 = max(b1.y0, b2.y0)
                ix1 = min(b1.x1, b2.x1)
                iy1 = min(b1.y1, b2.y1)
                inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
                min_area = min(b1.width * b1.height, b2.width * b2.height)
                if min_area > 0 and (inter / min_area) > 0.05:
                    overlaps.append(
                        {
                            "text_a": t1,
                            "text_b": t2,
                            "overlap_ratio": round(inter / min_area, 3),
                        }
                    )
    return overlaps


def build_chart(spec_path: Path) -> Dict[str, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.cm import ScalarMappable
    from matplotlib.gridspec import GridSpec
    from matplotlib.patches import Rectangle

    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    presets_doc = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    palettes_doc = json.loads(PALETTES_PATH.read_text(encoding="utf-8"))

    preset_name = spec.get("preset", "nature")
    preset = presets_doc["presets"][preset_name]
    palette_name = spec.get("palette", preset.get("default_palette", "okabe_ito"))
    colors = palettes_doc["categorical"].get(palette_name, palettes_doc["categorical"]["okabe_ito"])["colors"]
    markers = palettes_doc["markers_cycle"]

    # Pre-scan texts (including sample data labels) for CJK detection
    texts_to_scan = collect_spec_texts(spec)
    source_cache: Dict[Tuple[str, Optional[str]], Dict[str, Any]] = {}
    base_dir = spec_path.parent

    for panel in spec["panels"]:
        src_raw = Path(panel["source_file"])
        src_path = src_raw if src_raw.is_absolute() else (base_dir / src_raw).resolve()
        sheet = panel.get("sheet_name")
        cache_key = (str(src_path), sheet)
        if cache_key not in source_cache:
            cols, rows, row_nums = load_table(src_path, sheet_name=sheet)
            source_cache[cache_key] = {
                "path": src_path,
                "sha256": sha256_file(src_path),
                "columns": cols,
                "rows": rows,
                "row_nums": row_nums,
            }
            for r in rows[:50]:
                for v in r.values():
                    if isinstance(v, str):
                        texts_to_scan.append(v)

    captured_warnings: List[str] = []
    with py_warnings.catch_warnings(record=True) as wrec:
        py_warnings.simplefilter("always")
        font_report = apply_publication_rcparams(preset, texts=texts_to_scan)

        panels = spec["panels"]
        layout = spec.get("layout", {})
        nrows = int(layout.get("nrows", 1))
        ncols = int(layout.get("ncols", len(panels)))

        if spec.get("figsize_in"):
            fig_w, fig_h = float(spec["figsize_in"][0]), float(spec["figsize_in"][1])
        else:
            col_key = spec.get("column_width", "double" if ncols > 1 else "single")
            fig_w = float(preset["column_widths_in"].get(col_key, 7.0))
            fig_h = min(
                float(preset.get("max_height_in", 9.0)),
                fig_w * float(preset.get("default_aspect", 0.72)) * (nrows / max(ncols, 1)) * (1.15 if ncols > 1 else 1.0),
            )
            fig_h = max(fig_h, 2.4 * nrows)

        fig = plt.figure(figsize=(fig_w, fig_h), constrained_layout=True)
        gs_kwargs: Dict[str, Any] = {}
        if layout.get("width_ratios"):
            gs_kwargs["width_ratios"] = layout["width_ratios"]
        if layout.get("height_ratios"):
            gs_kwargs["height_ratios"] = layout["height_ratios"]
        gs = GridSpec(nrows, ncols, figure=fig, **gs_kwargs)

        primitives: List[Dict[str, Any]] = []
        reverse_index: Dict[str, List[str]] = {}
        missing_notes: List[Dict[str, Any]] = []

        def register_primitive(
            svg_gid: str,
            panel_id: str,
            primitive_type: str,
            source_file: str,
            row_indices: List[int],
            column_map: Dict[str, str],
            plotted_values: Dict[str, Any],
            series: str = "",
            category: str = "",
            color: str = "",
        ) -> None:
            primitives.append(
                {
                    "svg_gid": svg_gid,
                    "panel_id": panel_id,
                    "primitive_type": primitive_type,
                    "series": series,
                    "category": category,
                    "source_file": source_file,
                    "row_indices": row_indices,
                    "column_map": column_map,
                    "plotted_values": plotted_values,
                    "color": color,
                }
            )
            for r_idx in row_indices:
                for col_name in column_map.values():
                    if not col_name:
                        continue
                    key = f"{Path(source_file).name}::{r_idx}::{col_name}"
                    reverse_index.setdefault(key, [])
                    if svg_gid not in reverse_index[key]:
                        reverse_index[key].append(svg_gid)

        typo = preset["typography"]
        lines_cfg = preset["lines"]
        spines_cfg = preset["spines"]

        for p_idx, panel in enumerate(panels):
            r_pos = p_idx // ncols
            c_pos = p_idx % ncols
            ax = fig.add_subplot(gs[r_pos, c_pos])
            pid = panel["panel_id"]
            ax.set_gid(f"panel__{sanitize_id(pid)}")

            src_raw = Path(panel["source_file"])
            src_path = src_raw if src_raw.is_absolute() else (base_dir / src_raw).resolve()
            src_info = source_cache[(str(src_path), panel.get("sheet_name"))]
            rows, row_nums = apply_filters(src_info["rows"], src_info["row_nums"], panel.get("filters"))

            ctype = panel["chart_type"]
            m = panel["mapping"]
            axes_cfg = panel.get("axes", {})
            ann_cfg = panel.get("annotations", {})

            x_positions: Dict[str, float] = {}
            y_max_seen = 0.0
            y_min_seen = 0.0

            if ctype in {"bar", "grouped_bar", "barh"}:
                x_col = m["x"]
                y_col = m["y"]
                hue_col = m.get("hue")
                yerr_col = m.get("yerr")

                categories: List[str] = []
                series_list: List[str] = []
                for row in rows:
                    cat = str(row.get(x_col, "")).strip()
                    if cat not in categories:
                        categories.append(cat)
                    if hue_col:
                        ser = str(row.get(hue_col, "")).strip()
                        if ser not in series_list:
                            series_list.append(ser)
                if not series_list:
                    series_list = ["default"]

                n_ser = len(series_list)
                bar_w = 0.72 / max(n_ser, 1)
                for c_i, cat in enumerate(categories):
                    x_positions[cat] = float(c_i)

                for s_i, ser in enumerate(series_list):
                    color = colors[s_i % len(colors)]
                    offset = (s_i - (n_ser - 1) / 2.0) * bar_w
                    for c_i, cat in enumerate(categories):
                        matched = [
                            (rnum, row)
                            for rnum, row in zip(row_nums, rows)
                            if str(row.get(x_col, "")).strip() == cat
                            and (not hue_col or str(row.get(hue_col, "")).strip() == ser)
                        ]
                        if not matched:
                            continue
                        rnum, row = matched[0]
                        yval, ymiss = parse_float(row.get(y_col))
                        if ymiss or yval is None:
                            missing_notes.append({"panel": pid, "row": rnum, "column": y_col, "reason": "missing_y"})
                            continue
                        yerr_val = None
                        if yerr_col:
                            ev, emiss = parse_float(row.get(yerr_col))
                            if not emiss and ev is not None:
                                yerr_val = ev

                        pos = c_i + offset
                        if hue_col:
                            x_positions[f"{cat}::{ser}"] = pos
                        label_arg = ser if (hue_col and c_i == 0) else "_nolegend_"
                        gid = f"bar__{sanitize_id(pid)}__{sanitize_id(ser)}__r{rnum}__{sanitize_id(y_col)}"

                        if ctype == "barh":
                            bars = ax.barh(
                                [pos],
                                [yval],
                                height=bar_w * 0.92,
                                color=color,
                                edgecolor="#222222",
                                linewidth=0.5,
                                label=label_arg,
                                xerr=[yerr_val] if yerr_val is not None else None,
                                error_kw={"elinewidth": lines_cfg["errorbar_linewidth"], "capsize": lines_cfg["errorbar_capsize"], "ecolor": "#222222"},
                            )
                        else:
                            bars = ax.bar(
                                [pos],
                                [yval],
                                width=bar_w * 0.92,
                                color=color,
                                edgecolor="#222222",
                                linewidth=0.5,
                                label=label_arg,
                                yerr=[yerr_val] if yerr_val is not None else None,
                                error_kw={"elinewidth": lines_cfg["errorbar_linewidth"], "capsize": lines_cfg["errorbar_capsize"], "ecolor": "#222222"},
                            )
                        bars[0].set_gid(gid)
                        y_max_seen = max(y_max_seen, yval + (yerr_val or 0.0))
                        y_min_seen = min(y_min_seen, yval - (yerr_val or 0.0))

                        col_map = {"x": x_col, "y": y_col}
                        if hue_col:
                            col_map["hue"] = hue_col
                        if yerr_col:
                            col_map["yerr"] = yerr_col
                        plotted = {"x": cat, "y": yval}
                        if yerr_val is not None:
                            plotted["yerr"] = yerr_val
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="bar",
                            source_file=str(src_path),
                            row_indices=[rnum],
                            column_map=col_map,
                            plotted_values=plotted,
                            series=ser,
                            category=cat,
                            color=color,
                        )

                wrapped_cats = [
                    textwrap.fill(c, width=14) if len(c) > 16 and not axes_cfg.get("xtick_rotation") else c
                    for c in categories
                ]
                if ctype == "barh":
                    ax.set_yticks(list(range(len(categories))))
                    ax.set_yticklabels(wrapped_cats)
                else:
                    ax.set_xticks(list(range(len(categories))))
                    rot = axes_cfg.get("xtick_rotation", 0)
                    ax.set_xticklabels(wrapped_cats, rotation=rot, ha="right" if rot else "center")
                if hue_col:
                    ax.legend(title=hue_col, frameon=preset["legend"]["frameon"])

            elif ctype in {"line", "scatter"}:
                x_col = m["x"]
                y_col = m["y"]
                hue_col = m.get("hue")
                yerr_col = m.get("yerr")

                grouped: Dict[str, List[Tuple[int, float, float, Optional[float]]]] = {}
                for rnum, row in zip(row_nums, rows):
                    xv, xmiss = parse_float(row.get(x_col))
                    yv, ymiss = parse_float(row.get(y_col))
                    if xmiss or ymiss or xv is None or yv is None:
                        missing_notes.append({"panel": pid, "row": rnum, "columns": [x_col, y_col], "reason": "missing_xy"})
                        continue
                    ev = None
                    if yerr_col:
                        ev_p, emiss = parse_float(row.get(yerr_col))
                        if not emiss:
                            ev = ev_p
                    ser = str(row.get(hue_col, "default")).strip() if hue_col else "default"
                    grouped.setdefault(ser, []).append((rnum, xv, yv, ev))

                for s_i, (ser, pts) in enumerate(grouped.items()):
                    color = colors[s_i % len(colors)]
                    marker = markers[s_i % len(markers)]
                    if ctype == "line":
                        pts.sort(key=lambda t: t[1])
                    xs = [p[1] for p in pts]
                    ys = [p[2] for p in pts]
                    rnums = [p[0] for p in pts]
                    yerrs = [p[3] for p in pts]
                    has_err = any(e is not None for e in yerrs)
                    y_max_seen = max(y_max_seen, max(y + (e or 0.0) for y, e in zip(ys, yerrs)))
                    y_min_seen = min(y_min_seen, min(y - (e or 0.0) for y, e in zip(ys, yerrs)))

                    if ctype == "line":
                        gid = f"line__{sanitize_id(pid)}__{sanitize_id(ser)}__r{rnums[0]}_{rnums[-1]}"
                        if has_err:
                            cont = ax.errorbar(
                                xs,
                                ys,
                                yerr=[e if e is not None else math.nan for e in yerrs],
                                color=color,
                                marker=marker,
                                markersize=4.5,
                                linewidth=lines_cfg["data_linewidth"],
                                elinewidth=lines_cfg["errorbar_linewidth"],
                                capsize=lines_cfg["errorbar_capsize"],
                                label=ser if hue_col else None,
                            )
                            cont[0].set_gid(gid)
                            for bar_col_idx, bl in enumerate(cont[2]):
                                bl.set_gid(f"errbar__{sanitize_id(pid)}__{sanitize_id(ser)}__{bar_col_idx}")
                        else:
                            line = ax.plot(
                                xs,
                                ys,
                                color=color,
                                marker=marker,
                                markersize=4.5,
                                linewidth=lines_cfg["data_linewidth"],
                                label=ser if hue_col else None,
                            )[0]
                            line.set_gid(gid)
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="line",
                            source_file=str(src_path),
                            row_indices=rnums,
                            column_map={"x": x_col, "y": y_col, **({"yerr": yerr_col} if yerr_col else {})},
                            plotted_values={"x": xs, "y": ys, **({"yerr": yerrs} if has_err else {})},
                            series=ser,
                            color=color,
                        )
                    else:
                        # Scatter: tag per-point when <= 250 points for full row-level traceability
                        if len(pts) <= 250:
                            for p_idx_i, (rnum, xv, yv, _) in enumerate(pts):
                                gid = f"pt__{sanitize_id(pid)}__{sanitize_id(ser)}__r{rnum}"
                                sc = ax.scatter(
                                    [xv],
                                    [yv],
                                    color=color,
                                    marker=marker,
                                    s=26,
                                    alpha=0.85,
                                    edgecolors="#222222",
                                    linewidths=0.4,
                                    label=ser if (hue_col and p_idx_i == 0) else "_nolegend_",
                                )
                                sc.set_gid(gid)
                                register_primitive(
                                    svg_gid=gid,
                                    panel_id=pid,
                                    primitive_type="scatter_point",
                                    source_file=str(src_path),
                                    row_indices=[rnum],
                                    column_map={"x": x_col, "y": y_col},
                                    plotted_values={"x": xv, "y": yv},
                                    series=ser,
                                    color=color,
                                )
                        else:
                            gid = f"scatter__{sanitize_id(pid)}__{sanitize_id(ser)}__n{len(pts)}"
                            sc = ax.scatter(
                                xs,
                                ys,
                                color=color,
                                marker=marker,
                                s=16,
                                alpha=0.7,
                                rasterized=len(pts) > 2000,
                                label=ser if hue_col else None,
                            )
                            sc.set_gid(gid)
                            register_primitive(
                                svg_gid=gid,
                                panel_id=pid,
                                primitive_type="scatter_series",
                                source_file=str(src_path),
                                row_indices=rnums,
                                column_map={"x": x_col, "y": y_col},
                                plotted_values={"count": len(pts), "x_min": min(xs), "x_max": max(xs), "y_min": min(ys), "y_max": max(ys)},
                                series=ser,
                                color=color,
                            )
                if hue_col:
                    ax.legend(title=hue_col, frameon=preset["legend"]["frameon"])

            elif ctype in {"box", "violin"}:
                x_col = m["x"]
                y_col = m["y"]
                groups: Dict[str, List[Tuple[int, float]]] = {}
                for rnum, row in zip(row_nums, rows):
                    cat = str(row.get(x_col, "")).strip()
                    yv, ymiss = parse_float(row.get(y_col))
                    if ymiss or yv is None:
                        missing_notes.append({"panel": pid, "row": rnum, "column": y_col, "reason": "missing_y"})
                        continue
                    groups.setdefault(cat, []).append((rnum, yv))

                cats = list(groups.keys())
                data_lists = [[p[1] for p in groups[c]] for c in cats]
                for idx_c, cat in enumerate(cats):
                    x_positions[cat] = float(idx_c + 1)

                if ctype == "box":
                    bp = ax.boxplot(
                        data_lists,
                        patch_artist=True,
                        widths=0.52,
                        medianprops={"color": "#111111", "linewidth": 1.1},
                    )
                    for idx_c, (patch, cat) in enumerate(zip(bp["boxes"], cats)):
                        color = colors[idx_c % len(colors)]
                        patch.set_facecolor(color)
                        patch.set_alpha(0.75)
                        gid = f"box__{sanitize_id(pid)}__{sanitize_id(cat)}"
                        patch.set_gid(gid)
                        vals = [p[1] for p in groups[cat]]
                        rnums = [p[0] for p in groups[cat]]
                        svals = sorted(vals)
                        n_vals = len(svals)
                        if n_vals % 2:
                            med = svals[n_vals // 2]
                        else:
                            med = (svals[n_vals // 2 - 1] + svals[n_vals // 2]) / 2.0
                        y_max_seen = max(y_max_seen, max(vals))
                        y_min_seen = min(y_min_seen, min(vals))
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="box",
                            source_file=str(src_path),
                            row_indices=rnums,
                            column_map={"x": x_col, "y": y_col},
                            plotted_values={"n": len(vals), "min": min(vals), "median": med, "max": max(vals)},
                            category=cat,
                            color=color,
                        )
                else:
                    vp = ax.violinplot(data_lists, showmeans=True, showmedians=True)
                    for idx_c, (body, cat) in enumerate(zip(vp["bodies"], cats)):
                        color = colors[idx_c % len(colors)]
                        body.set_facecolor(color)
                        body.set_alpha(0.7)
                        gid = f"violin__{sanitize_id(pid)}__{sanitize_id(cat)}"
                        body.set_gid(gid)
                        vals = [p[1] for p in groups[cat]]
                        rnums = [p[0] for p in groups[cat]]
                        y_max_seen = max(y_max_seen, max(vals))
                        y_min_seen = min(y_min_seen, min(vals))
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="violin",
                            source_file=str(src_path),
                            row_indices=rnums,
                            column_map={"x": x_col, "y": y_col},
                            plotted_values={"n": len(vals), "min": min(vals), "max": max(vals)},
                            category=cat,
                            color=color,
                        )
                ax.set_xticks(list(range(1, len(cats) + 1)))
                ax.set_xticklabels(cats, rotation=axes_cfg.get("xtick_rotation", 0))

            elif ctype == "heatmap":
                row_col = m["row"]
                col_col = m["col"]
                val_col = m["value"]
                row_keys: List[str] = []
                col_keys: List[str] = []
                cell_map: Dict[Tuple[str, str], Tuple[int, float]] = {}
                for rnum, row in zip(row_nums, rows):
                    rk = str(row.get(row_col, "")).strip()
                    ck = str(row.get(col_col, "")).strip()
                    vv, vmiss = parse_float(row.get(val_col))
                    if rk not in row_keys:
                        row_keys.append(rk)
                    if ck not in col_keys:
                        col_keys.append(ck)
                    if not vmiss and vv is not None:
                        cell_map[(rk, ck)] = (rnum, vv)

                matrix = [
                    [cell_map[(rk, ck)][1] if (rk, ck) in cell_map else math.nan for ck in col_keys]
                    for rk in row_keys
                ]
                finite_vals = [v for row_m in matrix for v in row_m if not math.isnan(v)]
                cmap_name = panel.get("cmap")
                if not cmap_name:
                    has_neg = any(v < 0 for v in finite_vals)
                    has_pos = any(v > 0 for v in finite_vals)
                    cmap_name = "RdBu_r" if (has_neg and has_pos) else "viridis"
                vmin = min(finite_vals) if finite_vals else 0.0
                vmax = max(finite_vals) if finite_vals else 1.0
                if cmap_name in palettes_doc["diverging_colormaps"]["recommended"] and vmin < 0 < vmax:
                    bound = max(abs(vmin), abs(vmax))
                    vmin, vmax = -bound, bound

                cmap = plt.get_cmap(cmap_name)
                norm = Normalize(vmin=vmin, vmax=vmax)
                total_cells = len(row_keys) * len(col_keys)

                ax.set_xticks(list(range(len(col_keys))))
                ax.set_xticklabels(col_keys, rotation=axes_cfg.get("xtick_rotation", 35), ha="right")
                ax.set_yticks(list(range(len(row_keys))))
                ax.set_yticklabels(row_keys)

                # Draw each cell as an individual Rectangle patch so every colored
                # cell is a real SVG <rect>/<path> primitive carrying its own gid
                # (true bidirectional data -> SVG traceability). Above this
                # threshold we fall back to rasterized imshow and record honest
                # cell -> data indices without phantom per-cell SVG gids.
                heatmap_rect_limit = 400
                if total_cells <= heatmap_rect_limit:
                    for i_r, rk in enumerate(row_keys):
                        for i_c, ck in enumerate(col_keys):
                            if (rk, ck) not in cell_map:
                                continue
                            rnum, vv = cell_map[(rk, ck)]
                            gid = f"cell__{sanitize_id(pid)}__r{rnum}__{sanitize_id(rk)}__{sanitize_id(ck)}"
                            rgba = cmap(norm(vv))
                            rect = Rectangle(
                                (i_c - 0.5, i_r - 0.5),
                                1,
                                1,
                                facecolor=rgba,
                                edgecolor="none",
                                linewidth=0,
                            )
                            ax.add_patch(rect)
                            rect.set_gid(gid)
                            if total_cells <= 64:
                                lum = 0.2126 * rgba[0] + 0.7152 * rgba[1] + 0.0722 * rgba[2]
                                txt = ax.text(
                                    i_c,
                                    i_r,
                                    f"{vv:.2f}",
                                    ha="center",
                                    va="center",
                                    fontsize=typo["annotation_pt"],
                                    color="#FFFFFF" if lum < 0.45 else "#111111",
                                )
                                txt.set_gid(f"cellval__{sanitize_id(pid)}__r{rnum}")
                            register_primitive(
                                svg_gid=gid,
                                panel_id=pid,
                                primitive_type="heatmap_cell",
                                source_file=str(src_path),
                                row_indices=[rnum],
                                column_map={"row": row_col, "col": col_col, "value": val_col},
                                plotted_values={"row": rk, "col": ck, "value": vv},
                            )
                    ax.set_xlim(-0.5, len(col_keys) - 0.5)
                    ax.set_ylim(len(row_keys) - 0.5, -0.5)
                    sm = ScalarMappable(norm=norm, cmap=cmap)
                    sm.set_array([])
                    cbar = fig.colorbar(sm, ax=ax, fraction=0.046, pad=0.04)
                else:
                    im = ax.imshow(matrix, cmap=cmap_name, aspect="auto", vmin=vmin, vmax=vmax)
                    im.set_gid(f"heatmap__{sanitize_id(pid)}")
                    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
                    register_primitive(
                        svg_gid=f"heatmap__{sanitize_id(pid)}",
                        panel_id=pid,
                        primitive_type="heatmap_image",
                        source_file=str(src_path),
                        row_indices=[],
                        column_map={"row": row_col, "col": col_col, "value": val_col},
                        plotted_values={
                            "row_count": len(row_keys),
                            "col_count": len(col_keys),
                            "n_cells": total_cells,
                        },
                    )
                cbar_label = axes_cfg.get("zlabel") or val_col
                cbar.set_label(cbar_label)

            elif ctype == "stacked_bar":
                x_col = m["x"]
                y_col = m["y"]
                hue_col = m["hue"]
                normalize = bool(panel.get("normalize", False))

                categories: List[str] = []
                series_list: List[str] = []
                for row in rows:
                    cat = str(row.get(x_col, "")).strip()
                    ser = str(row.get(hue_col, "")).strip()
                    if cat not in categories:
                        categories.append(cat)
                    if ser not in series_list:
                        series_list.append(ser)
                for c_i, cat in enumerate(categories):
                    x_positions[cat] = float(c_i)

                cat_totals: Dict[str, float] = {cat: 0.0 for cat in categories}
                cell_entries: Dict[Tuple[str, str], Tuple[int, float]] = {}
                for rnum, row in zip(row_nums, rows):
                    cat = str(row.get(x_col, "")).strip()
                    ser = str(row.get(hue_col, "")).strip()
                    yv, ymiss = parse_float(row.get(y_col))
                    if ymiss or yv is None:
                        missing_notes.append({"panel": pid, "row": rnum, "column": y_col, "reason": "missing_y"})
                        continue
                    cell_entries[(cat, ser)] = (rnum, yv)
                    cat_totals[cat] += max(yv, 0.0)

                bottoms = [0.0] * len(categories)
                for s_i, ser in enumerate(series_list):
                    color = colors[s_i % len(colors)]
                    for c_i, cat in enumerate(categories):
                        if (cat, ser) not in cell_entries:
                            continue
                        rnum, raw_y = cell_entries[(cat, ser)]
                        plot_y = (100.0 * raw_y / cat_totals[cat]) if (normalize and cat_totals[cat] > 0) else raw_y
                        gid = f"sbar__{sanitize_id(pid)}__{sanitize_id(ser)}__r{rnum}__{sanitize_id(y_col)}"
                        bars = ax.bar(
                            [c_i],
                            [plot_y],
                            bottom=[bottoms[c_i]],
                            width=0.62,
                            color=color,
                            edgecolor="#FFFFFF",
                            linewidth=0.5,
                            label=ser if c_i == 0 else "_nolegend_",
                        )
                        bars[0].set_gid(gid)
                        bottoms[c_i] += plot_y
                        y_max_seen = max(y_max_seen, bottoms[c_i])
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="bar",
                            source_file=str(src_path),
                            row_indices=[rnum],
                            column_map={"x": x_col, "y": y_col, "hue": hue_col},
                            plotted_values={"x": cat, "y": raw_y, **({"pct": round(plot_y, 4)} if normalize else {})},
                            series=ser,
                            category=cat,
                            color=color,
                        )

                ax.set_xticks(list(range(len(categories))))
                rot = axes_cfg.get("xtick_rotation", 0)
                ax.set_xticklabels(categories, rotation=rot, ha="right" if rot else "center")
                if len(series_list) > 4:
                    ax.legend(title=hue_col, frameon=preset["legend"]["frameon"], loc="upper left", bbox_to_anchor=(1.02, 1.0))
                else:
                    ax.legend(title=hue_col, frameon=preset["legend"]["frameon"])

            elif ctype == "volcano":
                x_col = m["x"]
                y_col = m["y"]
                label_col = m.get("label")
                y_is_pval = bool(panel.get("y_is_pvalue", True))
                fc_thresh = float(panel.get("fc_thresh", 1.0))
                p_thresh = float(panel.get("p_thresh", 0.05))
                y_thresh = -math.log10(max(p_thresh, 1e-300))

                up_c, down_c, ns_c = "#D55E00", "#0072B2", "#999999"
                pts_v: List[Tuple[int, float, float, float, str, str]] = []
                for rnum, row in zip(row_nums, rows):
                    xv, xm = parse_float(row.get(x_col))
                    yv_raw, ym = parse_float(row.get(y_col))
                    if xm or ym or xv is None or yv_raw is None:
                        missing_notes.append({"panel": pid, "row": rnum, "columns": [x_col, y_col], "reason": "missing_xy"})
                        continue
                    yv_plot = -math.log10(max(yv_raw, 1e-300)) if y_is_pval else yv_raw
                    if yv_plot >= y_thresh and xv >= fc_thresh:
                        grp, col_c = "Up", up_c
                    elif yv_plot >= y_thresh and xv <= -fc_thresh:
                        grp, col_c = "Down", down_c
                    else:
                        grp, col_c = "NS", ns_c
                    lbl = str(row.get(label_col, "")).strip() if label_col else ""
                    pts_v.append((rnum, xv, yv_raw, yv_plot, grp, col_c, lbl))

                seen_grp: set[str] = set()
                if len(pts_v) <= 250:
                    for rnum, xv, yv_raw, yv_plot, grp, col_c, lbl in pts_v:
                        gid = f"volc__{sanitize_id(pid)}__{grp}__r{rnum}"
                        sc = ax.scatter(
                            [xv], [yv_plot], color=col_c, s=22, alpha=0.82, edgecolors="none",
                            label=grp if grp not in seen_grp else "_nolegend_",
                        )
                        seen_grp.add(grp)
                        sc.set_gid(gid)
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="scatter_point",
                            source_file=str(src_path),
                            row_indices=[rnum],
                            column_map={"x": x_col, "y": y_col},
                            plotted_values={"x": xv, "y": yv_raw, "neg_log10_p": round(yv_plot, 6)},
                            series=grp,
                            color=col_c,
                        )
                else:
                    for grp, col_c in [("Up", up_c), ("Down", down_c), ("NS", ns_c)]:
                        sub = [p for p in pts_v if p[4] == grp]
                        if not sub:
                            continue
                        gid = f"volc__{sanitize_id(pid)}__{grp}__n{len(sub)}"
                        sc = ax.scatter(
                            [p[1] for p in sub], [p[3] for p in sub], color=col_c, s=14, alpha=0.7,
                            rasterized=len(sub) > 2000, label=f"{grp} (n={len(sub)})",
                        )
                        sc.set_gid(gid)
                        register_primitive(
                            svg_gid=gid,
                            panel_id=pid,
                            primitive_type="scatter_series",
                            source_file=str(src_path),
                            row_indices=[p[0] for p in sub],
                            column_map={"x": x_col, "y": y_col},
                            plotted_values={
                                "count": len(sub),
                                "x_min": min(p[1] for p in sub),
                                "x_max": max(p[1] for p in sub),
                                "y_min": min(p[2] for p in sub),
                                "y_max": max(p[2] for p in sub),
                            },
                            series=grp,
                            color=col_c,
                        )

                ax.axvline(fc_thresh, color="#666666", linestyle="--", linewidth=0.7)
                ax.axvline(-fc_thresh, color="#666666", linestyle="--", linewidth=0.7)
                ax.axhline(y_thresh, color="#666666", linestyle="--", linewidth=0.7)
                if label_col:
                    top_n = int(panel.get("top_labels", 8))
                    sig_pts = sorted([p for p in pts_v if p[4] != "NS" and p[6]], key=lambda t: t[3], reverse=True)[:top_n]
                    for rnum, xv, _, yv_plot, _, _, lbl in sig_pts:
                        t = ax.text(xv, yv_plot, f" {lbl}", fontsize=typo["annotation_pt"], va="center", ha="left")
                        t.set_gid(f"volc_lbl__{sanitize_id(pid)}__r{rnum}")
                ax.legend(frameon=preset["legend"]["frameon"])

            elif ctype == "dotplot":
                x_col = m["x"]
                y_col = m["y"]
                size_col = m.get("size")
                color_col = m.get("color")
                cmap_name = panel.get("cmap", "viridis")
                cmap = plt.get_cmap(cmap_name)

                parsed_dots: List[Tuple[int, float, str, float, float]] = []
                for rnum, row in zip(row_nums, rows):
                    xv, xm = parse_float(row.get(x_col))
                    term = str(row.get(y_col, "")).strip()
                    if xm or xv is None or not term:
                        missing_notes.append({"panel": pid, "row": rnum, "columns": [x_col, y_col], "reason": "missing_xy"})
                        continue
                    sv = 10.0
                    if size_col:
                        sv_p, sm = parse_float(row.get(size_col))
                        if not sm and sv_p is not None:
                            sv = sv_p
                    cv = xv
                    if color_col:
                        cv_p, cm = parse_float(row.get(color_col))
                        if not cm and cv_p is not None:
                            cv = cv_p
                    parsed_dots.append((rnum, xv, term, sv, cv))

                cvals = [d[4] for d in parsed_dots]
                svals = [d[3] for d in parsed_dots]
                cmin, cmax = (min(cvals), max(cvals)) if cvals else (0.0, 1.0)
                if cmin == cmax:
                    cmax = cmin + 1.0
                norm_d = Normalize(vmin=cmin, vmax=cmax)
                smax = max(svals) if svals and max(svals) > 0 else 1.0

                for idx_d, (rnum, xv, term, sv, cv) in enumerate(parsed_dots):
                    gid = f"dot__{sanitize_id(pid)}__r{rnum}__{sanitize_id(term)}"
                    area = 28.0 + 140.0 * (max(sv, 0.0) / smax)
                    sc = ax.scatter([xv], [idx_d], s=area, color=[cmap(norm_d(cv))], edgecolors="#222222", linewidths=0.5)
                    sc.set_gid(gid)
                    col_map = {"x": x_col, "y": y_col}
                    plotted = {"x": xv, "term": term}
                    if size_col:
                        col_map["size"] = size_col
                        plotted["size"] = sv
                    if color_col:
                        col_map["color"] = color_col
                        plotted["color"] = cv
                    register_primitive(
                        svg_gid=gid,
                        panel_id=pid,
                        primitive_type="scatter_point",
                        source_file=str(src_path),
                        row_indices=[rnum],
                        column_map=col_map,
                        plotted_values=plotted,
                        category=term,
                    )

                ax.set_yticks(list(range(len(parsed_dots))))
                ax.set_yticklabels([textwrap.fill(d[2], width=28) if len(d[2]) > 30 else d[2] for d in parsed_dots])
                ax.invert_yaxis()
                sm_d = ScalarMappable(norm=norm_d, cmap=cmap)
                sm_d.set_array([])
                cbar_d = fig.colorbar(sm_d, ax=ax, fraction=0.046, pad=0.04)
                cbar_d.set_label(axes_cfg.get("zlabel") or color_col or x_col)

            # Axis labels + units
            xlabel = axes_cfg.get("xlabel", m.get("x", ""))
            if axes_cfg.get("xunit"):
                xlabel = f"{xlabel} ({axes_cfg['xunit']})"
            ylabel = axes_cfg.get("ylabel", m.get("y", ""))
            if axes_cfg.get("yunit"):
                ylabel = f"{ylabel} ({axes_cfg['yunit']})"
            if xlabel and ctype != "heatmap":
                ax.set_xlabel(xlabel)
            if ylabel and ctype != "heatmap":
                ax.set_ylabel(ylabel)
            if panel.get("title"):
                ax.set_title(panel["title"], pad=6)

            if axes_cfg.get("xscale"):
                ax.set_xscale(axes_cfg["xscale"])
            if axes_cfg.get("yscale"):
                ax.set_yscale(axes_cfg["yscale"])
            if axes_cfg.get("xlim"):
                ax.set_xlim(axes_cfg["xlim"])
            if axes_cfg.get("ylim"):
                ax.set_ylim(axes_cfg["ylim"])

            # Spines (keep box frame for heatmaps)
            if ctype != "heatmap":
                for sp_name, visible in spines_cfg.items():
                    ax.spines[sp_name].set_visible(bool(visible))

            # Significance brackets
            if ann_cfg.get("significance"):
                ymin_cur, ymax_cur = ax.get_ylim()
                add_significance_brackets(
                    ax=ax,
                    sig_list=ann_cfg["significance"],
                    x_positions=x_positions,
                    y_top=max(y_max_seen, ymax_cur * 0.9),
                    y_span=max(ymax_cur - ymin_cur, 1e-6),
                    fontsize=typo["annotation_pt"],
                    panel_id=pid,
                )

            # Sample size & error-bar semantics footnote (auto-includes yerr_type when mapped)
            note_parts: List[str] = []
            if ann_cfg.get("sample_size_note"):
                note_parts.append(str(ann_cfg["sample_size_note"]).strip())
            yerr_type = m.get("yerr_type")
            if m.get("yerr") and yerr_type:
                joined_so_far = " ".join(note_parts).lower()
                if str(yerr_type).lower() not in joined_so_far:
                    note_parts.append(f"Error bars: {yerr_type}")
            if note_parts:
                ax.text(
                    0.99,
                    -0.22,
                    "; ".join(note_parts),
                    transform=ax.transAxes,
                    ha="right",
                    va="top",
                    fontsize=typo["annotation_pt"],
                    color="#444444",
                )

            # Multi-panel label
            if layout.get("panel_labels", len(panels) > 1):
                plabel = format_panel_label(p_idx, typo.get("panel_label_case", "lower"))
                ptxt = ax.text(
                    -0.14,
                    1.06,
                    plabel,
                    transform=ax.transAxes,
                    fontsize=typo["panel_label_pt"],
                    fontweight=typo.get("panel_label_weight", "bold"),
                    va="top",
                    ha="left",
                )
                ptxt.set_gid(f"panel_label__{sanitize_id(pid)}")

        overlaps = check_text_overlaps(fig)

        export_cfg = spec["export"]
        out_dir = Path(export_cfg["output_dir"])
        if not out_dir.is_absolute():
            out_dir = (base_dir / out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        basename = export_cfg["basename"]
        formats = export_cfg.get("formats", ["svg", "pdf", "png"])
        dpi = int(export_cfg.get("dpi", preset["export"]["dpi_raster"]))
        transparent = bool(export_cfg.get("transparent", preset["export"]["transparent"]))
        facecolor = "none" if transparent else preset["export"].get("facecolor", "#FFFFFF")

        exported_files: Dict[str, str] = {}
        for fmt in formats:
            out_file = out_dir / f"{basename}.{fmt}"
            fig.savefig(
                out_file,
                format=fmt,
                dpi=dpi,
                bbox_inches="tight",
                transparent=transparent,
                facecolor=facecolor,
            )
            exported_files[fmt] = str(out_file)

        plt.close(fig)
        for w in wrec:
            captured_warnings.append(f"{w.category.__name__}: {w.message}")

    trace_map = {
        "figure_id": spec["figure_id"],
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "sources": [
            {
                "source_file": str(info["path"]),
                "file_name": info["path"].name,
                "sha256": info["sha256"],
                "row_count": len(info["rows"]),
                "columns": info["columns"],
            }
            for info in source_cache.values()
        ],
        "primitives": primitives,
        "reverse_index": reverse_index,
    }
    trace_path = out_dir / f"{basename}_traceability_map.json"
    trace_path.write_text(json.dumps(trace_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Save the exact spec used alongside outputs (with resolved source_file paths)
    # so an independent reviewer can reproduce the figure directly from out_dir.
    spec_copy_path = out_dir / f"{basename}_chart_spec.json"
    if spec_copy_path.resolve() != spec_path.resolve():
        resolved_spec = json.loads(json.dumps(spec))
        for p in resolved_spec.get("panels", []):
            sf = Path(p["source_file"])
            if not sf.is_absolute():
                p["source_file"] = str((base_dir / sf).resolve())
        spec_copy_path.write_text(json.dumps(resolved_spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    glyph_warnings = [w for w in captured_warnings if "glyph" in w.lower() or "missing from font" in w.lower()]
    diagnostics = {
        "figure_id": spec["figure_id"],
        "preset": preset_name,
        "palette": palette_name,
        "figsize_in": [round(fig_w, 3), round(fig_h, 3)],
        "exported_files": exported_files,
        "traceability_map": str(trace_path),
        "font_resolution": font_report,
        "text_overlaps": overlaps,
        "missing_data_events": missing_notes,
        "glyph_warnings": glyph_warnings,
        "all_warnings": captured_warnings,
    }
    diag_path = out_dir / f"{basename}_render_diagnostics.json"
    diag_path.write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return diagnostics


def main() -> int:
    parser = argparse.ArgumentParser(description="Build publication-grade scientific chart from chart_spec.json.")
    parser.add_argument("spec", help="Path to chart_spec.json")
    args = parser.parse_args()
    diag = build_chart(Path(args.spec).resolve())
    print(json.dumps(diag, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
