# Methodology, Innovations & Boundary Analysis

## 1. Closed-Loop Architecture ("Profile → Spec → Build/Edit → Trace → Audit → Package")

Generic LLM plotting workflows generate ad-hoc scripts in one shot, often hardcoding numbers, dropping `NaN`s silently, emitting outlined SVG text or broken CJK glyphs, and leaving no way to verify that a plotted bar matches row *i*, column *j* of the raw table.

`scientific-data-chart-studio` replaces ad-hoc plotting with a **6-stage closed-loop engineering pipeline**:

```text
Raw Source Table (CSV/TSV/XLSX/JSON) + /input/case.json + task.md
   │
   ▼  [1] env_probe.py + data_profiler.py
      (SHA-256 hash, schema, missing/Inf/scale/long-label/gene-date checks)
   │
   ▼  [2] Declarative chart_spec.json + styles/journal_presets.json + color_palettes.json
      (Decouples data schema, visual channels, journal typography, and export targets)
   │
   ▼  [3] chart_builder.py (or custom script importing font_manager_ext.py)
      • CJK + Latin font resolution + editable vector flags (svg.fonttype='none', pdf.fonttype=42)
      • Semantic SVG gid injection on every primary artist
      • Renderer-level text bounding-box overlap check
      • Exports: .svg + .pdf + .png preview + traceability_map.json + render_diagnostics.json
   │
   ▼  [4] chart_auditor.py + svg_editor.py query
      • Automated 6-category audit (entities, spatial, data encoding, annotations, editable source, export)
      • Independent raw-table <-> traceability_map <-> SVG XML numerical cross-check
      • If FAIL/WARN -> targeted repair loop (max 2 iterations) with revision diff
   │
   ▼  [5] contract_packager.py
      • provenance_manifest.json + strict output_contract /app/output/result.json
```

## 2. Core Innovations

### 2.1 Bidirectional Data ↔ SVG Primitive Traceability
- **Forward (`data → SVG`)**: Every plotted bar, line series, scatter point, box/violin, or heatmap cell receives a deterministic `gid` (`bar__pA__sWT__r2__cExpr`) via Matplotlib's `artist.set_gid()`, which writes `<g id="...">` directly into the editable SVG DOM.
- **Reverse (`SVG → data`)**: `traceability_map.json` stores both `primitives` (each `svg_gid` → `source_file`, `row_indices`, `column_map`, `plotted_values`, `color`) and `reverse_index` (`file::row::col` → `[svg_gid, ...]`).
- **Independent Verification**: `chart_auditor.py` re-reads the raw source file from disk, verifies its SHA-256 hash, parses the exported SVG XML, checks that every traced `svg_gid` exists in the SVG, and numerically compares every plotted value against the raw table cell within `rtol=1e-4, atol=1e-6`.

### 2.2 Declarative Visual-Encoding Spec + Surgical SVG Editor
- Separating `chart_spec.json` from rendering code allows an Agent to change journal preset (`nature` → `cn_academic`), column width (`single` → `double`), palette, or axis rotation in 3 lines of JSON without rewriting plotting logic—cutting end-to-end turns and redraw errors.
- For tasks that supply an **existing SVG** to edit, `scripts/svg_editor.py` performs deterministic XML-level updates (text relabeling, color remapping, font-family fixes) while preserving layers and emitting a structured `revision_diff`.

### 2.3 Automatic CJK + Scientific Typography & Editability Guardrails
- `font_manager_ext.py` inspects all chart strings for CJK code points, queries installed system fonts dynamically, constructs a Latin-primary + CJK-fallback font stack, disables Unicode minus-sign breakage (`axes.unicode_minus=False`), and enforces `svg.fonttype='none'` and `pdf.fonttype=42`.

## 3. Comparison vs. Baseline & Generic Tools (Innovation Evidence)

| Dimension | Generic Plotting Libraries (`matplotlib`/`seaborn`) | Base Agent (No Skill) | `scientific-data-chart-studio` (This Skill) |
| --- | --- | --- | --- |
| **Data-to-Primitive Fidelity** | Manual; no built-in link from SVG DOM to CSV rows | Frequently hardcodes numbers or drops `NaN` silently | Automated SHA-256 profiling + bidirectional `gid` traceability + numerical cross-audit |
| **CJK & Editable Vector Output** | Defaults to `DejaVu Sans` (CJK tofu) and `svg.fonttype='path'` (outlined text) | Often delivers PNG-only or broken Chinese labels | Automatic CJK font discovery + enforced `svg.fonttype='none'` & `pdf.fonttype=42` |
| **Journal Styling & CVD Safety** | Ad-hoc rcParams per script; easy to misuse `jet`/cluttered spines | Inconsistent fonts, sizes, and non-CVD palettes | 6 reusable publication presets + verified Okabe-Ito/Tol palettes |
| **6-Category Quality Audit** | None built-in | Relies on subjective self-assessment | Programmatic 6-category auditor (XML `<text>`, PNG `pHYs` DPI, bbox overlap, raw-value parity) |
| **Output Contract Safety** | N/A | Often drops `output_contract` fields in `result.json` | `contract_packager.py` enforces 100% key preservation + provenance manifest |
| **Turn & Token Efficiency** | High boilerplate per figure | Repeats 200+ lines of setup/debug per case | Single declarative JSON + reusable CLI scripts; early checkpointing within 64-turn budget |

## 4. Explicit Scope & Limitations

- **Does NOT perform statistical test selection or experimental design**: The Skill renders and audits provided data/statistics faithfully; it never invents p-values or recommends experimental protocols.
- **Declarative chart scope**: Covers the 8 primary scientific chart families out of the box; specialized domain plots fall back cleanly to custom Python scripts importing the Skill's font, profiler, and audit modules.
- **Visual nuance**: Programmatic overlap checks catch text collisions, while final visual review of the rendered PNG remains essential for aesthetic polish.
