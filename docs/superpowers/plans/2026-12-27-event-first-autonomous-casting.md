# Implementation plan: two P0 front-end quality improvements

Base: main at 4859a79. Approved design: [event-first and autonomous casting](../specs/2026-12-27-event-first-autonomous-casting-design.md).

- [x] Event path in isolated branch: failing semantic-boundary and cross-chapter fixtures; implement evidence-backed event artifact, director integration, bounded event-aware writer context, backward-compatible validation, and targeted CLI tests.
- [x] Casting path in isolated branch: failing contradictory-candidate and reject-all fixtures; implement structured role voice fit, role-specific trials, real-audio evidence contracts and autonomous selection, approval binding, bounded retry behavior, and targeted CLI tests.
- [x] Integrate both paths against latest main; reconcile shared preproduction/CLI/schema changes; verify event and casting artifacts invalidate correctly. Document CLI usage, budgets, old-project behavior, and scope of verification.
- [x] Run the full offline unittest suite, schema checks, and git diff --check. Report any failures or untested external services honestly.
- [ ] Commit and publish a review branch and GitHub pull request for main; do not merge or begin another novel run.
