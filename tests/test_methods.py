"""methods/eeoc.md, shown at data-stories.abigailhaddad.com/eeoc/#how: one sentence, then one linked bullet per
step, and nothing that drifts from the code (a model id, a dollar amount, a number, a rule string or prompt line)."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "methods" / "eeoc.md"


def _rule_literals() -> set[str]:
    out = set()
    for f in ["pick.py", "newsletter.py", "stats.py", "verify.py", "audit.py", "read.py", "digest.py"]:
        for m in re.findall(r'r?"([^"\n]{8,})"', (ROOT / "src" / f).read_text(encoding="utf-8")):
            out |= {m} | {part.strip("^$()?: \\b") for part in m.split("|")}
    cfg = yaml.safe_load((ROOT / "config" / "eeoc.yaml").read_text(encoding="utf-8"))
    out |= {line.strip() for p in cfg["prompts"].values() for line in p.splitlines()}
    return {x for x in out if len(x) >= 10 and re.search(r"[\s\\(\[|?*+]", x)}


def test_page_hard_codes_nothing_that_drifts():
    md = PAGE.read_text(encoding="utf-8")
    prose = re.sub(r"\]\([^)]*\)", "]", md)
    assert "claude-" not in md.lower()
    assert not re.search(r"\$\s?\d", prose)
    assert not re.search(r"\d", prose), "a number belongs in the linked file, not the page"
    shown_in_email = {"unusual this week"}   # a section heading readers see, not a rule
    hits = [x for x in _rule_literals() if x.lower() in prose.lower() and x.lower() not in shown_in_email]
    assert not hits, hits


def test_page_shape_and_links():
    first, rest = PAGE.read_text(encoding="utf-8").split("\n\n", 1)
    assert "\n" not in first
    for b in rest.strip().splitlines():
        assert b.startswith("- ") and ("](https://" in b or b.startswith("- Caveat: ")), b   # a caveat needs no link
    assert sum(b.startswith("- Caveat: ") for b in rest.splitlines()) <= 2
    for f in re.findall(r"blob/main/(\S+?)\)", rest):
        assert (ROOT / f).exists(), f


def test_config_loads_into_the_code():
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    import read
    cfg = yaml.safe_load((ROOT / "config" / "eeoc.yaml").read_text(encoding="utf-8"))
    assert read.SYSTEM == cfg["prompts"]["system"] and read.INSTRUCTIONS == cfg["prompts"]["instructions"]
    assert cfg["model"] in read.PRICES   # digest.py prices the batch by model
