#!/usr/bin/env python3
"""skill-lint: token-budget linter for agent skills (SKILL.md files).

Real token counts, not line counts. Three counting backends, best available wins:
  1. Anthropic count-tokens API   (exact; needs ANTHROPIC_API_KEY, uses stdlib urllib)
  2. tiktoken                     (close BPE proxy; pip install tiktoken)
  3. heuristic                    (bytes/3.6; labeled as an estimate)

Commands:
  analyze <skill-dir-or-SKILL.md>   per-skill breakdown + findings
  audit   <repo-root>               all skills vs budgets; exit 1 on violation (CI)
  baseline <repo-root>              save current counts to .skill-lint-baseline.json
  count   <file...>                 raw token counts for arbitrary files

Config (.skillbudget.json at repo root, all keys optional):
  {
    "default_budget": 1500,
    "metadata_budget": 200,
    "overrides": { "skills/big-skill": 4000 }
  }

Zero required dependencies. MIT.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

CONFIG_NAME = ".skillbudget.json"
BASELINE_NAME = ".skill-lint-baseline.json"
DEFAULT_BODY_BUDGET = 1500
DEFAULT_META_BUDGET = 200
ASCII_ART_CHARS = "┌┐└┘├┤│─╭╮╰╯═║╔╗╚╝▀▄█░▒▓"
ANTHROPIC_MODEL = os.environ.get("SKILL_LINT_MODEL", "claude-sonnet-5")


class Tokenizer:
    """Best-available token counter. `method` says which backend is active."""

    def __init__(self, force=None):
        self.method = "heuristic"
        self._enc = None
        self._api_key = None
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if force in (None, "api") and api_key:
            self.method = "anthropic-api"
            self._api_key = api_key
            return
        if force in (None, "tiktoken"):
            try:
                import tiktoken  # type: ignore
                self._enc = tiktoken.get_encoding("cl100k_base")
                self.method = "tiktoken(cl100k, proxy)"
                return
            except Exception:
                pass
        if force == "api" and not api_key:
            sys.exit("--tokenizer api requires ANTHROPIC_API_KEY")
        if force == "tiktoken" and self._enc is None:
            sys.exit("--tokenizer tiktoken requires `pip install tiktoken`")

    def count(self, text):
        if not text.strip():
            return 0
        if self.method == "anthropic-api":
            return self._count_api(text)
        if self._enc is not None:
            return len(self._enc.encode(text))
        # Heuristic: English/markdown prose averages ~3.6 bytes per token.
        return max(1, round(len(text.encode("utf-8")) / 3.6))

    def _count_api(self, text):
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages/count_tokens",
            data=json.dumps(
                {
                    "model": ANTHROPIC_MODEL,
                    "messages": [{"role": "user", "content": text}],
                }
            ).encode(),
            headers={
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)["input_tokens"]
        except Exception as e:  # fall back rather than fail CI on a network blip
            print("[skill-lint] count-tokens API failed (%s); using heuristic" % e, file=sys.stderr)
            self.method = "heuristic (api fallback)"
            self._enc = None
            return self.count(text)


def split_frontmatter(text):
    """Return (frontmatter, body). Frontmatter = leading --- ... --- block."""
    m = re.match(r"\A---\s*\n(.*?)\n---\s*\n?", text, re.DOTALL)
    if m:
        return m.group(1), text[m.end():]
    return "", text


def sections(body):
    """Split body into (heading, content) chunks on # / ## headings.

    Headings inside fenced code blocks are masked so bash comments
    don't get counted as sections (tokens still counted in full)."""
    masked = re.sub(r"```.*?```", lambda m: "\x00" * len(m.group(0)), body, flags=re.DOTALL)
    bounds = [(m.start(), m.end()) for m in re.finditer(r"^#{1,2} .*$", masked, re.MULTILINE)]
    if not bounds:
        return [("(preamble)", body)] if body.strip() else []
    out = []
    if body[:bounds[0][0]].strip():
        out.append(("(preamble)", body[:bounds[0][0]]))
    for i, (s, e) in enumerate(bounds):
        nxt = bounds[i + 1][0] if i + 1 < len(bounds) else len(body)
        out.append((body[s:e].strip(), body[e:nxt]))
    return out


def find_skills(root):
    return sorted(
        p for p in root.rglob("SKILL.md")
        if not any(seg.startswith(".") for seg in p.relative_to(root).parts)
    )


def findings_for(body, skill_dir):
    out = []
    ascii_lines = sum(1 for ln in body.splitlines() if any(c in ASCII_ART_CHARS for c in ln))
    if ascii_lines > 8:
        out.append("%d lines of ASCII/box art - replace with one-line summaries" % ascii_lines)

    for m in re.finditer(r"```.*?\n(.*?)```", body, re.DOTALL):
        n = m.group(1).count("\n")
        if n > 25:
            first = m.group(1).strip().splitlines()[0][:50] if m.group(1).strip() else ""
            out.append("embedded code block of %d lines ('%s...') - externalize to references/" % (n, first))

    for t in re.findall(r"(?:^\|.*\|\s*$\n?){6,}", body, re.MULTILINE):
        rows = t.count("\n")
        if rows > 12:
            out.append("table with %d rows - externalize, keep a 2-3 row excerpt" % rows)

    for m in re.finditer(r"\[[^\]]*\]\((?!https?://|#|mailto:)([^)]+)\)", body):
        target = m.group(1).split("#")[0].strip()
        if target and not (skill_dir / target).exists():
            out.append("dead relative link: %s" % m.group(1))
    return out


def load_config(root):
    cfg_path = root / CONFIG_NAME
    cfg = {"default_budget": DEFAULT_BODY_BUDGET, "metadata_budget": DEFAULT_META_BUDGET, "overrides": {}}
    if cfg_path.exists():
        try:
            cfg.update(json.loads(cfg_path.read_text(encoding="utf-8")))
        except json.JSONDecodeError as e:
            sys.exit("invalid %s: %s" % (CONFIG_NAME, e))
    return cfg


def budget_for(cfg, rel):
    for key, val in cfg.get("overrides", {}).items():
        if rel.replace("\\", "/").startswith(key.rstrip("/")):
            return int(val)
    return int(cfg["default_budget"])


def measure(path, tok):
    text = path.read_text(encoding="utf-8", errors="replace")
    fm, body = split_frontmatter(text)
    return {
        "path": str(path),
        "meta_tokens": tok.count(fm),
        "body_tokens": tok.count(body),
        "lines": text.count("\n") + 1,
        "_fm": fm,
        "_body": body,
    }


def cmd_analyze(args, tok):
    p = Path(args.path)
    skill_md = p if p.is_file() else p / "SKILL.md"
    if not skill_md.exists():
        sys.exit("no SKILL.md at %s" % p)
    m = measure(skill_md, tok)
    total = m["meta_tokens"] + m["body_tokens"]

    print("skill-lint analyze - %s   [tokenizer: %s]" % (skill_md, tok.method))
    print("  frontmatter : %6d tokens  (always-loaded metadata cost)" % m["meta_tokens"])
    print("  body        : %6d tokens  (loaded on trigger)" % m["body_tokens"])
    print("  total       : %6d tokens over %d lines" % (total, m["lines"]))
    print("\n  sections:")
    for head, content in sections(m["_body"]):
        c = tok.count(content)
        share = (100 * c // m["body_tokens"]) if m["body_tokens"] else 0
        print("    %6d tok (%2d%%)  %s" % (c, share, head[:70]))
    f = findings_for(m["_body"], skill_md.parent)
    print("\n  findings (%d):" % len(f) if f else "\n  findings: none")
    for x in f:
        print("    - %s" % x)
    return 0


def cmd_audit(args, tok):
    root = Path(args.path).resolve()
    cfg = load_config(root)
    skills = find_skills(root)
    if not skills:
        sys.exit("no SKILL.md files under %s" % root)

    baseline = {}
    bp = root / BASELINE_NAME
    if bp.exists():
        baseline = json.loads(bp.read_text(encoding="utf-8")).get("skills", {})

    rows = []
    failures = 0
    for s in skills:
        rel = str(s.parent.relative_to(root)).replace("\\", "/")
        m = measure(s, tok)
        b = budget_for(cfg, rel)
        over_body = m["body_tokens"] > b
        over_meta = m["meta_tokens"] > int(cfg["metadata_budget"])
        status = "OK"
        if over_body or over_meta:
            failures += 1
            if over_body and over_meta:
                status = "OVER BOTH"
            else:
                status = "OVER BODY" if over_body else "OVER META"
        rows.append({
            "skill": rel,
            "meta_tokens": m["meta_tokens"],
            "body_tokens": m["body_tokens"],
            "budget": b,
            "delta": m["body_tokens"] - baseline[rel]["body_tokens"] if rel in baseline else None,
            "status": status,
            "findings": findings_for(m["_body"], s.parent),
        })

    if getattr(args, "json", False):
        json.dump({"tokenizer": tok.method, "root": str(root),
                   "failures": failures, "skills": rows}, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 1 if failures else 0

    print("skill-lint audit - %s   [tokenizer: %s]" % (root, tok.method))
    print("%-42s %6s %7s %7s %7s  status" % ("skill", "meta", "body", "budget", "dBase"))
    print("-" * 84)
    for r in rows:
        delta = "%+d" % r["delta"] if r["delta"] is not None else ""
        print("%-42s %6d %7d %7d %7s  %s"
              % (r["skill"], r["meta_tokens"], r["body_tokens"], r["budget"], delta, r["status"]))
        if getattr(args, "verbose", False):
            for x in r["findings"]:
                print("    - %s" % x)
    print("-" * 84)
    if failures:
        print("FAIL: %d/%d skill(s) over budget (body>%s or meta>%s; see overrides in %s)"
              % (failures, len(skills), cfg["default_budget"], cfg["metadata_budget"], CONFIG_NAME))
        return 1
    print("PASS: %d skill(s) within budget" % len(skills))
    return 0


def cmd_baseline(args, tok):
    root = Path(args.path).resolve()
    data = {"tokenizer": tok.method, "skills": {}}
    for s in find_skills(root):
        rel = str(s.parent.relative_to(root)).replace("\\", "/")
        m = measure(s, tok)
        data["skills"][rel] = {"meta_tokens": m["meta_tokens"], "body_tokens": m["body_tokens"]}
    out = root / BASELINE_NAME
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("baseline written: %s (%d skills, tokenizer: %s)" % (out, len(data["skills"]), tok.method))
    return 0


def cmd_count(args, tok):
    for f in args.files:
        p = Path(f)
        print("%8d  %s" % (tok.count(p.read_text(encoding="utf-8", errors="replace")), p))
    print("[tokenizer: %s]" % tok.method)
    return 0


def main():
    ap = argparse.ArgumentParser(prog="skill-lint", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tokenizer", choices=["api", "tiktoken", "heuristic"],
                    help="force a counting backend (default: best available)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="per-skill token breakdown + findings")
    a.add_argument("path")
    u = sub.add_parser("audit", help="all skills vs budgets; exit 1 on violation")
    u.add_argument("path")
    u.add_argument("-v", "--verbose", action="store_true", help="show findings per skill")
    u.add_argument("--json", action="store_true", help="machine-readable output for CI")
    b = sub.add_parser("baseline", help="save current counts for delta tracking")
    b.add_argument("path")
    c = sub.add_parser("count", help="raw token counts for files")
    c.add_argument("files", nargs="+")

    args = ap.parse_args()
    tok = Tokenizer(force=args.tokenizer)
    return {"analyze": cmd_analyze, "audit": cmd_audit,
            "baseline": cmd_baseline, "count": cmd_count}[args.cmd](args, tok)


if __name__ == "__main__":
    sys.exit(main())
