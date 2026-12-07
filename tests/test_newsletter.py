"""The email's content rules, checked on a made-up week (no network, no Buttondown)."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import newsletter as N  # noqa: E402
from topic_mail import checks, posts  # noqa: E402

FOOTER, FOOTER_NO_CLAUDE = N.footer(True), N.footer(False)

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


ABOUT = "A cook at the Agency's Clinical Center alleged that a memorandum was per se interference."
FIELDS = ["basis_disability", "basis_reprisal", "issue_non_selection_or_promotion"]


def week(headline=HEADLINE, quote="We find the memorandum was per se interference.", pipe="ok", aud="ok",
         kind="modified", changed=True, found=True, disagreement="", points=None, verification=None, quotes=None,
         about=ABOUT, what_happened="WHAT-HAPPENED-PROSE", numbers_missing=()):
    points = points or [{"point": "POINT-PROSE", "quote": quote, "page": 2}]
    return {
        "first_seen_min": "2026-11-05", "first_seen_max": "2026-11-05", "n_scoring": 1,
        "stats": {"n": 86, "n_all": 5744, "outcomes": [("a finding of discrimination", 3, 190)],
                  "telework": 1, "telework_all": 300, "bases": [], "bases_all": []},
        "pick_rows": [{"url": URL, "agency": "Department of Veterans Affairs", "numbers": "2025003782",
                       "decision_date": "2026-10-29", "discrimination_found": found,
                       "commission_changed_result": changed, "complainant_got_relief": True,
                       "disagreement": disagreement, "fields": FIELDS, "telework": False}],
        "results": {URL: {"reading": {"about": about, "headline": headline, "what_happened": what_happened,
                                      "relief": "RELIEF-PROSE",
                                      "commission_decision": kind, "discrimination": "found", "points": points},
                          "verification": verification or [{"status": pipe}]}},
    }, {"per_url": {URL: {"quotes": quotes or [aud], "numbers_missing": list(numbers_missing), "error": ""}}}


def built(d_a):
    d, a = d_a
    return N.build(d, a, lambda url: TEXT)


def bullet_line(e):
    return next(ln for ln in e["body"].splitlines() if ln.startswith("- **"))


LINK = "[No. 2025003782](https://www.eeoc.gov/sites/default/files/decisions/2026_11_04/2025003782%20DEC.pdf)"
FIELDS_LINE = "Bases alleged include disability and reprisal. Issues: non-selection for a job or promotion."
OUTCOME = "The Commission modified the decision under review. Discrimination was found in this case."


def test_clean_week_bullet_is_one_checked_line_and_no_quote():
    e = built(week())
    assert e["problems"] == []
    assert e["subject"] == "EEOC decisions: Discrimination found in Veterans Affairs case"   # no model: fixed words
    assert e["week"] == "2026-11-02"
    # the line on what the case was about, then the code-written outcome, in one bullet
    assert bullet_line(e) == f"- **Department of Veterans Affairs**, decided Oct 29, 2026: {ABOUT} {OUTCOME} {LINK}"
    assert ">" not in e["body"] and "“" not in e["body"] and '"' not in e["body"]   # no quote in the email
    assert e["log"][0]["line_from_claude"] is True
    assert not checks.footer_problems(e["body"], N.METHODS_URL, N.REPO, claude=True)
    assert e["body"].count("Claude") == 1 and "past editions" not in e["body"]   # one short footer line, nothing else


def test_headline_points_and_relief_never_reach_the_email():
    e = built(week())
    for prose in (HEADLINE, "per se reprisal", "RELIEF-PROSE", "POINT-PROSE", "WHAT-HAPPENED-PROSE"):
        assert prose not in e["body"], prose


def test_a_line_that_fails_any_check_falls_back_to_the_fields_line():
    bad = {
        "too long": "A cook alleged that " + "a memorandum " * 12 + "was interference.",
        "number not in the decision": "A cook alleged that a memorandum cost $4,000 in pay.",
        "name not in the decision": "A cook alleged that Supervisor Smith wrote a memorandum.",
        "pseudonym": "A cook named Jefferey alleged that a memorandum was interference.",
        "place": "A cook in Bethesda alleged that a memorandum was interference.",
        "pronoun": "A cook alleged that her memorandum was interference.",
        "quotation marks": "A cook alleged that a memorandum was “per se” interference.",
        "straight quotation marks": "A cook alleged that a memorandum was 'per se' interference.",
        "hype": "A cook alleged that a memorandum was a landmark interference.",
        "not a sentence": "A cook alleged interference",
    }
    for why, about in bad.items():
        e = built(week(about=about))
        assert about not in e["body"], why
        assert bullet_line(e) == (f"- **Department of Veterans Affairs**, decided Oct 29, 2026: {FIELDS_LINE} {OUTCOME} "
                                  f"{LINK}"), why
        assert e["problems"] == [], why
        assert any(h.startswith("line: Claude's about not used") for h in e["log"][0]["held_back"]), why
        assert e["log"][0]["line_from_claude"] is False


def test_numbers_must_be_in_the_decision_and_found_by_the_second_extraction():
    about = "A cook alleged that a memorandum was interference and sought $3,500 in damages."
    assert about in built(week(about=about))["body"]
    e = built(week(about=about, numbers_missing=["$3,500"]))   # the audit's pdfminer text didn't have it
    assert about not in e["body"] and FIELDS_LINE in e["body"]


def test_first_sentence_of_what_happened_when_there_is_no_about_line():
    """Digests read before the about field existed."""
    wh = "The complainant, a cook at the U.S. Agency, alleged per se interference. The Commission agreed."
    e = built(week(about=None, what_happened=wh))
    assert "The complainant, a cook at the U.S. Agency, alleged per se interference. " + OUTCOME in e["body"]
    assert "The Commission agreed" not in e["body"]
    assert N.first_sentence("A v. B, EEOC No. 12 (2020), said so. Then more.") == "A v. B, EEOC No. 12 (2020), said so."


def test_not_read_or_no_text_uses_the_fields_line_and_never_drops_the_case():
    d, a = week()
    d["results"] = {}
    e = N.build(d, a, lambda url: TEXT)
    # not read: the outcome falls back to the dataset fields alone
    assert (FIELDS_LINE + " The Commission changed the result under review. Discrimination was found in this case. "
            + LINK) in e["body"] and e["problems"] == []
    d["pick_rows"][0]["fields"], d["pick_rows"][0]["telework"] = ["issue_performance_appraisal"], True
    assert "Issues: a performance appraisal. Telework came up. The Commission" in N.build(d, a, lambda url: TEXT)["body"]
    d["pick_rows"][0]["fields"], d["pick_rows"][0]["telework"] = [], False
    assert N.T["fields_none"] + " The Commission" in N.build(d, a, lambda url: TEXT)["body"]
    d, a = week()
    def no_text(url):
        raise ValueError("scan")
    e = N.build(d, a, no_text)
    assert FIELDS_LINE in e["body"] and ABOUT not in e["body"]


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



def test_bases_are_not_blocked_and_every_basis_and_issue_field_has_a_label():
    """Naming the bases is what the case is about (owner, 2026-11-29): no check blocks them."""
    about = "A cook alleged harassment based on national origin, religion and color when a memorandum was issued."
    assert about in built(week(about=about))["body"]
    assert set(N.FIELD_ORDER) == set(N.T["field_labels"])
    import digest
    assert set(digest.FIELDS_FOR_EMAIL) == set(N.FIELD_ORDER)


def test_no_audit_still_allows_a_line_checked_against_the_decision():
    d, _ = week()
    e = N.build(d, None, lambda url: TEXT)
    assert ABOUT in e["body"] and e["problems"] == []


def test_possessive_apostrophes_are_not_quotation_marks():
    assert not N.QUOTE_MARKS.search("The Agency's and the Services' rules.")
    assert N.QUOTE_MARKS.search("a 'per se' rule") and N.QUOTE_MARKS.search("a “per se” rule")


def test_lead_has_one_number_and_subject_no_date_and_no_number_from_elsewhere():
    e = built(week())
    lead = e["body"].split("\n\n")[0]
    assert len(N.NUMBER.findall(lead)) == 1
    top = e["subject_log"]["card"]
    assert not N.style_problems(e["subject"], e["body"], True, True, top)
    assert N.style_problems("EEOC decisions: 86 posted", e["body"], True, True, top)   # the lead's count
    assert N.style_problems("EEOC decisions: week of Nov 2–8, 2026", e["body"], True, True, top)   # a date
    assert N.style_problems("EEOC decisions: " + "x" * 60, e["body"], True, True, top)   # too long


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


def test_footer_must_be_the_one_short_line():
    e = built(week())
    assert N.style_problems(e["subject"], e["body"].replace(FOOTER, FOOTER_NO_CLAUDE), True, True)
    long_footer = "*How this is made, and past editions: " + N.METHODS_URL + "*"
    assert N.style_problems(e["subject"], e["body"].replace(FOOTER, long_footer), True, True)
    extra_note = e["body"].replace(FOOTER, "*Quotes were chosen by Claude.*\n\n" + FOOTER)
    assert N.style_problems(e["subject"], extra_note, True, True)
    d, a = week()
    d["pick_rows"], d["results"], d["n_scoring"] = [], {}, 0   # no decision read: no "Written with Claude."
    e = N.build(d, a, lambda url: TEXT)
    assert e["problems"] == []
    assert not checks.footer_problems(e["body"], N.METHODS_URL, N.REPO, claude=False)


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
    assert not checks.post_problems(tmp_path, {N.SLUG: N.TOPIC})


def test_lead_says_when_the_cap_left_some_out():
    """Example edition of Nov 2-8, 2026: "Below are the ones where..." over 8 decisions, with a ninth that met the
    rule but wasn't read."""
    d, a = week()
    assert "Below are the ones where" in N.build(d, a, lambda url: TEXT)["body"].split("\n\n")[0]
    d["n_scoring"] = 2
    lead = N.build(d, a, lambda url: TEXT)["body"].split("\n\n")[0]
    assert "Below are most of the ones where" in lead and "the weekly cap on decisions read left the rest out" in lead
    assert len(N.NUMBER.findall(lead)) == 1


def test_code_only_line_reads_as_plain_words():
    assert N.T["fields_none"] == "The basis and issue aren't recorded for this case."
    assert "extracted" not in N.T["fields_none"]
    assert N.T["field_labels"]["issue_non_selection_or_promotion"] == "non-selection for a job or promotion"


def test_about_prompt_states_the_checks_it_must_pass():
    """Nov 2-8, 2026 re-read: of 8 about lines, 2 failed on an abbreviation the decision doesn't use (VA, TSA) and 2 on
    the word limit. The prompt states both checks, with the same limit the code enforces."""
    import yaml
    ins = yaml.safe_load((N.ROOT / "config" / "eeoc.yaml").read_text())["prompts"]["instructions"]
    assert f"more than {N.MAX_ABOUT_WORDS} is rejected" in ins
    assert "use an abbreviation (VA, TSA, EEO) only if the decision itself uses it" in ins


# ---------- the subject (2026-11-30: no date; the top decision, written by Haiku and checked) ----------

def fake_call(options, cost=0.0001):
    calls = []

    def call(model, prompt, max_tokens):
        calls.append({"model": model, "prompt": prompt, "max_tokens": max_tokens})
        return {"options": options}, cost
    call.calls = calls
    return call


def built_with(options):
    d, a = week()
    fn = fake_call(options)
    return N.build(d, a, lambda url: TEXT, fn), fn


def test_subject_is_prefix_and_first_option_that_fits_and_passes():
    e, fn = built_with(["A cook's per se interference claim, Commission modifies the decision under review and more",
                        "Cook's per se claim, Commission modifies decision",
                        "Cook's claim, decision modified"])
    assert e["subject"] == "EEOC decisions: Cook's per se claim, Commission modifies decision"
    assert len(e["subject"]) <= N.SUBJECT_MAX_CHARS and e["problems"] == []
    assert e["subject_log"]["turned_down"][0]["reason"].startswith("longer than")
    assert fn.calls[0]["model"] == "claude-haiku-5-5"


def test_subject_model_sees_only_the_top_bullets_checked_text():
    e, fn = built_with(["Cook's claim, decision modified"])
    prompt = fn.calls[0]["prompt"]
    card = prompt.split("DECISION", 2)[-1]
    assert ABOUT in card and OUTCOME in card and "Department of Veterans Affairs" in card
    for left_out in ("Oct 29", "2026", "2025003782", HEADLINE, "WHAT-HAPPENED-PROSE", "RELIEF-PROSE", "POINT-PROSE",
                     "Jefferey", "Bethesda"):
        assert left_out not in card, left_out
    assert f"At most {N.subject_room()} characters" in prompt and "EEOC decisions: " in prompt
    assert f"about {N.SUBJECT_STAGE['aim']}" in prompt and N.SUBJECT_STAGE["aim"] < N.subject_room()
    assert "<<" not in prompt


def test_subject_numbers_must_be_in_the_top_decisions_text():
    card = N.subject_card({"agency": "USPS"}, "The complainant was awarded $3,500 in damages.", OUTCOME)
    assert N.subject_problems("Complainant awarded $3,500", card, TEXT, [], set()) == []
    assert N.subject_problems("Complainant awarded $35,000", card, TEXT, [], set())
    assert N.subject_problems("Complainant awarded three times", card, TEXT, [], set())   # number words too
    assert N.subject_problems("Cook's claim, 86 decisions posted", card, TEXT, [], set())


def test_subject_names_must_be_in_the_top_decisions_text_or_the_decision():
    card = N.subject_card({"agency": "Department of Veterans Affairs"}, ABOUT, OUTCOME)
    assert N.subject_problems("Clinical Center cook's claim", card, TEXT, [], set()) == []
    assert N.subject_problems("VA cook's claim, decision modified", card, TEXT, [], set())   # not as written
    assert N.subject_problems("Cook's claim against Navy", card, None, [], set())


def test_subject_no_date_privacy_pronoun_hype_or_quotes():
    card = N.subject_card({"agency": "Department of Veterans Affairs"}, ABOUT, OUTCOME)
    names, places = N.caption_names(TEXT), N.place_names(TEXT)
    for bad in ("Cook's claim decided Oct 29", "Cook's claim, Nov 2026", "Cook's claim in 2026",
                "Jefferey's claim, decision modified", "Bethesda cook's claim", "Maryland cook's claim",
                "Cook wins her claim", "Landmark cook claim", "Cook's 'per se' claim", "Did the cook win?"):
        assert N.subject_problems(bad, card, TEXT, names, places), bad


def test_subject_falls_back_to_fixed_words_when_no_option_passes():
    e, _ = built_with(["Jefferey's claim, decision modified", "VA cook claim", "Cook claim decided Oct 29"])
    assert e["subject"] == "EEOC decisions: Discrimination found in Veterans Affairs case"
    assert e["subject_log"]["chosen"] is None and len(e["subject_log"]["turned_down"]) == 3
    assert e["problems"] == []


def test_subject_model_failure_falls_back_but_the_spending_limit_stops_the_email(monkeypatch):
    import pytest
    from read import SpendLimitError
    d, a = week()

    def boom(model, prompt, max_tokens):
        raise RuntimeError("overloaded")
    e = N.build(d, a, lambda url: TEXT, boom)
    assert e["subject"] == "EEOC decisions: Discrimination found in Veterans Affairs case" and "overloaded" in e["subject_log"]["error"]
    fn = fake_call(["Cook's claim, decision modified"], cost=0.5)   # the running tally: actual cost over $0.02
    with pytest.raises(SpendLimitError):
        N.build(d, a, lambda url: TEXT, fn)
    assert len(fn.calls) == 1
    monkeypatch.setitem(N.SUBJECT_STAGE, "max_usd", 0.0)            # the worst-case estimate, before the call
    fn = fake_call(["Cook's claim, decision modified"])
    with pytest.raises(SpendLimitError):
        N.build(d, a, lambda url: TEXT, fn)
    assert not fn.calls


def test_hitting_the_spending_limit_sends_nothing(monkeypatch, tmp_path):
    """main --mode send: the subject call's limit is hit, so topic_mail.send is never called and no post is written."""
    import json
    import pytest
    import read
    import text
    from read import SpendLimitError
    d, a = week()
    dj = tmp_path / "2026-11-08.json"
    dj.write_text(json.dumps(d))
    (tmp_path / "proof").mkdir()
    (tmp_path / "proof" / "2026-11-08.json").write_text(json.dumps(a))
    sent, posted = [], []
    import topic_mail.core as core
    monkeypatch.setattr(core, "find_edition", lambda topic, edition, api_key=None: [])
    monkeypatch.setattr(N.topic_mail, "send", lambda *x, **k: sent.append(x) or {"action": "sent"})
    monkeypatch.setattr(N.posts, "write_post", lambda *x, **k: posted.append(x))
    monkeypatch.setattr(text, "decision_text", lambda url: TEXT)
    monkeypatch.setattr(read, "load_env", lambda: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-used")
    monkeypatch.setattr(N, "anthropic_call", fake_call(["Cook's claim, decision modified"]))
    N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")])   # under the limit: it sends
    assert len(sent) == 1
    sent.clear()
    n_posts = len(posted)
    monkeypatch.setitem(N.SUBJECT_STAGE, "max_usd", 0.0)
    with pytest.raises(SpendLimitError):
        N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out2")])
    assert sent == [] and len(posted) == n_posts and not (tmp_path / "out2").exists()


def test_cut_at_word_has_no_ellipsis_dangling_word_or_trailing_comma():
    s = "The complainant, a dental assistant, alleged reprisal when an agency memo barred EEO complaints."
    for n in range(10, 80):
        out = N.cut_at_word(s, n)
        assert len(out) <= n and "…" not in out and not out.endswith((",", ".", ";"))
        assert out == "" or s.startswith(out)
        if out:
            assert out.split()[-1].lower() not in N._DANGLING
            assert s[len(out):len(out) + 1] in (" ", ",", ".", ""), out   # cut at a word, never inside one
    assert N.cut_at_word("Short line.", 50) == "Short line"


def test_no_picks_subject_is_the_topic_name_alone():
    d, a = week()
    d["pick_rows"], d["results"], d["n_scoring"] = [], {}, 0
    fn = fake_call(["anything"])
    e = N.build(d, a, lambda url: TEXT, fn)
    assert e["subject"] == "EEOC decisions" and not fn.calls and e["problems"] == []


def test_held_back_line_gives_the_outcome_or_the_name_alone_when_no_option_passes():
    top, log = N.top_subject({"agency": "Department of Veterans Affairs"}, N.T["about_held_back"], OUTCOME, TEXT,
                             ["Jefferey"], {"Bethesda"}, fake_call(["Bethesda cook's claim"]))
    assert top == "Discrimination found in Veterans Affairs case"   # agency and outcome are not the held-back line
    assert "held back" not in log["card"] and log["turned_down"]
    top, log = N.top_subject({"agency": "Department of Veterans Affairs"}, N.T["about_held_back"],
                             N.T["outcome_held_back"], TEXT, ["Jefferey"], {"Bethesda"}, fake_call(["Bethesda cook's claim"]))
    assert top is None and N.subject(top) == "EEOC decisions"


def test_subject_states_a_finding_only_as_the_outcome_does():
    """Nov 2-8 edition, live: Haiku wrote "Postal Service ramp clerk, harassment found" for a decision whose outcome
    says "Discrimination was found in this case" and whose line says the clerk alleged harassment."""
    card = N.subject_card({"agency": "United States Postal Service"},
                          "A Postal Service ramp clerk alleged harassment; the Agency found no discrimination.", OUTCOME)
    assert N.subject_problems("Postal Service ramp clerk, harassment found", card, None, [], set())
    assert N.subject_problems("Postal Service ramp clerk, discrimination found", card, None, [], set()) == []
    no_finding = N.subject_card({"agency": "United States Postal Service"}, "A Postal Service ramp clerk alleged harassment.",
                                "The Commission remanded the case.")
    assert N.subject_problems("Postal Service ramp clerk, discrimination found", no_finding, None, [], set())
    assert N.subject_problems("Postal Service ramp clerk wins remand", no_finding, None, [], set())
    left = N.subject_card({"agency": "United States Postal Service"}, "The complainant sought reconsideration.",
                          "The Commission denied the request for reconsideration, leaving a finding of discrimination in place.")
    assert N.subject_problems("Reconsideration denied, discrimination finding stands", left, None, [], set()) == []


# ---------- the fallback subject (2026-12-01): outcome and agency in fixed words ----------
# The Nov 2-8 example edition's eight bullets (posts/eeoc/2026-11-02.md): agency, line, outcome as published. The old
# fallback was the line cut at a word ("The complainant, a dental assistant"; "In a complaint against the Postal
# Service"; "A Postal Service letter carrier alleged the agency").
NOV_2 = [
    ("Department of Veterans Affairs", "The complainant, a dental assistant, alleged reprisal when an agency transfer "
     "memorandum barred EEO complaints and a retention bonus was withheld.", "modified", True,
     "Discrimination found in Veterans Affairs case"),
    ("United States Postal Service", "A Postal Service ramp clerk alleged harassment and a manager's disclosure of the "
     "complainant's EEO complaint; the Agency found no discrimination.", "modified", True,
     "Discrimination found in Postal Service case"),
    ("United States Postal Service", "In a complaint against the Postal Service, the complainant sought reconsideration of "
     "rulings upholding summary judgment, denying attorney's fees, and awarding $3,500 in damages.",
     "reconsideration_denied", True, "Discrimination finding stands in Postal Service case"),
    ("United States Postal Service", "A Postal Service letter carrier alleged the agency breached a settlement by keeping "
     "and using a warning letter; the agency denied breach.", "reversed_agency", False,
     "Commission reverses decision in Postal Service case"),
    ("Department of Homeland Security", "The complainant, a Transportation Security Officer, alleged race and disability "
     "discrimination over shift, accommodation, leave, and firing; the Agency dismissed it as untimely.",
     "reversed_agency", False, "Commission reverses decision in Homeland Security case"),
    # "Commission reverses decision in Health and Human Services case" is 59 characters: the outcome sentence alone
    ("Department of Health and Human Services", "The complainant, a management analyst, alleged disability "
     "discrimination and reprisal over a denied accommodation; the Agency dismissed it as an MSPB election.",
     "reversed_agency", False, "The Commission reversed the decision under review"),
    ("Department of War", "A Defense Commissary Agency ordering technician alleged harassment, including a supervisor's "
     "offensive remarks, based on national origin, religion, and color; the agency won summary judgment.",
     "remanded", False, "Commission remands Department of War case"),
    ("Department of the Air Force", "A lead firefighter alleged race, color, age, and reprisal discrimination in a "
     "non-selection; the agency adopted a summary judgment of no discrimination.", "remanded", False,
     "Commission remands Department of the Air Force case"),
]


@pytest.mark.parametrize("agency,line,kind,found,want", NOV_2)
def test_fallback_subject_nov_2_example(agency, line, kind, found, want):
    row = {"agency": agency, "commission_changed_result": N.DISPOSITION_CHANGES[kind], "discrimination_found": found}
    out, _ = N.outcome(row, {"commission_decision": kind})
    top, log = N.top_subject(row, line, out, None, [], set(), None)
    assert top == want and log["fallback"] == want
    assert len(top) <= N.subject_room() and not N.subject_problems(top, log["card"], None, [], set())
    assert not N.style_problems(N.subject(top), "x\n\n" + N.footer(True), True, False, log["card"])


def test_fallback_outcome_sentences_match_the_published_bullets():
    """The outcomes above are the ones the example edition printed, so the fallback reads the real wording."""
    from pathlib import Path
    post = (Path(N.ROOT) / "posts" / "eeoc" / "2026-11-02.md").read_text()
    for agency, line, kind, found, _ in NOV_2:
        row = {"agency": agency, "commission_changed_result": N.DISPOSITION_CHANGES[kind], "discrimination_found": found}
        out, _ = N.outcome(row, {"commission_decision": kind})
        assert f"{line} {out} [No." in post, line[:40]


def test_fallback_every_outcome_has_a_form_and_none_says_more():
    for k in N.DISPOSITION_CHANGES:
        assert N.outcome_form(N.T["dispositions"][k]) == N.T["subject_fallback"]["dispositions"][k]
    assert N.outcome_form(N.T["changed"]) == N.T["subject_fallback"]["changed"]
    assert N.outcome_form(N.T["not_changed"]) == N.T["subject_fallback"]["not_changed"]
    assert N.outcome_form(N.T["outcome_held_back"]) is None and N.outcome_form(N.T["no_outcome"]) is None
    # no agency: the outcome sentence alone
    top, _ = N.top_subject({"agency": None}, "A clerk alleged reprisal.", N.T["dispositions"]["remanded"], None, [],
                           set(), None)
    assert top == "The Commission remanded the case"


# ---- a failed model call holds the send (2026-12-06, owner's rule; topic_mail.LLMCheck) --------------------------

def _main_env(monkeypatch, tmp_path, d=None, a=None, key="test-not-used", call=None):
    """main() with no network: the decision text, the key, the subject call and Buttondown are all faked. The real
    topic_mail.send runs its held-send check; only its draft save (the inner send(mode="draft")) is replaced."""
    import json
    import read
    import text
    import topic_mail.core as core
    if d is None:
        d, a = week()
    dj = tmp_path / "2026-11-08.json"
    dj.write_text(json.dumps(d))
    (tmp_path / "proof").mkdir(exist_ok=True)
    (tmp_path / "proof" / "2026-11-08.json").write_text(json.dumps(a))
    rec = {"drafts": [], "sent": [], "posts": []}
    real_send = core.send

    def fake_send(topic, subject, body, edition, *, mode="draft", llm=None, **kw):
        if mode == "send" and llm is not None and llm.problems:
            return real_send(topic, subject, body, edition, mode=mode, llm=llm, **kw)   # raises HeldSend
        (rec["drafts"] if mode == "draft" else rec["sent"]).append(subject)
        return {"action": "draft saved" if mode == "draft" else "sent", "id": "e1", "status": mode}
    monkeypatch.setattr(core, "send", fake_send)        # the held path's inner draft save
    monkeypatch.setattr(core, "find_edition", lambda topic, edition, api_key=None: [])   # nothing sent yet
    monkeypatch.setattr(N.topic_mail, "send", fake_send)
    monkeypatch.setattr(N.posts, "write_post", lambda *x, **k: rec["posts"].append(x) or N.ROOT / "posts" / "x.md")
    monkeypatch.setattr(N.posts, "was_sent", lambda r: r.get("action") == "sent")
    monkeypatch.setattr(text, "decision_text", lambda url: TEXT)
    monkeypatch.setattr(read, "load_env", lambda: None)
    if key:
        monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    else:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(N, "anthropic_call", call or fake_call(["Cook's claim, decision modified"]))
    return dj, rec


def _boom(model, prompt, max_tokens):
    raise RuntimeError("overloaded after retries")


def test_a_clean_run_sends(monkeypatch, tmp_path):
    dj, rec = _main_env(monkeypatch, tmp_path)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == 0
    assert len(rec["sent"]) == 1 and rec["drafts"] == [] and len(rec["posts"]) == 1


def test_a_second_run_after_a_send_stops_before_any_model_call(monkeypatch, tmp_path):
    import topic_mail.core as core
    calls = []
    dj, rec = _main_env(monkeypatch, tmp_path, call=lambda *a: calls.append(a))
    seen = []
    monkeypatch.setattr(core, "find_edition", lambda topic, edition, api_key=None: seen.append(edition) or
                        [{"id": "e1", "status": "sent"}])
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == 0
    assert seen == ["2026-11-02"] and calls == [] and rec == {"drafts": [], "sent": [], "posts": []}


def test_a_second_run_after_a_held_draft_still_sends(monkeypatch, tmp_path):
    import topic_mail.core as core
    dj, rec = _main_env(monkeypatch, tmp_path)
    monkeypatch.setattr(core, "find_edition", lambda topic, edition, api_key=None: [{"id": "e1", "status": "draft"}])
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == 0
    assert len(rec["sent"]) == 1


def test_a_failed_subject_call_holds_the_send_and_saves_a_draft(monkeypatch, tmp_path):
    import json
    from topic_mail import HELD_EXIT
    dj, rec = _main_env(monkeypatch, tmp_path, call=_boom)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == HELD_EXIT
    assert rec["sent"] == [] and rec["posts"] == [] and len(rec["drafts"]) == 1
    log = json.loads((tmp_path / "out" / "2026-11-02_eeoc.log.json").read_text())
    assert log["llm"]["failed"] == 1 and "overloaded" in log["llm"]["failures"][0]


def test_a_failed_subject_call_still_builds_a_draft_with_the_fallback(monkeypatch, tmp_path):
    dj, rec = _main_env(monkeypatch, tmp_path, call=_boom)
    assert N.main([str(dj), "--mode", "draft", "--out", str(tmp_path / "out")]) == 0
    assert rec["drafts"] == ["EEOC decisions: Discrimination found in Veterans Affairs case"] and rec["sent"] == []


def test_a_batch_request_that_errored_in_the_digest_holds_the_send(monkeypatch, tmp_path):
    from topic_mail import HELD_EXIT
    d, a = week()
    d["llm"] = {"calls": 2, "failed": 1, "missing_key": False,
                "failures": ["read https://x/b.pdf: batch result errored: overloaded"]}
    dj, rec = _main_env(monkeypatch, tmp_path, d, a)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == HELD_EXIT
    assert rec["sent"] == [] and rec["posts"] == [] and len(rec["drafts"]) == 1
    d["llm"] = {"calls": 2, "failed": 0, "missing_key": False, "failures": []}   # every call worked: it sends
    (tmp_path / "again").mkdir()
    dj, rec = _main_env(monkeypatch, tmp_path / "again", d, a)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out2")]) == 0 and len(rec["sent"]) == 1


def _record(d):
    from topic_mail import LLMCheck
    llm = LLMCheck(env=None)
    N.record_digest(llm, d)
    return llm


def test_a_digest_written_before_the_llm_field_logs_unread_decisions_as_item_failures():
    d, a = week()
    d["unread"] = {URL: "model request errored"}
    llm = _record(d)
    assert llm.item_failures == [f"digest: {URL}: model request errored"]
    assert llm.n_items == len(d["pick_rows"])
    d["llm"] = {"failures": []}
    assert _record(d).item_failures == []


def test_one_failed_pick_in_the_digest_does_not_hold_the_send(monkeypatch, tmp_path):
    d, a = week()
    d["pick_rows"] = d["pick_rows"] * 3   # three picks, one failed: under the share
    d["llm"] = {"failures": [], "item_failures": [f"text of {URL}: TimeoutError: timed out"]}
    llm = _record(d)
    assert llm.problems == [] and len(llm.notes) == 1
    dj, rec = _main_env(monkeypatch, tmp_path, d, a)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == 0
    assert len(rec["sent"]) == 1 and rec["drafts"] == []


def test_more_than_half_of_the_picks_failing_in_the_digest_holds_the_send(monkeypatch, tmp_path):
    from topic_mail import HELD_EXIT
    d, a = week()
    n = len(d["pick_rows"])
    d["llm"] = {"failures": [], "item_failures": [f"read {r['url']}: refused" for r in d["pick_rows"]]}
    dj, rec = _main_env(monkeypatch, tmp_path, d, a)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == HELD_EXIT and n >= 1
    assert rec["sent"] == [] and len(rec["drafts"]) == 1


def test_a_source_down_or_a_cap_recorded_by_the_digest_holds():
    d, a = week()
    assert _record({**d, "llm": {"sources_down": ["mirror: down"]}}).problems
    assert _record({**d, "llm": {"capped_items": ["read x: cap"]}}).problems


def test_a_decision_text_that_could_not_be_fetched_is_an_item_failure_and_a_scan_is_not():
    from topic_mail import LLMCheck
    d, a = week()

    def down(url):
        raise TimeoutError("timed out")

    def scan(url):
        raise ValueError("only 12 words of text (a scan with no text layer?)")
    llm = LLMCheck(env=None)
    llm.items(len(d["pick_rows"]))
    N.build(d, a, down, fake_call(["Cook's claim, decision modified"]), llm)
    assert llm.failures == [] and len(llm.item_failures) == len(d["pick_rows"]) and "TimeoutError" in llm.item_failures[0]
    llm = LLMCheck(env=None)
    N.build(d, a, scan, fake_call(["Cook's claim, decision modified"]), llm)
    assert llm.failures == [] and llm.item_failures == []


def test_a_missing_key_holds_the_send(monkeypatch, tmp_path):
    from topic_mail import HELD_EXIT
    dj, rec = _main_env(monkeypatch, tmp_path, key=None)
    assert N.main([str(dj), "--mode", "send", "--out", str(tmp_path / "out")]) == HELD_EXIT
    assert rec["sent"] == [] and rec["posts"] == [] and len(rec["drafts"]) == 1


def test_a_quiet_week_with_no_key_fails_the_run_but_with_a_key_exits_zero(monkeypatch, tmp_path):
    from topic_mail import HELD_EXIT
    import read
    monkeypatch.setattr(read, "load_env", lambda: None)
    missing = str(tmp_path / "no-digest.json")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert N.main([missing, "--mode", "send", "--out", str(tmp_path / "out")]) == HELD_EXIT
    assert N.main([missing, "--mode", "draft", "--out", str(tmp_path / "out")]) == 0
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-used")
    assert N.main([missing, "--mode", "send", "--out", str(tmp_path / "out")]) == 0


def test_footer_names_claude_only_when_a_claude_call_worked():
    d, a = week()
    d["results"] = {}                                    # the reading failed: a code-only line
    e = N.build(d, a, lambda url: TEXT, _boom)           # and the subject call failed too
    assert e["claude_used"] is False and "Claude" not in e["body"] and e["problems"] == []
    e = N.build(d, a, lambda url: TEXT, fake_call(["Cook's claim, decision modified"]))   # the subject call worked
    assert e["claude_used"] is True and e["body"].rstrip().endswith(FOOTER) and e["problems"] == []


def thin_row(url=URL, **kw):
    return {"url": url, "agency": "Department of Homeland Security", "numbers": "2023002531",
            "decision_date": "2024-01-02", "discrimination_found": False, "commission_changed_result": False,
            "complainant_got_relief": False, "disagreement": "", "fields": ["basis_reprisal", "basis_race"],
            "telework": False, **kw}


def test_one_decision_week_is_singular_and_links_it():
    d, a = week()
    d["pick_rows"], d["results"], d["n_scoring"], d["other_rows"] = [], {}, 0, [thin_row()]
    d["stats"]["n"], d["stats"]["outcomes"] = 1, []
    d["other_rows"][0]["fields"] += ["issue_non_selection_or_promotion"]
    d["other_rows"][0]["telework"] = True
    e = N.build(d, a, lambda url: TEXT)
    assert "Issues:" not in e["body"] and "Telework" not in e["body"]
    assert e["problems"] == []
    assert e["body"].startswith("EEOC posted one federal-sector appeals decision this week.")
    assert "decisions this week" not in e["body"] and "## " not in e["body"]
    assert bullet_line(e).startswith("- **Department of Homeland Security**, decided Jan 2, 2024: Bases alleged include "
                                     "reprisal and race. The Commission did not change the result under review. ")
    assert "2025003782%20DEC.pdf" in bullet_line(e)
    assert e["subject"] == "EEOC decisions" and e["body"].rstrip().endswith(FOOTER_NO_CLAUDE)


def test_thin_week_with_a_pick_lists_the_rest_under_a_heading():
    d, a = week()
    d["other_rows"] = [thin_row("https://www.eeoc.gov/other.pdf")]
    d["stats"]["n"] = 2
    e = N.build(d, a, lambda url: TEXT)
    assert e["problems"] == []
    before, after = e["body"].split("## Other decisions posted")
    assert ABOUT in before and "https://www.eeoc.gov/other.pdf" in after


def test_other_rows_only_in_a_thin_week():
    import digest
    rows = [{"url": f"u{i}", "decision_date": "2024-01-01"} for i in range(9)]
    batch = {"decisions": rows, "listing_by_url": {}}
    assert digest.other_rows(batch, [], {}, 8) == []
    batch["decisions"] = rows[:8]
    assert {r["url"] for r in digest.other_rows(batch, rows[:1], {}, 8)} == {f"u{i}" for i in range(1, 8)}
