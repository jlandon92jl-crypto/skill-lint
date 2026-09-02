# skill-lint

Token-budget linter for agent skills (Claude Code / Cursor / any SKILL.md ecosystem).

Every skill you install costs tokens twice: its frontmatter description is loaded on **every session**, and its body is loaded on **every trigger**. Existing "skill optimizer" guides score this with line counts and ASCII-art heuristics. Lines are not tokens. skill-lint measures the real thing and fails your build when a skill gets fat.

## What it does

- **Real token counts** — Anthropic `count_tokens` API (exact) when `ANTHROPIC_API_KEY` is set, `tiktoken` as a close proxy, or a clearly-labeled heuristic. The active backend is printed on every run.
- **Frontmatter vs body split** — the always-loaded cost vs the on-trigger cost, reported separately with separate budgets.
- **Budgets in CI** — `.skillbudget.json` sets a default budget, a metadata budget, and per-skill overrides. `audit` exits 1 on violation.
- **Delta tracking** — commit a baseline, and every audit shows per-skill token drift.
- **Findings** — oversized embedded code blocks, decoration/box-art, huge tables, dead relative links.
- **Machine-readable** — `audit --json` for dashboards and custom CI gates.

## Quick start

```bash
python3 scripts/skill_lint.py analyze skills/my-skill     # one skill, full breakdown
python3 scripts/skill_lint.py audit .                     # all skills vs budgets (CI)
python3 scripts/skill_lint.py audit . --json              # same, machine-readable
python3 scripts/skill_lint.py baseline .                  # snapshot for delta tracking
```

No required dependencies (pure stdlib). `pip install tiktoken` for better counts without an API key.

## What it looks like

Where the tokens actually go in a single skill:

```
$ skill-lint analyze skills/skill-lint
skill-lint analyze - skills/skill-lint/SKILL.md   [tokenizer: tiktoken(cl100k, proxy)]
  frontmatter :     89 tokens  (always-loaded metadata cost)
  body        :    344 tokens  (loaded on trigger)
  total       :    433 tokens over 31 lines

  sections:
        53 tok (15%)  # skill-lint
       138 tok (40%)  ## Commands
        80 tok (23%)  ## Workflow
        61 tok (17%)  ## Interpretation rules

  findings: none
```

The section percentages are the point: they tell you which part of a bloated skill to cut.

Across a whole repo, with budgets enforced:

```
$ skill-lint audit .
skill-lint audit - /repo   [tokenizer: tiktoken(cl100k, proxy)]
skill                                        meta    body  budget   dBase  status
------------------------------------------------------------------------------------
skills/deploy                                  74     512    1500     +18  OK
skills/onboarding                             243    2904    1500    +631  OVER BOTH
skills/skill-lint                              89     344    1500          OK
------------------------------------------------------------------------------------
FAIL: 1/3 skill(s) over budget (body>1500 or meta>200; see overrides in .skillbudget.json)
```

`dBase` is drift since the committed baseline — a skill quietly growing 600 tokens a release is the thing budgets are there to catch.

## CI

Copy `.github/workflows/skill-lint.yml`. PRs touching any `SKILL.md` run the test suite, then audit every skill; the build fails if one exceeds its budget.

## Config

```json
{
  "default_budget": 1500,
  "metadata_budget": 200,
  "overrides": { "skills/big-legit-skill": 4000 }
}
```

Budgets are deliberately blunt. When a skill goes over, externalize examples and templates to `references/` — externalized content costs nothing until it's actually read. Never cut trigger phrases or failure-mode warnings to hit a number.

## Install as a Claude Code plugin

```
claude plugin marketplace add jlandon92jl-crypto/skill-lint
```

## Development

```bash
pip install pytest
python -m pytest -q
```

Tested against Python 3.9, 3.12 and 3.13. The suite forces the heuristic backend so results don't depend on whether `tiktoken` or an API key is present.

MIT.
