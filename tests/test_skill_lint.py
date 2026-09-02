"""Tests for skill-lint.

Run: python -m pytest -q

Every test forces the heuristic tokenizer so results are deterministic and
independent of whether tiktoken or ANTHROPIC_API_KEY happen to be present.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import skill_lint as sl  # noqa: E402


@pytest.fixture
def tok():
    return sl.Tokenizer(force="heuristic")


class Args:
    """Stand-in for the argparse namespace the cmd_* functions receive."""

    def __init__(self, path=None, verbose=False, json=False, files=None):
        self.path = str(path) if path is not None else None
        self.verbose = verbose
        self.json = json
        self.files = files or []


def make_skill(root, name="s", body="short body", description="d"):
    d = root / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        "---\nname: %s\ndescription: %s\n---\n%s" % (name, description, body),
        encoding="utf-8",
    )
    return d


# --------------------------------------------------------------------------
# frontmatter
# --------------------------------------------------------------------------

def test_split_frontmatter_extracts_leading_block():
    fm, body = sl.split_frontmatter("---\nname: x\n---\nBody here\n")
    assert fm == "name: x"
    assert body == "Body here\n"


def test_split_frontmatter_absent_returns_whole_body():
    fm, body = sl.split_frontmatter("# Title\ntext")
    assert fm == ""
    assert body == "# Title\ntext"


def test_split_frontmatter_only_matches_at_start():
    text = "intro\n---\nname: x\n---\n"
    fm, body = sl.split_frontmatter(text)
    assert fm == ""
    assert body == text


# --------------------------------------------------------------------------
# section splitting
# --------------------------------------------------------------------------

def test_sections_splits_on_headings():
    heads = [h for h, _ in sl.sections("intro\n# One\naaa\n## Two\nbbb\n")]
    assert heads == ["(preamble)", "# One", "## Two"]


def test_sections_ignores_headings_inside_code_fences():
    body = "# Real\ntext\n```bash\n# not a heading\n```\nmore\n"
    assert [h for h, _ in sl.sections(body)] == ["# Real"]


def test_sections_without_headings_is_all_preamble():
    assert [h for h, _ in sl.sections("just text")] == ["(preamble)"]


def test_sections_of_empty_body_is_empty():
    assert sl.sections("   \n  ") == []


# --------------------------------------------------------------------------
# findings
# --------------------------------------------------------------------------

def test_findings_flags_ascii_art(tmp_path):
    body = "\n".join("| box |".replace("|", "│") for _ in range(9))
    assert any("ASCII/box art" in f for f in sl.findings_for(body, tmp_path))


def test_findings_allows_a_little_box_drawing(tmp_path):
    body = "\n".join("│ box │" for _ in range(3))
    assert not any("ASCII/box art" in f for f in sl.findings_for(body, tmp_path))


def test_findings_flags_large_code_block(tmp_path):
    inner = "\n".join("line %d" % i for i in range(30))
    body = "```python\n%s\n```\n" % inner
    assert any("embedded code block" in f for f in sl.findings_for(body, tmp_path))


def test_findings_allows_short_code_block(tmp_path):
    body = "```python\na = 1\nb = 2\n```\n"
    assert not any("embedded code block" in f for f in sl.findings_for(body, tmp_path))


def test_findings_flags_large_table(tmp_path):
    body = "\n".join("| a | b |" for _ in range(14)) + "\n"
    assert any("table with" in f for f in sl.findings_for(body, tmp_path))


def test_findings_flags_dead_relative_link(tmp_path):
    body = "see [ref](references/missing.md)\n"
    assert any("dead relative link" in f for f in sl.findings_for(body, tmp_path))


def test_findings_accepts_existing_relative_link(tmp_path):
    (tmp_path / "references").mkdir()
    (tmp_path / "references" / "there.md").write_text("x", encoding="utf-8")
    body = "see [ref](references/there.md)\n"
    assert not any("dead relative link" in f for f in sl.findings_for(body, tmp_path))


def test_findings_ignores_external_and_anchor_links(tmp_path):
    body = "[a](https://example.com/x) [b](#anchor) [c](mailto:me@example.com)\n"
    assert not any("dead relative link" in f for f in sl.findings_for(body, tmp_path))


# --------------------------------------------------------------------------
# config and budgets
# --------------------------------------------------------------------------

BASE_CFG = {"default_budget": 1500, "metadata_budget": 200, "overrides": {}}


def test_budget_falls_back_to_default():
    assert sl.budget_for(BASE_CFG, "skills/a") == 1500


def test_budget_override_matches_by_prefix():
    cfg = dict(BASE_CFG, overrides={"skills/big/": 4000})
    assert sl.budget_for(cfg, "skills/big") == 4000


def test_budget_override_matches_windows_separators():
    cfg = dict(BASE_CFG, overrides={"skills/big": 4000})
    assert sl.budget_for(cfg, "skills\\big") == 4000


def test_budget_override_does_not_match_unrelated_skill():
    cfg = dict(BASE_CFG, overrides={"skills/big": 4000})
    assert sl.budget_for(cfg, "skills/small") == 1500


def test_load_config_returns_defaults_when_absent(tmp_path):
    cfg = sl.load_config(tmp_path)
    assert cfg["default_budget"] == sl.DEFAULT_BODY_BUDGET
    assert cfg["metadata_budget"] == sl.DEFAULT_META_BUDGET


def test_load_config_reads_overrides(tmp_path):
    (tmp_path / sl.CONFIG_NAME).write_text(
        json.dumps({"default_budget": 42}), encoding="utf-8")
    assert sl.load_config(tmp_path)["default_budget"] == 42


def test_load_config_rejects_invalid_json(tmp_path):
    (tmp_path / sl.CONFIG_NAME).write_text("{nope", encoding="utf-8")
    with pytest.raises(SystemExit):
        sl.load_config(tmp_path)


# --------------------------------------------------------------------------
# tokenizer
# --------------------------------------------------------------------------

def test_heuristic_backend_is_selectable(tok):
    assert tok.method == "heuristic"


def test_empty_text_costs_nothing(tok):
    assert tok.count("") == 0
    assert tok.count("   \n  ") == 0


def test_counts_grow_with_length(tok):
    assert tok.count("word " * 100) > tok.count("word " * 10) > 0


def test_unicode_is_counted_by_utf8_weight(tok):
    assert tok.count("中文字") >= tok.count("abc")


# --------------------------------------------------------------------------
# discovery and measurement
# --------------------------------------------------------------------------

def test_find_skills_skips_dot_directories(tmp_path):
    make_skill(tmp_path, "a")
    hidden = tmp_path / ".hidden"
    hidden.mkdir()
    (hidden / "SKILL.md").write_text("---\nname: h\n---\nbody", encoding="utf-8")
    found = sl.find_skills(tmp_path)
    assert [p.parent.name for p in found] == ["a"]


def test_measure_separates_metadata_from_body(tmp_path, tok):
    d = make_skill(tmp_path, "a", body="body text " * 50)
    m = sl.measure(d / "SKILL.md", tok)
    assert m["meta_tokens"] > 0
    assert m["body_tokens"] > m["meta_tokens"]
    assert m["lines"] > 1


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def test_audit_passes_when_within_budget(tmp_path, tok, capsys):
    make_skill(tmp_path, "a")
    assert sl.cmd_audit(Args(tmp_path), tok) == 0
    assert "PASS" in capsys.readouterr().out


def test_audit_fails_and_exits_nonzero_when_over_budget(tmp_path, tok, capsys):
    make_skill(tmp_path, "a", body="word " * 500)
    (tmp_path / sl.CONFIG_NAME).write_text(
        json.dumps({"default_budget": 10}), encoding="utf-8")
    assert sl.cmd_audit(Args(tmp_path), tok) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "OVER BODY" in out


def test_audit_flags_oversized_frontmatter(tmp_path, tok, capsys):
    make_skill(tmp_path, "a", description="d " * 500)
    (tmp_path / sl.CONFIG_NAME).write_text(
        json.dumps({"metadata_budget": 5}), encoding="utf-8")
    assert sl.cmd_audit(Args(tmp_path), tok) == 1
    assert "OVER META" in capsys.readouterr().out


def test_audit_exits_when_no_skills_found(tmp_path, tok):
    with pytest.raises(SystemExit):
        sl.cmd_audit(Args(tmp_path), tok)


def test_audit_json_output_is_parseable(tmp_path, tok, capsys):
    make_skill(tmp_path, "a")
    assert sl.cmd_audit(Args(tmp_path, json=True), tok) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["failures"] == 0
    assert data["skills"][0]["skill"] == "skills/a"
    assert data["skills"][0]["status"] == "OK"


def test_baseline_then_audit_reports_delta(tmp_path, tok, capsys):
    make_skill(tmp_path, "a", body="short")
    assert sl.cmd_baseline(Args(tmp_path), tok) == 0
    capsys.readouterr()

    make_skill(tmp_path, "a", body="much longer body " * 40)
    assert sl.cmd_audit(Args(tmp_path, json=True), tok) == 0
    assert json.loads(capsys.readouterr().out)["skills"][0]["delta"] > 0


def test_analyze_reports_sections_and_findings(tmp_path, tok, capsys):
    d = make_skill(tmp_path, "a", body="# Head\nbody text\n")
    assert sl.cmd_analyze(Args(d), tok) == 0
    out = capsys.readouterr().out
    assert "frontmatter" in out and "# Head" in out


def test_analyze_exits_when_skill_missing(tmp_path, tok):
    with pytest.raises(SystemExit):
        sl.cmd_analyze(Args(tmp_path / "nope"), tok)


def test_count_reports_each_file(tmp_path, tok, capsys):
    p = tmp_path / "a.md"
    p.write_text("hello world", encoding="utf-8")
    assert sl.cmd_count(Args(files=[str(p)]), tok) == 0
    assert "a.md" in capsys.readouterr().out
