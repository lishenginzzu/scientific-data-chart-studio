# Minimal Illustrative Example (`[示例 / Illustrative Example — Non-Official]`)

> **IMPORTANT NOTICE**: The files in `examples/` are **synthetic illustrative examples** designed solely to demonstrate how to invoke `scientific-data-chart-studio`. They are **NOT** official benchmark cases, hidden test inputs, or official evaluation outputs.

## Included Files
- `sample_expression.csv`: Synthetic 12-row biological expression table (`gene`, `condition`, `time_h`, `rel_expr`, `sd`, `n`) containing a deliberate missing value (`NA` on row 13) to demonstrate honest missing-data handling.
- `sample_chart_spec.json`: Declarative two-panel *Nature*-preset specification (Panel `a`: grouped bar chart with SD error bars & significance brackets; Panel `b`: time-course line chart).

## Step-by-Step Invocation

```bash
# 1. Probe environment & fonts
python3 scripts/env_probe.py --out /tmp/demo_out/env_report.json

# 2. Profile source table (computes SHA-256 and detects the NA on row 13)
python3 scripts/data_profiler.py examples/sample_expression.csv --out /tmp/demo_out/profile.json

# 3. Build editable SVG, PDF, 600 DPI PNG preview, and bidirectional traceability map
python3 scripts/chart_builder.py examples/sample_chart_spec.json

# 4. Run automated 6-category audit
python3 scripts/chart_auditor.py \
  --svg /tmp/demo_out/demo_expr.svg \
  --trace /tmp/demo_out/demo_expr_traceability_map.json \
  --spec examples/sample_chart_spec.json \
  --diag /tmp/demo_out/demo_expr_render_diagnostics.json \
  --png /tmp/demo_out/demo_expr.png \
  --pdf /tmp/demo_out/demo_expr.pdf \
  --out /tmp/demo_out/demo_expr_audit.json

# 5. Query bidirectional traceability (source row 2 -> SVG element gid, and reverse)
python3 scripts/svg_editor.py query \
  --trace /tmp/demo_out/demo_expr_traceability_map.json \
  --source-file sample_expression.csv --row 2
```

## Expected Illustrative Output Summary
- Editable vector files: `demo_expr.svg` (real `<text>` elements + semantic `<g id="bar__pA__...">` tags) and `demo_expr.pdf` (TrueType embedded fonts).
- Rendered preview: `demo_expr.png` (600 DPI, verified via PNG `pHYs` chunk).
- Traceability: `demo_expr_traceability_map.json` linking every bar/line artist to exact CSV row indices and column names.
- Audit report: `demo_expr_audit.json` reporting `PASS` across all 6 categories (`scientific_entities`, `spatial_relations`, `data_encoding`, `legend_annotations`, `editable_source`, `export_specs`). The `NA` on row 13 is flagged by `data_profiler.py`; this demo's two panels filter it out (Panel A keeps `time_h=12`, Panel B keeps `gene=TP53`), so it does not reach the builder's missing-data path.
