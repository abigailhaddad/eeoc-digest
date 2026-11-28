"""Every word of the email lives in the text: section of config/eeoc.yaml: none of it is also typed into the code,
and every key there is used."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from newsletter import T as TEXT  # noqa: E402

ALL_CODE = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py"))
# digest.py and audit.py write the weekly digest and proof files in digests/, not the email; they reuse some of
# the same plain phrases on purpose.
CODE = {p: p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py") if p.name not in ("digest.py", "audit.py")}
MAPS = {"dispositions"}   # looked up by Claude's commission_decision value, not by name


def _leaves(d, path=()):
    for k, v in d.items():
        if isinstance(v, dict) and k not in MAPS:
            yield from _leaves(v, path + (k,))
        else:
            yield path + (k,), v


def _strings(v):
    return [s for x in v.values() for s in _strings(x)] if isinstance(v, dict) else [str(v)]


def test_no_text_typed_into_code():
    for key, value in _leaves(TEXT):
        for s in _strings(value):
            # a sentence: its first 40 characters anywhere; a short phrase: as a string literal (not T["key"])
            pat = re.escape(s[:40]) if len(s) >= 25 else rf"""(?<!\[)["']{re.escape(s)}["']"""
            for p, text in CODE.items():
                assert not re.search(pat, text), f"{p.name} repeats config/eeoc.yaml text.{'.'.join(key)}: {s!r}"


def test_every_text_key_is_used():
    for key, _ in _leaves(TEXT):
        assert re.search(rf"""\[["']{re.escape(key[-1])}["']\]""", ALL_CODE), key
