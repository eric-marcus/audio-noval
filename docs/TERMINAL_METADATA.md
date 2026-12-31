# Terminal chapter metadata

The shared source validation view recognizes an exact standalone final nonblank
`本章完` or `章完`, optionally enclosed in matching ASCII or Chinese parentheses.
Leading/trailing indentation and blank lines do not change the original source.
Quoted, open-quotation, narrative, malformed and nonterminal uses are not removed.
An apology near the closing marker remains ordinary source; location is no proof
of editorial intent. Native character/mode attribution conflicts still hold.

PRECAST and formal plans retain `nonspoken_source` records with kind
`chapter_closure`, original line, exact quote and Unicode character offsets.
The validation view masks only that range with equal-length spaces; original
bytes, source hashes and newlines remain intact. A metadata-only accepted beat
is traced in PRECAST `nonspoken_beats`, not converted to a scene or writer task.
Narrative coverage, source review, cast/voice and final approval gates remain.

Private replay: retain the accepted source unchanged. Run native PRECAST and
formal `import-plan`/`validate`/`render --dry-run` against the same source and
approvals. Verify exact metadata offsets, no spoken marker, no narrative loss,
and unchanged source bytes. Missing/stale metadata or adding the marker back to
a spoken segment must fail. Previously generated plans/packets may require
regeneration and genuine review at their new hashes; do not transplant receipts.
No provider call or production approval follows from this deterministic check.
