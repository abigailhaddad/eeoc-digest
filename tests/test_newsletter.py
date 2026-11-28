"""The email's content rules, checked on a made-up week (no network, no Buttondown)."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import newsletter as N  # noqa: E402
import posts  # noqa: E402

TEXT = """[[Page 1]]
U.S. EQUAL EMPLOYMENT OPPORTUNITY COMMISSION
Office of Federal Operations
P.O. Box 77960
Washington, DC 20013

J
efferey K.,1
Complainant,
v.
[[Page 2]]
Complainant worked as a Cook at the Agency's Clinical Center in Bethesda, Maryland.
The Agency shall pay Complainant $3,500 in damages. We find the memorandum was per se interference.
"""

URL = "https://www.eeoc.gov/sites/default/files/decisions/2026_11_04/2025003782 DEC.pdf"


def week(headline="The Commission found a waiver clause in a downgrade memo was per se interference with the EEO process.",
         quote="We find the memorandum was per se interference.", pipe="ok", aud="ok", missing=()):
    return {
        "first_seen_min": "2026-11-05", "first_seen_max": "2026-11-05", "n_scoring": 1,
        "stats": {"n": 86, "n_all": 5744, "outcomes": [("a finding of discrimination", 3, 190)],
                  "telework": 1, "telework_all": 300, "bases": [], "bases_all": []},
        "pick_rows": [{"url": URL, "agency": "Department of Veterans Affairs", "numbers": "2025003782",
                       "decision_date": "2026-10-29", "discrimination_found": True,
                       "commission_changed_result": True, "complainant_got_relief": True, "disagreement": ""}],
        "results": {URL: {"reading": {"headline": headline, "points": [{"point": "p", "quote": quote, "page": 2}]},
                          "verification": [{"status": pipe}]}},
    }, {"per_url": {URL: {"quotes": [aud], "numbers_missing": list(missing), "error": ""}}}


def built(d_a):
    d, a = d_a
    return N.build(d, a, lambda url: TEXT)


def test_clean_week_uses_headline_and_quote_and_passes_every_check():
    e = built(week())
    assert e["problems"] == []
    assert e["subject"] == "EEOC decisions: week of Nov 2–8, 2026"
    assert e["week"] == "2026-11-02"
    assert "per se interference with the EEO process" in e["body"]
    assert "> “We find the memorandum was per se interference.” (p. 2)" in e["body"]
    assert N.CLAUDE_LINE in e["body"]
    assert e["body"].rstrip().splitlines()[-1] == N.FOOTER
    assert "%20DEC.pdf" in e["body"]


def test_lead_has_one_number_and_subject_none_besides_dates():
    e = built(week())
    lead = e["body"].split("\n\n")[0]
    assert len(N.NUMBER.findall(lead)) == 1
    assert N.style_problems("EEOC decisions: 86 posted, week of Nov 2–8, 2026", e["body"], True)


def test_pseudonym_split_across_lines_is_found():
    assert N.caption_names(TEXT) == ["Jefferey"]


def test_headline_with_pseudonym_place_or_pronoun_is_held_back():
    for bad in ("The Commission sided with Jefferey over a downgrade memo.",
                "The Commission found a Bethesda clinic's memo was interference.",
                "The Commission found a memo in Maryland was interference.",
                "The Commission found the memo she signed was interference."):
        e = built(week(headline=bad))
        assert bad not in e["body"], bad
        assert "Per the decision's extracted fields, the Commission found discrimination" in e["body"]
        assert N.CLAUDE_LINE not in e["body"]
        assert e["problems"] == []


def test_unconfirmed_quote_holds_back_headline_and_quote():
    for kw in ({"pipe": "not_found"}, {"aud": "wrong_page"}):
        e = built(week(**kw))
        assert "per se interference with the EEO process" not in e["body"], kw
        assert ">" not in e["body"]


def test_number_the_audit_could_not_find_holds_back_headline():
    e = built(week(headline="The Commission awarded $9,999 for a downgrade memo.", missing=("$9,999",)))
    assert "$9,999" not in e["body"]


def test_quote_naming_a_place_is_dropped_but_headline_kept():
    e = built(week(quote="Complainant worked as a Cook at the Agency's Clinical Center in Bethesda, Maryland."))
    assert "Bethesda" not in e["body"]
    assert "per se interference with the EEO process" in e["body"]


def test_no_audit_means_no_claude_text():
    d, _ = week()
    e = N.build(d, None, lambda url: TEXT)
    assert N.CLAUDE_LINE not in e["body"] and e["problems"] == []


def test_unusual_section_only_when_far_from_overall_rate():
    d, a = week()
    assert "## Unusual" not in N.build(d, a, lambda u: TEXT)["body"]
    d2 = copy.deepcopy(d)
    d2["stats"]["telework"] = 20   # 23% against 5% overall
    body = N.build(d2, a, lambda u: TEXT)["body"]
    assert "## Unusual this week" in body and "Telework came up in 20 of the 86 decisions" in body


def test_posts_match_hub_contract(tmp_path):
    e = built(week())
    p = posts.write_post(tmp_path, N.TOPIC, N.SLUG, e["week"], e["subject"], e["body"], "2026-11-09T12:00:00Z")
    assert p == tmp_path / "posts" / "eeoc" / "2026-11-02.md"
    text = p.read_text()
    assert text.startswith('---\ntopic: "EEOC decisions"\nslug: eeoc\nweek: 2026-11-02\n')
