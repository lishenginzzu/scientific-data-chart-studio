---
name: scientific-data-chart-studio
description: Publication-grade scientific data chart generation, journal-style editing, bidirectional data-to-SVG-primitive traceability, CJK/Latin editable-vector font resolution, and automated 6-category scientific chart auditing. Use whenever creating, styling, auditing, or editing scientific data charts (bar, grouped/horizontal bar, line, scatter, box, violin, heatmap, multi-panel figures) from raw tables, statistical results, or experimental records.
---

# Scientific Data Chart Studio (`scientific-data-chart-studio`)

## 1. Purpose & Task Boundary

This Skill turns raw scientific data (CSV, TSV, XLSX, JSON, statistical tables, experimental records, or existing editable SVG figures) into **publication-ready, editable, bidirectionally traceable** scientific charts with real rendered previews and an automated **6-category audit report**.

- **In Scope**:
  1. Loading and profiling raw source tables with SHA-256 provenance and missing/outlier/scale/gene-date diagnostics.
  2. Generating single- and multi-panel scientific charts (`bar`, `grouped_bar`, `barh`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`) with error bars (auto-displaying `yerr_type` SD/SEM/CI in footnotes), exact sub-bar significance brackets (`"Category::Series"`), sample sizes (`n`), and journal-compliant typography/colors.
  3. Editing existing charts (re-rendering from updated `chart_spec.json` or surgical XML editing via `scripts/svg_editor.py`) while preserving editable text and layer IDs.
  4. Enforcing **bidirectional data ↔ SVG primitive traceability** (`SVG gid` ↔ `source_file, row_index, column_name`).
  5. Running automated **6-category scientific chart auditing** (`scientific_entities`, `spatial_relations`, `data_encoding`, `legend_annotations`, `editable_source`, `export_specs`) and packaging contract-compliant `/app/output/result.json`.
- **Out of Scope (Strict Boundary)**:
  - Do **not** choose or alter statistical hypothesis tests, fabricate significance claims, or argue for statistical validity beyond what is in the source material.
  - Do **not** design experimental protocols, experimental apparatus, or technical roadmaps.
  - Do **not** invent, smooth away, or silently drop/zero-impute raw data values.

## 2. Runtime Paths & Budget Discipline

When running inside the Harbor evaluation container (budget: **64 model requests, 900 s, 16,384 tokens/turn**):
- Skill root: `/skills/weekly-skill` (resolve script paths relative to this `SKILL.md` directory).
- Raw inputs: `/input/case.json`, `/input/task.md`, and accompanying data/PDF/SVG files.
- Working directory: `/app/work` (store intermediate profiles, specs, and scripts here).
- Deliverables directory: `/app/output` (store editable `.svg`/`.pdf`, rendered `.png` preview, traceability/audit/provenance JSONs, reproducible script, and contract-compliant `result.json`).
- **Early Checkpoint Rule**: Produce a verified v1 chart + PNG preview + draft `result.json` in `/app/output` within the first 10–15 turns, then run targeted audit-and-repair iterations (max 2 repair passes). Never leave `/app/output` empty while perfecting minor styling.

## 3. Standard 5-Stage Execution Protocol

Let `$SKILL` denote the directory containing this `SKILL.md` (e.g., `/skills/weekly-skill`).

### Stage 1: Environment & Source-Data Inspection
1. Read `/input/case.json` and `/input/task.md` first. Note the exact `case_id`, `output_contract`, required figure formats, journal/template rules, and biological/scientific entity spellings.
2. Probe the runtime environment (never assume fonts or packages exist):
   ```bash
   python3 "$SKILL/scripts/env_probe.py" --out /app/work/env_report.json
   ```
3. Profile every raw source table (CSV/TSV/JSON/XLSX; for multi-sheet `.xlsx` files, run `--list-sheets` first or inspect `available_sheets`):
   ```bash
   python3 "$SKILL/scripts/data_profiler.py" /input/<data_file> --out /app/work/data_profile.json
   ```
   - Inspect `warnings` for `MISSING_VALUES`, `INF_VALUES`, `EXTREME_SCALE`, `LONG_LABELS`, and `POSSIBLE_EXCEL_GENE_DATE`.
   - If the input includes an existing `.svg` to edit, inspect it first:
     ```bash
     python3 "$SKILL/scripts/svg_editor.py" inspect /input/<existing.svg>
     ```
   - If raw data lives inside a PDF, extract tables directly from the real PDF using tools confirmed in `env_report.json` (`pypdf`, `pdfplumber`, `pdftotext`, etc.) and save the extracted CSV to `/app/work/` with page/table provenance.

### Stage 2: Declarative Chart Specification (`chart_spec.json`)
Create `/app/work/chart_spec.json` conforming to `schemas/contracts_schema.json`:
- Choose a journal preset from `styles/journal_presets.json`: `nature`, `science`, `cell`, `ieee`, `cn_academic`, or `presentation`.
- Choose a colorblind-safe palette from `styles/color_palettes.json`: `okabe_ito` (default), `tol_bright`, `tol_muted`, `aaas_safe`, `grayscale_print`. Never use `jet`/`rainbow` for quantitative data.
- Map visual channels (`x`, `y`, `hue`, `yerr`, `yerr_type`, `row`, `col`, `value`, `size`, `color`, `label`) directly to exact source column names—**never hardcode numeric arrays into the spec**.
- For grouped-bar significance brackets, pass `"x1": "Category::SeriesA", "x2": "Category::SeriesB"` to anchor brackets directly on the compared sub-bars (or `"Category"` for group centers).
- Populate `axes.xunit` / `axes.yunit`, `annotations.significance` (verbatim from source statistical results), `annotations.sample_size_note`, and `annotations.scientific_entities` (exact spellings from source files, following `checklists/biological_and_source_guide.md`; prefer `fontstyle="italic"` over mathtext `$\it{...}$` so biological entity text stays intact and searchable inside SVG `<text>`).

### Stage 3: Build Editable Chart + Bidirectional Traceability (or Surgical SVG Edit)
- **Path A — Generate from Raw Data (Standard)**:
  ```bash
  python3 "$SKILL/scripts/chart_builder.py" /app/work/chart_spec.json
  ```
  This automatically:
  - Resolves Latin + CJK system fonts and enforces `svg.fonttype='none'`, `pdf.fonttype=42`, `axes.unicode_minus=False`.
  - Tags every data primitive artist with deterministic semantic `gid` attributes (`bar__...`, `line__...`, `pt__...`, `box__...`, `cell__...`).
  - Checks Matplotlib renderer text bounding boxes for overlaps (`render_diagnostics.json`).
  - Exports editable `.svg`, `.pdf`, high-DPI `.png` preview, and `*_traceability_map.json`.
  - *Complex custom plots*: If a case requires a specialized plot type beyond `chart_builder.py` (e.g., volcano plot with custom callouts, Kaplan-Meier curve, broken axis, dual-y axis, clustered dendrogram), import `font_manager_ext.apply_publication_rcparams` and `data_profiler.load_table` into a clean `/app/work/generate_chart.py`, set semantic `.set_gid(...)` on every primary artist, and write the same `traceability_map.json` schema!

- **Path B — Surgical Edit of Existing Editable SVG**:
  Write `/app/work/svg_edits.json` (`replace_text`, `replace_color`, `set_font_family`) and run:
  ```bash
  python3 "$SKILL/scripts/svg_editor.py" edit /input/<existing.svg> --edits /app/work/svg_edits.json --out /app/output/<edited.svg>
  ```
  Then render a real PNG/PDF preview from the edited SVG (using `cairosvg`, `rsvg-convert`, or `inkscape` confirmed in `env_report.json`) so previews are always genuinely rendered.

### Stage 4: Automated 6-Category Audit & Closed-Loop Repair
1. Run the independent auditor:
   ```bash
   python3 "$SKILL/scripts/chart_auditor.py" \
     --svg /app/output/<basename>.svg \
     --trace /app/output/<basename>_traceability_map.json \
     --spec /app/work/chart_spec.json \
     --diag /app/output/<basename>_render_diagnostics.json \
     --png /app/output/<basename>.png \
     --pdf /app/output/<basename>.pdf \
     --out /app/output/<basename>_audit_report.json
   ```
2. Verify bidirectional traceability spot-checks:
   ```bash
   python3 "$SKILL/scripts/svg_editor.py" query --trace /app/output/<basename>_traceability_map.json --row 2
   ```
3. Visually inspect `/app/output/<basename>.png` (if image reading is available) against `checklists/six_category_audit.md`.
4. **Closed-Loop Repair**: If `overall_status` is `FAIL` or `WARN` (e.g., text overlap, missing entity, missing CJK glyph, low DPI, bar baseline mismatch), fix `chart_spec.json` or the custom script, re-run Stages 3–4, and record the exact `v1 -> v2` diff.

### Stage 5: Provenance Manifest & Strict `result.json` Packaging
1. Copy the reproducible script/spec into `/app/output/` if appropriate for the case contract.
2. Assemble `provenance_manifest.json` and `/app/output/result.json` while preserving **every field** of `/input/case.json`'s `output_contract` and `case_id`:
   ```bash
   python3 "$SKILL/scripts/contract_packager.py" \
     --case-json /input/case.json \
     --output-dir /app/output \
     --audit /app/output/<basename>_audit_report.json \
     --trace /app/output/<basename>_traceability_map.json \
     --diag /app/output/<basename>_render_diagnostics.json \
     --overrides /app/work/result_overrides.json \
     --script /app/output/generate_chart.py \
     --status completed
   ```
3. Verify `valid: true` and `missing_contract_keys: []` in the packager output before finishing.

## 4. Exception Handling Quick Reference

| Failure Mode | Detection | Mandatory Recovery Action |
| --- | --- | --- |
| Missing column / schema mismatch | `data_profiler.py` column list | Inspect exact column headers (whitespace/BOM/encoding); never guess values; report unresolvable missing fields in `uncertainties`. |
| `NaN` / `NA` / `Inf` values | `MISSING_VALUES` / `INF_VALUES` | Exclude from numeric primitive cleanly, log exact row numbers in `missing_data_events` & caption; **never** silently impute as `0`. |
| Extreme scale (≥10³ span) | `EXTREME_SCALE` warning | Use scientific notation or `yscale: "log"` (only if all values > 0); never silently drop zero/negative points on a log axis. |
| Long category labels (>18 chars) | `LONG_LABELS` or `text_overlaps` | Auto-wrap text, rotate x-ticks 35°–45° (`ha="right"`), or switch to `barh` horizontal bars. |
| Missing CJK / scientific font | `glyph_warnings` or `matched_cjk: []` | Use `font_manager_ext.py` fallback stack; if container has zero CJK fonts, log limitation in `uncertainties` rather than fabricating success. |
| Text / legend / bracket overlap | `text_overlaps` in `render_diagnostics.json` | Expand `figsize_in`, move legend outside (`bbox_to_anchor`), increase `ylim` headroom, or adjust `xtick_rotation`. |
| Export / rasterization failure | `chart_auditor.py` `export_specs` FAIL | Enforce `matplotlib.use("Agg")`; verify SVG/PDF/PNG magic bytes and non-zero size; fallback to `cairosvg`/`pdftoppm` if needed. |

See `docs/TROUBLESHOOTING.md` for full recovery recipes and `docs/METHODOLOGY.md` for architecture, design rationale, and known limitations.
