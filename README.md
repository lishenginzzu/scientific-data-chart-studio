# Scientific Data Chart Studio (`scientific-data-chart-studio`)

A modular, publication-grade AI Agent Skill for **scientific data chart generation, journal-style adaptation, surgical editable-SVG modification, bidirectional data-to-primitive traceability, and automated 6-category scientific auditing**.

## Core Capabilities

1. **Zero-Hallucination Data Ingestion (`scripts/data_profiler.py`)**: Reads CSV, TSV, JSON, and XLSX tables directly from disk, computes SHA-256 provenance hashes, and flags missing values, `Inf`, extreme scales, long labels, and Excel-corrupted biological gene-date symbols (`1-Mar`, `1-Sep`).
2. **Journal Presets & CVD-Safe Palettes (`styles/`)**: Ready-to-use physical column widths, typography, line weights, and export configs for *Nature*, *Science*, *Cell*, *IEEE*, *Chinese Academic Journals (中文核心)*, and *Academic Presentations*, paired with Okabe-Ito, Paul Tol, and perceptually uniform colormaps.
3. **CJK + Latin Editable-Vector Font Engine (`scripts/font_manager_ext.py`)**: Automatically detects CJK characters, resolves available system fonts, enforces `svg.fonttype='none'`, `pdf.fonttype=42`, and `axes.unicode_minus=False` so Chinese/Greek/unit labels remain editable and never render as tofu boxes.
4. **Bidirectional Data ↔ SVG Traceability (`scripts/chart_builder.py`, `scripts/svg_editor.py`)**: Injects deterministic semantic `gid` tags into Matplotlib artists so every SVG element resolves back to `(source_file, row_index, column_name)` and every source row/column resolves forward to its exact SVG element IDs.
5. **Automated 6-Category Scientific Auditor (`scripts/chart_auditor.py`)**: Independently cross-checks `scientific_entities`, `spatial_relations`, `data_encoding`, `legend_annotations`, `editable_source`, and `export_specs` (including raw-table numerical verification and PNG `IHDR`/`pHYs` DPI parsing).
6. **Strict Output Contract Packager (`scripts/contract_packager.py`)**: Generates `provenance_manifest.json` and validates `/app/output/result.json` against the case's original `output_contract` and `case_id`.

## Directory Structure

```text
.
├── SKILL.md                              # Agent entry point (YAML frontmatter + 5-stage protocol)
├── README.md                             # Overview, dependencies, and provenance
├── LICENSE                               # MIT license
├── requirements.txt                      # Minimal dependency declaration (stdlib core + matplotlib)
├── scripts/
│   ├── env_probe.py                      # Container resource, library, CLI, and font probe
│   ├── data_profiler.py                  # Table loader, SHA-256, anomaly & gene-date detector
│   ├── font_manager_ext.py               # CJK/Latin font resolver & editable-vector rcParams
│   ├── chart_builder.py                  # Declarative multi-panel chart engine with gid tagging
│   ├── svg_editor.py                     # Editable SVG inspector, trace query, surgical editor
│   ├── chart_auditor.py                  # Automated 6-category scientific chart auditor
│   └── contract_packager.py              # Provenance manifest & output_contract result.json packager
├── styles/
│   ├── journal_presets.json              # Nature, Science, Cell, IEEE, CN-Academic, Presentation presets
│   └── color_palettes.json               # Okabe-Ito, Tol, grayscale, and sequential/diverging colormaps
├── checklists/
│   ├── six_category_audit.md             # Complete 6-category audit rubric
│   └── biological_and_source_guide.md    # Biological nomenclature, SI units, and source-data guardrails
├── schemas/
│   └── contracts_schema.json             # JSON schemas for spec, traceability, audit, and provenance
├── docs/
│   ├── METHODOLOGY.md                    # Architecture, innovations, comparison, and boundaries
│   └── TROUBLESHOOTING.md                # 7 failure modes and concrete recovery recipes
├── tests/
│   └── test_skill_suite.py               # Self-contained regression & fault-injection test suite
└── examples/                             # [Illustrative Examples Only — NOT official test outputs]
    ├── README.md
    ├── sample_expression.csv
    └── sample_chart_spec.json
```

## Dependencies & Compatibility

- **Zero-dependency core (Python 3.9+ stdlib)**: `env_probe.py`, `data_profiler.py` (CSV/TSV/JSON), `svg_editor.py`, `chart_auditor.py`, and `contract_packager.py` run with **no third-party packages required**.
- **Chart rendering**: `chart_builder.py` and `font_manager_ext.py` require `matplotlib` (≥ 3.5 recommended). Optional: `openpyxl` or `pandas` for `.xlsx` files; `cairosvg` / `rsvg-convert` / `inkscape` for re-rendering edited SVGs to PNG/PDF.
- Always run `scripts/env_probe.py` first to verify installed packages and fonts in the active container.

## Provenance & Sources of Presets/Palettes

- Journal dimension and typography presets (`styles/journal_presets.json`) are synthesized from publicly available author artwork guidelines of Nature Portfolio, AAAS *Science*, Cell Press, IEEE, and Chinese GB/T academic typography standards.
- Colorblind-safe palettes (`styles/color_palettes.json`) follow Okabe & Ito (2008), Paul Tol (2021), and Matplotlib perceptually uniform colormaps (`viridis`, `cividis`, `RdBu_r`).

## Limitations

- `chart_builder.py` covers the 11 most common scientific & biological chart types declaratively (`bar`, `grouped_bar`, `barh`, `stacked_bar`, `line`, `scatter`, `box`, `violin`, `heatmap`, `volcano`, `dotplot`). Specialized statistical/domain plots (e.g., 3D surfaces, phylogenetic trees, upset plots, complex dual-axis layouts) should be authored in a custom `/app/work/generate_chart.py` that imports `font_manager_ext.py` and `data_profiler.py` and emits the same `traceability_map.json` format.
- Run `python3 -B -m unittest discover -s tests -v` at any time to verify package compliance, schema validity, and auditor fault-injection tests.
- Automated bounding-box overlap detection catches text-to-text collisions; visual inspection of the rendered PNG preview is still recommended for subtle aesthetic balance and bracket spacing.
- If a headless container has zero CJK fonts installed, `font_manager_ext.py` reports the gap honestly rather than silently producing broken glyphs.
