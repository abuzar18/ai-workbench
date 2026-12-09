---
name: web-research-report
description: Research a topic on the web and write a sourced report or summary with citations - market research, how-to, news, comparisons, "find out about". Use for "research karo", "report banao", "latest on", "find information about", "summary with sources".
---
# Sourced web research

## Method
1. `kb_search` first (maybe known already).
2. `research(question)` - one call, several engines, reads the pages. Add `queries=[...]` for other angles
   (an exact phrase, the official site, a local-language phrasing).
3. Specific page not covered -> `fetch_url`; a whole docs/site section -> `crawl_site(url, query)`;
   tables/lists of items -> `extract_data(url, fields, many=true, save_csv=...)`.
4. Cross-check every number that matters in 2 sources. Prefer official/primary sources, recent dates.

## Report shape
- Answer first (2-4 lines), then findings with [n] citations, then "Not found / uncertain", then Sources (numbered URLs + dates).
- Separate what sources say from your own inference ("my read: ...").
- Long report -> `write_file("exports/<topic>_report.md")`; numbers/trends -> `create_dashboard`.
- When asked to learn a topic, finish with `kb_add` (key facts + caveats + URLs).

## Never
Invent sources, quotes, prices or dates. "Not found" is an acceptable answer for a single fact.
