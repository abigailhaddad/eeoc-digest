"""Counts for a batch of decisions, straight from the extracted fields. No model calls.

The fields are model outputs (see the dataset card), so every figure here is "according to
the extraction", and the digest says so. A decision can cite several bases, so the basis
counts don't add up to the number of decisions.
"""
from __future__ import annotations

import statistics
from collections import Counter
from datetime import date

from data import day

BASES = [("basis_disability", "disability"), ("basis_reprisal", "reprisal"), ("basis_race", "race"),
         ("basis_sex", "sex"), ("basis_age", "age")]
OUTCOMES = [("discrimination_found", "a finding of discrimination"),
            ("commission_changed_result", "the Commission changed the result under review"),
            ("complainant_got_relief", "the complainant got relief")]


def count_true(rows: list[dict], col: str) -> int:
    return sum(1 for r in rows if r.get(col) is True)


def lag_days(row: dict, listing_by_url: dict) -> int | None:
    """Days from the decision date to the folder date EEOC posted it under."""
    d, p = day(row.get("decision_date")), day(listing_by_url.get(row["url"], {}).get("posted_folder_date"))
    try:
        return (date.fromisoformat(p) - date.fromisoformat(d)).days
    except ValueError:
        return None


def summarize(rows: list[dict], all_rows: list[dict], listing_by_url: dict) -> dict:
    n, n_all = len(rows), len(all_rows)
    lags = [x for x in (lag_days(r, listing_by_url) for r in rows) if x is not None]
    return {
        "n": n,
        "n_all": n_all,
        "agencies": Counter(r.get("agency") or "(not stated)" for r in rows).most_common(6),
        "n_agencies": len({r.get("agency") or "(not stated)" for r in rows}),
        "bases": [(label, count_true(rows, col)) for col, label in BASES],
        "outcomes": [(label, count_true(rows, col), count_true(all_rows, col)) for col, label in OUTCOMES],
        "telework": count_true(rows, "theme_telework"),
        "telework_all": count_true(all_rows, "theme_telework"),
        "bases_all": [(label, count_true(all_rows, col)) for col, label in BASES],
        "lag_median": statistics.median(lags) if lags else None,
        "lag_over_year": sum(1 for x in lags if x > 365),
        "lag_known": len(lags),
    }
