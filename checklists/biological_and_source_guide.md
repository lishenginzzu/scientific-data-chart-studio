# Biological Entity & Source-Data Fidelity Guide

This guide addresses scientific-domain integrity requirements—including biological sources (such as gene expression, proteomics, pathway enrichment, and clinical/experimental assays highlighted in `source_value_chart` / biological figures).

## 1. Strict Task Boundary
- **IN SCOPE**: Faithful loading of raw source tables/records, encoding data into visual primitives, applying publication typography/layout/color rules, verifying labels/units/entities/legends/significance against source files, preserving editable vector sources, and maintaining bidirectional data-to-primitive traceability.
- **OUT OF SCOPE**: Selecting or changing statistical hypothesis tests, recalculating or arguing for statistical significance validity when not requested, inventing missing experimental replicates, or designing experimental protocols/technical routes.
  - *Rule*: Plot the exact statistical quantities (mean, median, SD, SEM, p-value, FDR, log2FC) provided in the source data. If a table only contains raw replicates and the task asks for a summary chart (e.g., mean ± SD), state the exact aggregation formula in `provenance_manifest.json` and the figure caption, and overlay individual data points when `n <= 20`.

## 2. Biological Nomenclature & Formatting Rules
| Entity Type | Convention | Correct Example | Common Error to Avoid |
| --- | --- | --- | --- |
| Species / Genus | Italicized; genus capitalized, species lowercase | *Homo sapiens*, *E. coli* | Homo Sapiens, e. coli |
| Human gene symbol | ALL CAPS, italicized | *TP53*, *BRCA1*, *IL6* | tp53, Tp53 (when human) |
| Human protein | ALL CAPS, upright | TP53, BRCA1, IL-6 | *TP53* (italicized protein) |
| Mouse/Rat gene | Title case, italicized | *Trp53*, *Brca1* | *TRP53* (using human style for mouse) |
| Mouse/Rat protein | ALL CAPS, upright | TRP53, BRCA1 | Trp53 |
| Fold change | Explicit base & direction | $\log_2(\text{Fold Change})$ or `log2FC` | `FC` when values are actually log2-transformed |
| Adjusted p-value | Distinguish raw vs. adjusted | `FDR` / `q-value` / `adj. P` | Labeling `padj` as `p-value` |
| Concentration / SI units | Standard SI symbols, proper micro sign `µ` | `µM`, `ng/mL`, `mM`, `h`, `°C` | `uM` (when `µM` is supported), `hr` inconsistent with `h` |

*Source-override rule*: Always preserve the exact identifier spelling from the primary source table/paper. Never "correct" an unfamiliar biological ID by guessing; if an apparent typo exists in the source, keep the source identifier and note the observation in `uncertainties`.

*Editable-SVG italic rule*: When italicizing species or gene symbols in Matplotlib, prefer `fontstyle="italic"` on the text artist rather than mathtext `$\it{...}$`, because mathtext splits glyphs into fragmented SVG nodes whereas `fontstyle="italic"` keeps a single clean, searchable, editable `<text>` element.

## 3. Common Source-Data Pitfalls & Guardrails
1. **Excel auto-date gene corruption**: Watch for gene symbols like `MARCH1`, `SEPT1`, `DEC1` corrupted into dates (`1-Mar`, `1-Sep`) in CSV/XLSX; flag immediately in `data_profiler.py`.
2. **Wide vs. Long table confusion**: Verify whether columns represent conditions/replicates or variables before melting/aggregating. Record exact original 1-based CSV/Excel row numbers in `traceability_map.json`.
3. **Significance threshold ambiguity**: Only draw `*`, `**`, `***`, `ns` if the source data or task provides p-values/significance annotations. Always state the exact threshold legend (e.g., `* p < 0.05, ** p < 0.01, *** p < 0.001`) or print exact p-values directly.
4. **Heatmap scaling**: Clearly label whether a heatmap shows raw values, `log2(TPM + 1)`, or row-wise `Z-score`, and center diverging colormaps at `0` when plotting signed quantities (`Z-score`, `log2FC`, correlation `r`).
5. **Sample size transparency**: Display `n` per group (in x-axis labels, legend, or caption) whenever sample counts exist in the source data; never hide unequal group sizes.
