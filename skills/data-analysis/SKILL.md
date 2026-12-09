---
name: data-analysis
description: Analyse spreadsheets and data (CSV, Excel), find trends, totals, top items, and make charts or dashboards. Use for "analyse this data", "Excel file", "sales report", "chart banao", "kitna total", "trend".
---
# Data analysis

## Method
1. Read the data: `read_file` for CSV/text; Excel or big files -> a custom tool (`use_library("excel")` / "pandas", then
   `create_tool` with pandas) that returns a compact summary (columns, row count, first rows).
2. Say what each column means; check for empty values, duplicates, wrong types before calculating.
3. Answer the actual question with exact numbers (sums, averages, top 5, change % month over month). Show how you computed it.
4. Visual: `create_dashboard(title, blocks)` with tiles for the key numbers + a chart/table; or a chart image via matplotlib.
5. Save results: CSV/Excel via the custom tool to exports/, the summary via write_file.

## Rules
- Numbers only from the data - never estimate when you can compute.
- Round for reading (1 decimal, thousands separators) but keep exact values in the saved file.
- Mention data problems you found (missing months, outliers) instead of hiding them.
