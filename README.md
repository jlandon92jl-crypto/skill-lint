# skill-lint

Token-budget linter for agent skills (Claude Code / Cursor / any SKILL.md ecosystem).

Every skill you install costs tokens twice: its frontmatter description is loaded on **every session**, and its body is loaded on **every trigger**. Existing "skill optimizer" guides score this with line counts and ASCII-art heuristics. Lines are not tokens. skill-lint measures the real thing and fails your build when a skill gets fat.

## What it does

- **Real token counts** — Anthropic `count_tokens` API (exact) when `ANTHROPIC_API_KEY` is set, `tiktoken` as a close proxy, or a clearly-labeled heuristic. The active backend is printed on every run.
- **Frontmatter vs body split** — the always-loaded cost vs the on-trigger cost, reported separately with separate budgets.
- **Budgets in CI** — `.skillbudget.json` sets a default budget, a metadata budget, and per-skill overrides. `audit` exits 1 on violation.
- **Delta tracking** — commit a baseline, and every audit shows per-skill token drift.
- **Findings** — oversized embedded code blocks, decoration/box-art, huge tables, dead relative links.

## Quick start

```bash
python3 scripts/skill_lint.py analyze skills/my-skill     # one skill, full breakdown
python3 scripts/skill_lint.py audit .                     # all skills vs budgets (CI)
python3 scripts/skill_lint.py baseline .                  # snapshot for delta tracking
```

No required dependencies (pure stdlib). `pip install tiktoken` for better counts without an API key.

## CI

Copy `.github/workflows/skill-lint.yml`. PRs touching any `SKILL.md` get audited; the build fails if a skill exceeds its budget.

## Config

```json
{
  "default_budget": 1500,
  "metadata_budget": 200,
  "overrides": { "skills/big-legit-skill": 4000 }
}
```

## Install as a Claude Code plugin

```
claude plugin marketplace add jlandon92jl-crypto/skill-lint
```

MIT.
