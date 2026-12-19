---
name: functional-analysis-with-docs
description: Retrace grounded in user-supplied documents, reconciled against source code. Use when the user wants functional analysis that also uses specs, flows, manuals, tickets, or existing docs.
disable-model-invocation: true
---

Call the Skill tool for `retrace` and run it with the supplied documents as explicit sources.

Pass through scope, target project path and output directory. Follow `retrace` and `../retrace/references/with-docs.md` for claim extraction, comparison statuses and reconciliation.

If no document source was named, ask which files, folders or URLs to use before starting. If the Skill tool cannot load `retrace`, read `../retrace/SKILL.md` relative to this skill and follow it as the base skill, adding the supplied documents as explicit sources.
