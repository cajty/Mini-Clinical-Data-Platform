---
title: Home
aliases:
  - Mini Clinical Data Platform docs
tags:
  - project/mcdp
  - moc
date: 2026-12-27
---
 
# Mini Clinical Data Platform — Docs

Obsidian vault for project documentation. Vault root: `docs/`.

## Notes

- [[PRODUCT_REQUIREMENTS|Product requirements]] — scope, DuckDB decision, rules, architecture, API sketch.
- [[PLAN|Implementation plan]] — phase-by-phase delivery by domain pillar, with quality gate at every phase.
- [[DESIGN|Design note]] — rules, limits, query-inference handling, rejected rows, concurrency, acceptance evidence.
- [[CODE_QUALITY|Code quality report]] — pylint, radon, vulture, import-linter results and per-phase gate history.
- [[REUSE_MAP|Reuse map]] — what was reused from HK2026, what changed, and remaining follow-ups.
- [[AI_LOG|AI log]] — declare AI tools used and what was checked.
- [[QUIZ|Quiz — 100 questions]] — codebase quiz with collapsed answers.

## Quick links

- Project overview and quick start: `README.md` at repo root.
- End-to-end demo: `./scripts/demo.sh`
- Quality gate: `./scripts/quality.sh`
- Dev setup: `./scripts/setup-dev.sh`
