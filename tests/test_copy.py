"""Every word of the email lives in the text: section of config/eeoc.yaml (the footer line is topic-mail's): none of
it is also typed into the code, and every key there is used."""
import sys
from pathlib import Path

from topic_mail import checks

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from newsletter import T as TEXT  # noqa: E402

ALL_CODE = sorted((ROOT / "src").rglob("*.py"))
# digest.py and audit.py write the weekly digest and proof files in digests/, not the email; they reuse some of
# the same plain phrases on purpose.
CODE = [p for p in ALL_CODE if p.name not in ("digest.py", "audit.py")]


def test_no_text_typed_into_code():
    assert not checks.text_in_code_problems(TEXT, CODE, whole_under=25)


def test_every_text_key_is_used():
    # dispositions, field_labels: looked up by Claude's commission_decision value / extracted-field name
    assert not checks.unused_text_keys(TEXT, ALL_CODE, skip=("dispositions", "field_labels"))
