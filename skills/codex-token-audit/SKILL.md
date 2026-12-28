---
name: codex-token-audit
description: Audit Codex JSONL usage exports or rollout token_count events, identify duplicate snapshots and high-context calls, calculate input/cache/output metrics and compare matched runs. Use for Token anxiety, usage spikes, context bloat, performance/cost reports, and before/after optimization.
---

# Audit token usage

1. Locate authorized logs. Check coverage in the user's timezone; never represent a partial export as account-wide totals. Keep raw logs local; never print the entire file or secrets.
2. Run `python scripts/audit.py LOG.jsonl --tz Asia/Shanghai` (paths relative to this skill). For multiple files run separately, and do not aggregate overlapping exports. Optional `--start YYYY-MM-DD --end YYYY-MM-DD` includes both dates.
3. Use cumulative totals to detect duplicate snapshots, verify per-event deltas and flag gaps/resets. Report logical input, cached input (a subset), uncached input, output, median, high-context concentration and periods. Do not convert the metrics to billing or allowance without verified pricing/usage semantics.
4. Task boundaries are only inferred from task_complete; missing events or long gaps make attribution uncertain. Token snapshots alone do not identify prompts or tool actions. For concrete attribution, inspect only relevant timestamp ranges from authorized raw session events; distinguish observed patterns from hypotheses.
5. Optimize by replacing full log ingestion with the summary; narrow file selection, avoid full repeated reviews, use new threads only with a compact verified handoff when stale context dominates. Preserve tests and evidence.
6. For validation run the same script on paired comparable exports, same model/task/commit where possible. Compare uncached input, total input, output, calls, elapsed time, pass/fail criteria and coverage. Report output-byte savings separately from actual token savings. Never claim an A/B trial from hypothetical estimates.
