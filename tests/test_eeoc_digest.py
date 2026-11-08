import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import audit  # noqa: E402
import data  # noqa: E402
import digest  # noqa: E402
import pick  # noqa: E402
import stats  # noqa: E402


def row(n, found=False, changed=False, relief=False, date="2026-10-01", **kw):
    return {"url": f"https://x/{n}.pdf", "sha256": f"h{n}", "file_name": f"{n}.pdf", "agency": kw.pop("agency", "USPS"),
            "decision_date": date, "discrimination_found": found, "commission_changed_result": changed,
            "complainant_got_relief": relief, "theme_telework": False, "numbers": str(n), **kw}


# ---- picks ---------------------------------------------------------------

def test_pick_scores_orders_and_caps():
    rows = [row(1), row(2, relief=True), row(3, found=True), row(4, changed=True, relief=True)]
    picks, n_scoring = pick.pick(rows, 2)
    assert [p["file_name"] for p in picks] == ["3.pdf", "4.pdf"]   # both score 3; the tie goes to the lower URL
    assert n_scoring == 3                                         # row 1 scores zero and is never picked


def test_pick_ties_go_to_the_later_decision_then_url_and_blank_dates_last():
    rows = [row(1, found=True, date="2026-09-01"), row(2, found=True, date="2026-10-01"),
            row(3, found=True, date=None), row(4, found=True, date="2026-10-01")]
    picks, _ = pick.pick(rows, 4)
    assert [p["file_name"] for p in picks] == ["2.pdf", "4.pdf", "1.pdf", "3.pdf"]


def test_pick_is_deterministic_and_one_row_per_file_hash():
    rows = [row(1, found=True), {**row(2, found=True), "sha256": "h1"}]   # same file posted twice
    assert len(pick.pick(rows, 8)[0]) == 1
    a = pick.pick([row(i, found=i % 2 == 0) for i in range(9)], 3)[0]
    b = pick.pick([row(i, found=i % 2 == 0) for i in reversed(range(9))], 3)[0]
    assert a == b


# ---- counts --------------------------------------------------------------

def test_stats_counts_and_lag():
    rows = [row(1, found=True, agency="USPS", basis_reprisal=True, basis_race=False, basis_sex=False,
                basis_age=False, basis_disability=True),
            row(2, agency="VA", basis_reprisal=True, basis_race=False, basis_sex=False, basis_age=False,
                basis_disability=False, date="2024-01-01")]
    listing = {r["url"]: {"posted_folder_date": "2026-10-03"} for r in rows}
    st = stats.summarize(rows, rows * 10, listing)
    assert st["n"] == 2 and st["n_all"] == 20
    assert dict(st["bases"])["reprisal"] == 2 and dict(st["bases"])["disability"] == 1
    assert st["outcomes"][0][1:] == (1, 10)                   # found: 1 in the batch, 10 of 20 overall
    assert st["lag_known"] == 2 and st["lag_over_year"] == 1 and st["lag_median"] > 100
    assert dict(st["agencies"]) == {"USPS": 1, "VA": 1}


# ---- which files are new -------------------------------------------------

def test_new_batch_uses_first_seen_baseline_and_digested_state():
    listing = [{"url": "https://x/old.pdf", "first_seen": "2026-11-01"},
               {"url": "https://x/a.pdf", "first_seen": "2026-11-05"},
               {"url": "https://x/b.pdf", "first_seen": "2026-11-06"},
               {"url": "https://x/c.pdf", "first_seen": "2026-11-06"}]
    decisions = [{"url": "https://x/a.pdf"}, {"url": "https://x/old.pdf"}, {"url": "https://x/b.pdf"}]
    state = {"baseline_first_seen": "2026-11-01", "digested_urls": ["https://x/b.pdf"], "last_digest": None}
    batch = data.new_batch(listing, decisions, state)
    assert [f["url"] for f in batch["files"]] == ["https://x/a.pdf", "https://x/c.pdf"]
    assert [d["url"] for d in batch["decisions"]] == ["https://x/a.pdf"]
    assert batch["unextracted"] == ["https://x/c.pdf"]       # listed but not processed yet: reported, not dropped


# ---- rendering -----------------------------------------------------------

def _render(r, row_):
    batch = {"files": [{"first_seen": "2026-11-05"}], "unextracted": [],
             "listing_by_url": {row_["url"]: {"posted_folder_date": "2026-11-04"}}}
    st = stats.summarize([row_], [row_], batch["listing_by_url"])
    res = {row_["url"]: {"reading": r, "verification": [{"status": "ok"}, {"status": "not_found"}]}}
    return digest.render("2026-11-08", batch, st, [row_], 1, res, {}, None, 0.28, 8)


READING = {"headline": "H", "what_happened": "W", "commission_decision": "remanded", "discrimination": "not_found",
           "relief": "R", "not_stated": ["The damages.", "The date"],
           "points": [{"point": "P1", "page": 2, "quote": "line one of\nthe quote  wrapped"},
                      {"point": "P2", "page": 3, "quote": "second"}]}


def test_render_keeps_quotes_on_one_line_and_cleans_punctuation_and_flags_bad_quotes():
    text = _render(READING, row(1, found=True))
    assert "> “line one of the quote wrapped”" in text
    assert "The decision doesn't say: The damages; The date." in text
    assert "(p. 3) ⚠️ quote not found" in text


def test_render_flags_when_extraction_and_reading_disagree():
    assert "⚠️ extracted field says discrimination was found; reading the decision says 'not_found'" in \
        _render(READING, row(1, found=True))
    assert "extracted field says" not in _render({**READING, "discrimination": "found"}, row(1, found=True))
    assert "reading the decision says 'found'" in _render({**READING, "discrimination": "found"}, row(1, found=False))


def test_outcome_labels_keep_capital_letters():
    assert "- The Commission changed the result under review:" in _render(READING, row(1))


# ---- audit ---------------------------------------------------------------

def _source(pages):
    s = audit.Source.__new__(audit.Source)
    s.pages = pages
    s.loose = {p: audit.loose(t) for p, t in pages.items()}
    return s


def test_audit_matches_ignoring_formatting_and_catches_page_and_fabrication():
    s = _source({1: "Intro.", 2: "The Agency’s failure to\nremove the letter of warning from Complainant’s records, and reliance on it, was a breach."})
    q = "The agency's failure to remove the letter of warning from Complainant's records, and reliance on it, was a breach"
    assert s.find(q, 2)[0] == "ok"
    assert s.find(q, 1)[0] == "wrong_page"
    assert s.find("Something the decision never said anywhere in its pages at all", 2)[0] == "not_found"
    assert s.find("too short", 1)[0] == "too_short"


def test_audit_number_lookup_is_whole_number():
    s = _source({1: "She received $3,500 and 13.85 days."})
    assert s.has_number("$3,500") and s.has_number("13.85")
    assert not s.has_number("3.85") and not s.has_number("$35,000")
