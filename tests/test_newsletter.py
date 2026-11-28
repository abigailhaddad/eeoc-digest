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


HEADLINE = "The Commission found a waiver clause in a downgrade memo was per se reprisal regardless of intent."


def week(headline=HEADLINE, quote="We find the memorandum was per se interference.", pipe="ok", aud="ok",
         kind="modified", changed=True, found=True, disagreement="", points=None, verification=None, quotes=None):
    points = points or [{"point": "POINT-PROSE", "quote": quote, "page": 2}]
    return {
        "first_seen_min": "2026-11-05", "first_seen_max": "2026-11-05", "n_scoring": 1,
        "stats": {"n": 86, "n_all": 5744, "outcomes": [("a finding of discrimination", 3, 190)],
                  "telework": 1, "telework_all": 300, "bases": [], "bases_all": []},
        "pick_rows": [{"url": URL, "agency": "Department of Veterans Affairs", "numbers": "2025003782",
                       "decision_date": "2026-10-29", "discrimination_found": found,
                       "commission_changed_result": changed, "complainant_got_relief": True,
                       "disagreement": disagreement}],
        "results": {URL: {"reading": {"headline": headline, "what_happened": "WHAT-HAPPENED-PROSE", "relief": "RELIEF-PROSE",
                                      "commission_decision": kind, "discrimination": "found", "points": points},
                          "verification": verification or [{"status": pipe}]}},
    }, {"per_url": {URL: {"quotes": quotes or [aud], "numbers_missing": [], "error": ""}}}


def built(d_a):
    d, a = d_a
    return N.build(d, a, lambda url: TEXT)


def bullet_line(e):
    return next(ln for ln in e["body"].splitlines() if ln.startswith("- **"))


def test_clean_week_bullet_is_code_written_outcome_plus_checked_quote():
    e = built(week())
    assert e["problems"] == []
    assert e["subject"] == "EEOC decisions: week of Nov 2–8, 2026"
    assert e["week"] == "2026-11-02"
    assert bullet_line(e) == ("- **Department of Veterans Affairs**, decided Oct 29, 2026: The Commission modified the "
                              "decision under review. Discrimination was found in this case. [No. 2025003782]"
                              "(https://www.eeoc.gov/sites/default/files/decisions/2026_11_04/2025003782%20DEC.pdf)")
    assert "> “We find the memorandum was per se interference.” (p. 2)" in e["body"]
    assert e["body"].rstrip().splitlines()[-1] == N.FOOTER == (
        "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/eeoc/#how)"
        " · [Code](https://github.com/abigailhaddad/eeoc-digest)")
    assert e["body"].count("Claude") == 1 and "past editions" not in e["body"]   # one short footer line, nothing else


def test_no_claude_prose_ever_reaches_the_email():
    """Claude's headline, summary, relief and point text are never used, even when every check passes."""
    d, a = week()
    e = N.build(d, a, lambda url: TEXT)
    for prose in (HEADLINE, "per se reprisal", "WHAT-HAPPENED-PROSE", "RELIEF-PROSE", "POINT-PROSE"):
        assert prose not in e["body"], prose
    assert "Summaries written by Claude" not in e["body"]
    wordings = [w for w, _ in N.DISPOSITION.values()]
    for ln in e["body"].splitlines():
        if ln.startswith("- **"):   # agency, date, then only fixed wording, then the link
            rest = ln.split(": ", 1)[1].rsplit(" [No. ", 1)[0]
            assert rest in wordings or rest.replace(" Discrimination was found in this case.", "") in wordings, rest
        elif ln.strip() and not ln.lstrip().startswith(">"):
            assert ln in (N.lead(d, N.edition_week(d)), N.FOOTER), ln


def test_every_disposition_has_fixed_wording_and_a_matching_changed_flag():
    for kind, (wording, changed) in N.DISPOSITION.items():
        out, notes = N.outcome({"commission_changed_result": changed, "discrimination_found": False},
                               {"commission_decision": kind})
        assert out == wording and notes == [], kind


def test_disposition_that_disagrees_with_changed_field_is_not_used():
    e = built(week(kind="affirmed_agency", changed=True))
    assert "affirmed" not in e["body"]
    assert "The Commission changed the result under review. Discrimination was found in this case." in e["body"]
    assert any("disposition" in h for h in e["log"][0]["held_back"])
    e = built(week(kind="remanded", changed=False, found=False))
    assert "remanded" not in e["body"] and "The Commission did not change the result under review." in e["body"]
    e = built(week(kind="other"))
    assert "The Commission changed the result under review." in e["body"]


def test_reconsideration_denied_leaves_the_earlier_finding_in_place():
    e = built(week(kind="reconsideration_denied", changed=False))
    assert ("The Commission denied the request for reconsideration, leaving a finding of discrimination in place."
            in e["body"])
    assert "repeated arguments" not in e["body"]


def test_discrimination_sentence_dropped_when_extraction_and_reading_disagree():
    e = built(week(disagreement="extracted field says discrimination was found; reading the decision says 'not_found'"))
    assert "Discrimination was found" not in e["body"]
    assert "The Commission modified the decision under review." in e["body"]
    assert any(h.startswith("discrimination:") for h in e["log"][0]["held_back"])


def test_lead_has_one_number_and_subject_none_besides_dates():
    e = built(week())
    lead = e["body"].split("\n\n")[0]
    assert len(N.NUMBER.findall(lead)) == 1
    assert N.style_problems("EEOC decisions: 86 posted, week of Nov 2–8, 2026", e["body"], True, True)


def test_pseudonym_split_across_lines_is_found():
    assert N.caption_names(TEXT) == ["Jefferey"]


def test_headline_is_never_used_whatever_it_says():
    for bad in ("The Commission sided with Jefferey over a downgrade memo.",
                "The Commission found a Bethesda clinic's memo was interference.",
                "The Commission found the memo she signed was interference.",
                "A landmark ruling you should read."):
        e = built(week(headline=bad))
        assert bad not in e["body"], bad
        assert e["problems"] == []


def test_quote_naming_pseudonym_or_place_is_dropped_outcome_kept():
    for q in ("Complainant worked as a Cook at the Agency's Clinical Center in Bethesda, Maryland.",
              "Jefferey K. filed a complaint.", "The office in Maryland closed."):
        e = built(week(quote=q))
        assert q not in e["body"] and ">" not in e["body"], q
        assert "The Commission modified the decision under review." in e["body"]
        assert e["body"].rstrip().splitlines()[-1] == N.FOOTER
        assert e["problems"] == []


def test_quote_used_only_if_both_checks_confirmed_it():
    for kw in ({"pipe": "not_found"}, {"aud": "wrong_page"}):
        e = built(week(**kw))
        assert ">" not in e["body"], kw


def test_first_confirmed_quote_in_claudes_order_is_used():
    pts = [{"point": "a", "quote": "We find the memorandum was per se interference.", "page": 2},
           {"point": "b", "quote": "The Agency shall pay Complainant $3,500 in damages.", "page": 2}]
    e = built(week(points=pts, verification=[{"status": "not_found"}, {"status": "ok"}], quotes=["ok", "ok"]))
    assert "> “The Agency shall pay Complainant $3,500 in damages.” (p. 2)" in e["body"]
    e = built(week(points=pts, verification=[{"status": "ok"}], quotes=["ok", "ok"]))   # results don't line up
    assert ">" not in e["body"]


def test_no_audit_means_no_quote_but_outcome_still_written():
    d, _ = week()
    e = N.build(d, None, lambda url: TEXT)
    assert ">" not in e["body"] and e["problems"] == []
    assert "The Commission modified the decision under review." in e["body"]
    assert e["body"].rstrip().splitlines()[-1] == N.FOOTER


def test_not_read_falls_back_to_the_dataset_fields():
    d, a = week()
    d["results"] = {}
    e = N.build(d, a, lambda url: TEXT)
    assert "The Commission changed the result under review. Discrimination was found in this case." in e["body"]
    assert ">" not in e["body"] and e["problems"] == []


def test_footer_must_be_the_one_short_line():
    e = built(week())
    assert N.style_problems(e["subject"], e["body"].replace(N.FOOTER, N.FOOTER_NO_CLAUDE), True, True)
    long_footer = "*How this is made, and past editions: " + N.METHODS_URL + "*"
    assert N.style_problems(e["subject"], e["body"].replace(N.FOOTER, long_footer), True, True)
    extra_note = e["body"].replace(N.FOOTER, "*Quotes were chosen by Claude.*\n\n" + N.FOOTER)
    assert N.style_problems(e["subject"], extra_note, True, True)
    assert N.footer(False) == ("[How this is made](https://data-stories.abigailhaddad.com/eeoc/#how)"
                               " · [Code](https://github.com/abigailhaddad/eeoc-digest)")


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
