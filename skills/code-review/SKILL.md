---
name: code-review
description: Review, debug or fix code - find bugs, security issues and simpler designs, explain errors, write the fix and a test. Use for "code review", "bug", "error aa raha hai", "fix this code", "why is this failing", "improve my code".
---
# Code review and debugging

## Method
1. Read the code (read_file) and the exact error/traceback. Reproduce mentally: inputs -> where it breaks.
2. Root cause first, then the fix. Never only silence an error.
3. Check, in order: correctness (edge cases: empty, None, off-by-one, encoding, time zones), security (injection, secrets in code,
   path traversal, shell=True), resources (files/connections closed), performance (N+1, loops over big data), readability.
4. Up-to-date API? Use the context7 connector (mcp_context7__resolve_library_id then mcp_context7__query_docs) or research().
5. Write the fix as complete code + a small test that fails before and passes after; say how to run it.

## Report
Findings ordered by severity: [BUG]/[SECURITY]/[PERF]/[STYLE] - file:line - what - why it matters - the fix.
No speculative findings: if unsure, say what to check.
