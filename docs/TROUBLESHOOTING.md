# Troubleshooting & Exception Recovery Guide

Concrete detection signals and recovery steps for the 7 primary failure modes in scientific data charting.

---

## 1. Missing Columns or Schema Mismatch
- **Symptom**: `KeyError` during build, or `data_profiler.py` shows unexpected header names (e.g., trailing spaces, UTF-8 BOM `\ufeff`, or renamed columns).
- **Recovery**:
  1. Inspect `columns` in `/app/work/data_profile.json`. `data_profiler.py` automatically strips BOM (`utf-8-sig`) and surrounding whitespace.
  2. Update `chart_spec.json` `mapping` to match exact header strings.
  3. If a required column genuinely does not exist in any input file, do **not** fabricate values—record the gap in `uncertainties` and set `status: "partial"` if appropriate.

## 2. Null / `NaN` / `NA` / `Inf` Values
- **Symptom**: `data_profiler.py` emits `MISSING_VALUES` or `INF_VALUES`.
- **Recovery**:
  - `chart_builder.py` skips missing numeric values cleanly (never imputes `0`) and logs each skipped row in `render_diagnostics.json` (`missing_data_events`).
  - Explicitly note missing-value exclusions and final `n` per group in `annotations.sample_size_note` and `provenance_manifest.json`.
  - For `Inf` values, verify whether they represent division-by-zero fold changes; report in `uncertainties` rather than silently clipping.

## 3. Extreme Scale / Orders of Magnitude
- **Symptom**: `EXTREME_SCALE` warning (`positive_magnitude_ratio >= 1000`), or small bars become invisible next to a giant outlier.
- **Recovery**:
  - If all values are strictly positive (`has_zero_or_negative: false`), set `"yscale": "log"` in `panel.axes` and include `(log₁₀ scale)` in the axis label.
  - If zeros or negative values exist, do **not** apply a blind log scale (which silently drops `<= 0` points); instead use scientific notation, split into an inset/broken-axis custom script, or note the exact transformation (`log2(x + 1)`) only if requested by the task.

## 4. Long Category Labels & Axis Crowding
- **Symptom**: `LONG_LABELS` warning (`max_label_length > 18`) or `text_overlaps` in `render_diagnostics.json`.
- **Recovery**:
  - `chart_builder.py` auto-wraps labels > 16 chars when `xtick_rotation == 0`.
  - For 6+ long categories, either set `"xtick_rotation": 35` (or `45`), switch `"chart_type": "barh"`, or widen `figsize_in`.

## 5. Missing Fonts / CJK Mojibake (□□□) / Broken Minus Sign
- **Symptom**: `glyph_warnings` in `render_diagnostics.json`, or `matched_cjk: []` in `font_resolution`.
- **Recovery**:
  1. Run `python3 "$SKILL/scripts/env_probe.py"` to see every installed font in the container.
  2. If a CJK font exists under an unusual family name, pass it explicitly or register its `.ttf`/`.otf` path via `matplotlib.font_manager.fontManager.addfont(path)`.
  3. Always keep `axes.unicode_minus = False` so ASCII `-` renders reliably even when a CJK font lacks U+2212.
  4. If the container has zero CJK fonts installed, document the environment limitation honestly in `uncertainties`.

## 6. Visual Occlusion (Overlapping Legends, Brackets, or Panel Labels)
- **Symptom**: `spatial_relations` reports `WARN` (`text_overlaps > 0`), or visual PNG check shows legend covering data points or significance brackets colliding with titles.
- **Recovery**:
  - Increase `figsize_in` height by 15–25%.
  - Increase `ylim` upper bound to create headroom above significance brackets.
  - Place legends outside the plot area (`loc="upper left", bbox_to_anchor=(1.02, 1.0)`) in custom scripts or reduce legend columns.

## 7. Export Failure or Outlined/Low-DPI Output
- **Symptom**: `export_specs` or `editable_source` reports `FAIL` in `audit_report.json`.
- **Recovery**:
  - Always set `matplotlib.use("Agg")` before importing `pyplot` in headless containers.
  - Verify `svg.fonttype == "none"` and `pdf.fonttype == 42` so text is never converted to `<path>` outlines.
  - Ensure `dpi >= 300` (600 for print journals) and re-run `chart_auditor.py` to confirm valid PNG `IHDR`/`pHYs` and PDF `%PDF-` headers.
  - If editing an SVG with `svg_editor.py`, render the PNG preview using `cairosvg`, `rsvg-convert`, or `inkscape` (checked via `env_probe.py`)—never submit an unrendered preview claim.
