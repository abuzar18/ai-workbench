---
name: document-builder
description: Create real Word, PDF, Excel or PowerPoint files (CV/resume, report, invoice, letter, assignment, slides) - not just text. Use for "Word file banao", "PDF", "Excel sheet", "PowerPoint", "slides", "invoice", "CV", "docx", "pptx", "xlsx".
---
# Building Office/PDF documents

## Libraries (proven, installed on demand with use_library)
- Word .docx: python-docx (headings, paragraphs, tables, images).
- Excel .xlsx: openpyxl (sheets, formulas, number formats, column widths).
- PowerPoint .pptx: python-pptx (title + bullet slides, images).
- PDF: write the content as HTML with `create_page` and tell the user to "Print -> Save as PDF", or a custom tool with reportlab.

## Method
1. Write the CONTENT first (outline, then text) in the user's language - accurate, no invented facts; gaps as [ADD: ...].
2. `use_library("<docx|excel|pptx>")`, then `create_tool` with a small function run(path, content_json) that builds the file
   (check `list_custom_tools` first - reuse "make_docx"/"make_xlsx"/"make_pptx" if they exist).
3. Save into exports/<name>.<ext>; open nothing on the user's screen.
4. Report the file path and what is inside (sections/slides/sheets).

## Style
Clear headings, 11-12 pt body, one idea per slide (max 6 bullets), tables for numbers, consistent date/currency formats.
