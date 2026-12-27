# Event-first direction and autonomous casting (P0)

## Intent and scope

The current whole-book outline splits chapters by changes in tension, emotion and payoff. This can obscure distinct events with identical emotional tone, as well as split an event that spans chapters. Existing casting recommends candidates based on description overlap and allows final approval without a bound audition receipt. Both problems were reproduced with offline fixtures. The objective is to improve creative decisions without making human participation a prerequisite or forcing a particular inference provider.

## Decisions

- Use chronological, source-linked **events** as the primary narrative representation, with named event, cause, participants, actions, discovery, outcome and links to subsequent events. Allow cross-chapter events and multiple events per chapter. Keep the full event artifact independently and a bounded <=10,000-character director briefing. Emotional/character/knowledge/performance data remains useful as subordinate information; it does not determine event boundaries. Validate evidence and chronology, distinguish uncertain causation and publication order from story chronology, keep writer context bounded and spoiler-aware.
- Build on existing preproduction, casting, model-routing, approval and execution budgets rather than introducing a separate provider-specific pipeline. Preserve legacy data compatibility and explicit human review paths; never advertise a legacy emotion outline as event-first without a verified event artifact.
- For each role, define source-supported voice traits, separating mandatory constraints, desired timbre/character traits and unknowns. Select multiple character-specific audition lines across contexts, emotions and distinctive voice requirements (including independently tailored narrator tests). Keep source fidelity and use controlled oral rendering rather than adding plot lines.
- Candidate screening should reject explicit contradictions before ranking; unknown metadata is not a match. Use the same actual trial material for each candidate. Audio judgment must cite actual audition intervals and record role fit, required trait satisfaction, naturalness, stability, and distinctness. Core roles and important supporting roles warrant richer auditions; other roles can use smaller budgets. No candidate must be picked when all fail; bounded retries or expansions should be explicit and metered. Never present an unresolved role as an approved voice.
- Make autonomous decisions the default for the new route, with optional human override, and bind automatic casting approval to evidence, profile, trials, selected IDs and current book/outline hashes. Keep manual compatibility explicit. Do not weaken technical/artistic delivery gates or claim AI judgment proves artistic excellence.

## Approaches considered

1. Tune the old tension segmentation and metadata-first ranking. Rejected: both fail the underlying counterexamples.
2. Replace the entire workflow with a new independent agent stack. Rejected: discards existing source, budget, version and recovery controls.
3. Extend current data contracts and CLI paths with evidence-backed event analysis and audition-based autonomous decision receipts. Chosen: preserves existing safety and production integration while addressing both quality bottlenecks.

## Non-goals

No real model or Fish calls for development, no newly rendered novel, no paid fallback, no private novel text or output in a public repository, no automatic merge to main. The owner reviews the separate PR before another production run.
