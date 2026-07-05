---
name: skill-lint
description: Token-budget linter for agent skills. Use when the user wants to measure, audit, or reduce the token cost of SKILL.md files, enforce token budgets in CI, ask "how many tokens does my skill cost", find bloated skills in a repo, or track skill size over time. Triggers - skill lint, token budget, audit my skills, skill too big, measure skill tokens.
---

# skill-lint

Measures real token costs of SKILL.md files and enforces budgets. Line counts lie; this uses actual tokenizers (Anthropic count-tokens API when ANTHROPIC_API_KEY is set, tiktoken as proxy, labeled heuristic as last resort).

## Commands

Run from repo root (script lives at `scripts/skill_lint.py` in this plugin):

- `python3 scripts/skill_lint.py analyze <skill-dir>` — frontmatter vs body tokens, per-section breakdown, findings (oversized code blocks, ASCII art, big tables, dead relative links)
- `python3 scripts/skill_lint.py audit <repo>` — every skill vs budget; exit 1 on violation (CI-safe)
- `python3 scripts/skill_lint.py baseline <repo>` — snapshot counts; audits then show per-skill deltas
- `python3 scripts/skill_lint.py count <files...>` — raw counts

## Workflow

1. `baseline` once, commit `.skill-lint-baseline.json`.
2. Add `.skillbudget.json` (default_budget, metadata_budget, per-skill overrides).
3. Run `audit` in CI — the build fails when a skill exceeds its budget.
4. When over budget: externalize examples/templates to `references/`, cut decoration, keep triggers and sharp edges.

## Interpretation rules

- Frontmatter tokens are paid on EVERY session (metadata is always loaded). Keep description dense but under metadata_budget.
- Body tokens are paid per trigger. Externalized content is free until actually read.
- Never cut trigger phrases or failure-mode warnings to hit a budget — cut examples and decoration first.
