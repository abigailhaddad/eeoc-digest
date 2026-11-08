"""Which decisions get read in full: a fixed rule on the extracted fields, not the model's taste.

Score: 3 for a finding of discrimination, 2 for the Commission changing the result under
review, 1 for relief to the complainant. Highest score first, then most recent decision date,
then URL, so the same batch always gives the same picks. Decisions scoring 0 are never picked.
The cap is what keeps a 600-decision week affordable.
"""
from __future__ import annotations

from data import day

WEIGHTS = (("discrimination_found", 3), ("commission_changed_result", 2), ("complainant_got_relief", 1))
RULE = ("a finding of discrimination (3 points), the Commission changing the result under review (2) "
        "and relief to the complainant (1), highest total first")


def score(row: dict) -> int:
    return sum(w for col, w in WEIGHTS if row.get(col) is True)


def pick(rows: list[dict], k: int) -> tuple[list[dict], int]:
    """(the top k scoring decisions, how many scored above zero in all). One row per file hash."""
    seen, unique = set(), []
    for r in rows:
        key = r.get("sha256") or r["url"]   # rows with no hash must not collapse into one
        if key not in seen:
            seen.add(key)
            unique.append(r)
    scored = [r for r in unique if score(r) > 0]
    scored.sort(key=lambda r: (-score(r), _neg(day(r.get("decision_date"))), r["url"]))
    return scored[:k], len(scored)


def _neg(iso: str) -> tuple:
    """Sort key putting later ISO dates first and blank dates last."""
    return (0, tuple(-ord(c) for c in iso)) if iso else (1, ())
