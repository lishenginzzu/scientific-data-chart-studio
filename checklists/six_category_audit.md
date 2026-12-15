# Six-Category Scientific Chart Audit Checklist

Every generated or edited chart MUST be audited against all 6 categories before final delivery. Automated checks are executed by `scripts/chart_auditor.py`; visual/semantic items that require human or multimodal review are flagged explicitly.

---

## 1. Scientific Entities (`scientific_entities`)
- [ ] **Exact spelling parity**: All gene symbols, protein names, species names, chemical formulas, drug/material names, and experimental group names match the source table / `task.md` verbatim.
- [ ] **Formatting conventions**:
  - Species names italicized (*Escherichia coli*, *Homo sapiens*, *Arabidopsis thaliana*).
  - Human genes italicized uppercase (*TP53*), proteins upright uppercase (TP53); mouse genes italicized title-case (*Trp53*), proteins upright uppercase (TRP53).
  - Chemical formulas use proper subscripts (`CO₂`, `H₂O`, `Ca²⁺`) rather than raw `CO2` or `Ca2+` where typography allows.
- [ ] **No hallucinated entities**: Zero invented group labels, pathways, or annotations absent from input sources.

## 2. Spatial Relations (`spatial_relations`)
- [ ] **Multi-panel alignment**: Subplots align cleanly on shared baselines/axes; panel labels (`a, b, c` or `A, B, C`) are consistently positioned at the top-left of each panel outside the plot frame.
- [ ] **Zero text overlap**: No overlapping x/y tick labels, axis titles, data value labels, significance brackets, or legend entries (verified programmatically via Matplotlib renderer bounding boxes and visually on rendered PNG).
- [ ] **No clipping**: All titles, axis labels, colorbars, error bar caps, significance stars, and footnotes sit cleanly inside the canvas bounding box.
- [ ] **Balanced whitespace**: Margins and inter-panel gaps prevent crowding without wasting canvas area.

## 3. Data Encoding (`data_encoding`)
- [ ] **100% source value fidelity**: Every plotted bar height, line vertex, scatter coordinate, box/violin statistic, heatmap cell, and error bar span matches the raw source table within numerical tolerance (`rtol=1e-4, atol=1e-6`).
- [ ] **Bidirectional traceability**: Every primary data primitive carries a unique SVG `id`/`gid` recorded in `traceability_map.json`, enabling `SVG element <-> (source_file, row_index, column_name)` lookup in both directions.
- [ ] **Honest baselines & scales**:
  - Bar charts start at `0` (never truncated without explicit break marker and justification).
  - Log axes contain strictly positive values (`> 0`) and clearly indicate logarithmic scale (`log₁₀` / `10^n`).
  - Missing values (`NaN`/`NA`) are explicitly logged and never silently coerced to `0`.
- [ ] **Error bar semantics**: Error bars explicitly state what they represent (SD, SEM, 95% CI, IQR) in the axis label, legend, or caption—and use the exact column from the source table without inventing uncertainty.
- [ ] **Colorblind & grayscale safety**: Quantitative maps use perceptually uniform colormaps (`viridis`, `cividis`, `RdBu_r` centered at neutral midpoint), never `jet`/`rainbow`. Categorical series use CVD-safe palettes (e.g., Okabe-Ito, Paul Tol) or redundant marker/linestyle/hatch encoding.

## 4. Legend & Annotations (`legend_annotations`)
- [ ] **Axis labels & units**: Every quantitative axis has a clear variable name AND explicit SI/domain unit in parentheses or brackets (e.g., `Concentration (µM)`, `Time (h)`).
- [ ] **Legend-series parity**: Every legend handle color, marker, linestyle, and label matches the exact plotted series; no duplicate, orphan, or swapped legend entries.
- [ ] **Significance & sample size**: Significance markers (`*`, `**`, `***`, `ns`, or exact `p = ...`) match the source statistical table verbatim; bracket endpoints connect the exact compared groups; sample sizes (`n = ...`) are stated whenever present in source data.
- [ ] **Caption/footnote completeness**: Summarizes chart type, error bar meaning, sample size, significance thresholds, and source file reference.

## 5. Editable Source (`editable_source`)
- [ ] **Text preserved as editable text**: SVG contains real `<text>` elements (`svg.fonttype = 'none'`), and PDF embeds TrueType fonts (`pdf.fonttype = 42`)—NEVER outlined/vectorized glyph paths (`text-to-path`) and NEVER bitmap-only delivery.
- [ ] **No CJK mojibake / tofu**: Every non-ASCII/CJK string is rendered with a verified system font containing those glyphs; zero `Glyph missing from font` warnings.
- [ ] **Structured layers & IDs**: SVG `<g>` groups organize panels, axes, legends, and data primitives with semantic `id` attributes so downstream editors (Illustrator, Inkscape, Figma, or `svg_editor.py`) can select and modify elements cleanly.
- [ ] **Reproducible code**: Clean, deterministic Python script saved alongside outputs so an independent reviewer can re-run from raw data and reproduce the figure.

## 6. Export Specifications (`export_specs`)
- [ ] **Required deliverables present**: Editable vector source (`.svg` and/or `.pdf`) AND real rendered raster preview (`.png`) exist in `/app/output` with non-zero file size and valid file headers.
- [ ] **Physical dimensions & DPI**: Canvas width matches target column/journal spec; raster PNG exported at ≥ 300 DPI (600 DPI for print journals).
- [ ] **Background & color mode**: White or transparent background matches task requirement; high contrast for print/screen legibility.
- [ ] **Contract compliance**: `result.json` preserves every field of the original `output_contract` plus `case_id`, provenance paths, audit status, and honest uncertainty/limitation notes.
