---
name: focused-regression
description: Evidence-first incremental PR review and repeated regression debugging, especially Audio-Noval chapter or writer regressions and minimal reproduction ZIPs. Use when asked to review another PR, verify a fix, package evidence, compare C69/C70/C74/C75 or other adjacent cases, or diagnose repeat failures without rereading all artifacts.
---

# Focused regression

1. Establish exact base/head SHA or artifact identity, expected behavior, affected case IDs, known failure and acceptance test. If missing, inspect metadata before asking. Treat prior review conclusions as hypotheses, not proof.
2. For an incremental PR review, use the actual base/head diff, list changed files and tests first. Reopen earlier findings only when affected; review new risks, relevant neighboring cases, and test coverage. Never claim production or external provider success from mocked tests.
3. For ZIP evidence, run `python scripts/zip_scope.py ZIP --match 'REGEX'` once per archive before reading contents. It gives a bounded manifest, counts and size; refine match patterns if truncated. Compare the same target in baseline and candidate. Avoid extracting everything and never execute archived content blindly. Read only selected files that prove/disprove the failure, then expand if evidence is insufficient.
4. Reproduce the failure with the smallest actual input, record command, SHA, observed outcome, expected outcome. Add a regression test that fails before the fix and passes after; cover adjacent affected cases and relevant wider tests when warranted. Distinguish not run / pass / fail / flaky. Stop repeating unchanged attempts; after two identical failures, inspect the new evidence and change approach.
5. For minimal handoff, package only required repro inputs, test/command, actual result and manifest with SHA and provenance; exclude secrets, irrelevant logs and duplicate artifacts. Keep full source available but do not repeatedly inject it into model context.
6. Finish with findings ordered by severity, evidence paths/lines, test commands and results, unresolved production gates, and the next action. For next review use the last verified SHA + unresolved findings + relevant artifact IDs as a brief handoff, not the complete conversation.
