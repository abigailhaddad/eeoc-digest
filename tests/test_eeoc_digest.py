import json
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
    return digest.render("2026-11-08", batch, st, [row_], 1, res, {}, 0.28, 8)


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


def test_the_posted_section_is_prose_with_the_numbers_from_the_counts():
    text = _render(READING, row(1, found=True, agency="USPS"))
    section = text.split("## What was posted")[1].split("## Worth reading")[0]
    assert "USPS accounted for 1 of the 1 decisions" in section and "1 agency in all" in section
    assert "A finding of discrimination appears in 1 of the 1 (100.0%)" in section
    assert "The Commission changed the result under review in 0" in section
    assert "\n- " not in section                                     # no bullet list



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


# ---- fixes from the 2026-11-08 code review -----------------------------------

def test_new_batch_counts_a_url_listed_twice_once():
    listing = [{"url": "https://x/a.pdf", "first_seen": "2026-11-05"}, {"url": "https://x/a.pdf", "first_seen": "2026-11-05"}]
    state = {"baseline_first_seen": "2026-11-01", "digested_urls": [], "last_digest": None}
    assert len(data.new_batch(listing, [{"url": "https://x/a.pdf"}], state)["files"]) == 1


def test_pick_keeps_rows_without_a_file_hash_distinct():
    rows = [{**row(1, found=True), "sha256": None}, {**row(2, found=True), "sha256": None}]
    assert len(pick.pick(rows, 8)[0]) == 2


def test_verify_handles_empty_and_missing_quotes_without_crashing():
    import verify
    out = verify.check("[[Page 1]]\nSome decision text that is long enough to search through.", [
        {"quote": "", "page": 1}, {"quote": "   ", "page": 1}, {"quote": None, "page": 1}])
    assert [o["status"] for o in out] == ["not_found"] * 3


def _run_main(monkeypatch, tmp_path, listing, decisions, argv=()):
    monkeypatch.setattr(data, "load_remote", lambda: (listing, decisions))
    monkeypatch.setattr(data, "STATE", tmp_path / "state" / "digested.json")
    monkeypatch.setattr(digest, "DIGESTS", tmp_path / "digests")
    monkeypatch.setattr(sys, "argv", ["digest.py", *argv])
    return digest.main()


def _listing(*names):
    return [{"url": f"https://x/{n}.pdf", "first_seen": "2026-11-05", "posted_folder_date": "2026-11-04"} for n in names]


def test_files_listed_but_not_yet_extracted_are_not_marked_digested_and_do_not_crash(monkeypatch, tmp_path):
    from datetime import date
    assert _run_main(monkeypatch, tmp_path, _listing("a", "b"), []) == 0           # none extracted: used to divide by zero
    out = (tmp_path / "digests" / f"{date.today().isoformat()}.md").read_text()
    assert out.startswith("NOTHING NEW") and "none has extracted fields" in out
    assert not (tmp_path / "state" / "digested.json").exists()                     # they will be counted later


def test_only_extracted_files_are_marked_digested(monkeypatch, tmp_path):
    decisions = [row("a")]                                                         # scores zero: no model call is needed
    decisions[0]["url"] = "https://x/a.pdf"
    assert _run_main(monkeypatch, tmp_path, _listing("a", "b"), decisions) == 0
    assert not (tmp_path / "state" / "digested.json").exists()                     # the run itself marks nothing
    from datetime import date
    out = tmp_path / "digests" / f"{date.today().isoformat()}.json"
    assert data.mark_digested(out, tmp_path / "state" / "digested.json") == 1      # the workflow's step, after the email
    state = json.loads((tmp_path / "state" / "digested.json").read_text())
    assert state["digested_urls"] == ["https://x/a.pdf"]                           # b waits for extraction


def test_a_same_day_rerun_with_nothing_new_does_not_overwrite_the_real_digest(monkeypatch, tmp_path):
    from datetime import date
    out = tmp_path / "digests" / f"{date.today().isoformat()}.md"
    out.parent.mkdir()
    out.write_text("THE REAL DIGEST\n")
    assert _run_main(monkeypatch, tmp_path, [{"url": "https://x/old.pdf", "first_seen": "2026-11-01"}], []) == 0
    assert out.read_text() == "THE REAL DIGEST\n"


def test_verify_accepts_a_quote_cited_on_either_page_it_appears_on():
    import verify
    q = "The Commission finds that the agency violated the settlement agreement in this case."
    doc = f"[[Page 1]]\n{q}\n[[Page 2]]\n{q}"
    assert verify.check(doc, [{"quote": q, "page": 2}])[0]["status"] == "ok"
    assert verify.check(doc, [{"quote": q, "page": 1}])[0]["status"] == "ok"
    assert verify.check(doc, [{"quote": q, "page": 3}])[0]["status"] == "wrong_page"


# ---- spending limit (2026-12-01: hitting it fails the run; nothing is written, committed or sent) --------------

class _FakeClient:
    """count_tokens returns n_in per request; the batch returns one succeeded but unusable response per request,
    each billed out_tokens of output (so the running tally counts responses that could not be used)."""

    def __init__(self, n_in, out_tokens=0):
        from types import SimpleNamespace as NS
        self.created, self.n_in = [], n_in
        msg = NS(stop_reason="end_turn", content=[], usage=NS(input_tokens=n_in, output_tokens=out_tokens))
        self.messages = NS(count_tokens=lambda **kw: NS(input_tokens=n_in),
                           batches=NS(create=self._create,
                                      results=lambda bid: [NS(custom_id=f"read-{i}", result=NS(type="succeeded", message=msg))
                                                           for i in range(len(self.created[-1]))]))

    def _create(self, requests):
        from types import SimpleNamespace as NS
        self.created.append(requests)
        return NS(id="batch-1")


def _cap_run(monkeypatch, tmp_path, client, cap):
    from datetime import date
    import read
    decisions = [{**row("a", found=True), "url": "https://x/a.pdf", "first_seen": "2026-11-05"}]
    monkeypatch.setattr(read, "make_client", lambda: client)
    monkeypatch.setattr(digest, "decision_text", lambda url: "[[Page 1]]\nThe decision text.")
    monkeypatch.setattr(digest, "poll", lambda c, bid: None)
    with __import__("pytest").raises(read.SpendLimitError):
        _run_main(monkeypatch, tmp_path, _listing("a"), decisions, ["--cap", str(cap)])
    out = tmp_path / "digests" / f"{date.today().isoformat()}.md"
    assert not out.exists() and not out.with_suffix(".json").exists()   # the newsletter step has nothing to send
    assert not (tmp_path / "state" / "digested.json").exists()             # the decisions are read next week


def test_an_estimate_over_the_spending_limit_fails_before_the_batch_and_writes_nothing(monkeypatch, tmp_path):
    client = _FakeClient(n_in=2_000_000)        # $4/M at half price: $4.00 + $0.04 output estimate, over $1
    _cap_run(monkeypatch, tmp_path, client, cap=1)
    assert client.created == []                 # nothing was sent to the model


def test_an_actual_cost_over_the_spending_limit_fails_after_the_batch_and_writes_nothing(monkeypatch, tmp_path):
    client = _FakeClient(n_in=1000, out_tokens=200_000)   # estimate ~$0.04 passes $1; the batch bills $2.00
    _cap_run(monkeypatch, tmp_path, client, cap=1)
    assert len(client.created) == 1


def test_the_default_spending_limit_is_the_workflows():
    wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "weekly.yml").read_text()
    assert digest.DEFAULT_CAP_USD == 5.0
    assert "default: \"5\"" in wf and "inputs.cap || '5'" in wf


# ---- failed calls and fetches (2026-12-06: any failure holds the send; newsletter.py reads the JSON's "llm") ------

DOC = "[[Page 1]]\nThe Commission finds that the agency violated the settlement agreement in this case. " + "word " * 200
BATCH_READING = {"about": "A settlement case.", "headline": "H", "what_happened": "W.", "commission_decision": "modified",
           "discrimination": "found", "relief": "R", "not_stated": [],
           "points": [{"point": "P", "quote": "The Commission finds that the agency violated the settlement agreement",
                       "page": 1}]}


class _BatchClient:
    """One result per request, in order: "succeeded" (a usable reading), "truncated" (succeeded, but stopped at
    max_tokens), or "errored"/"expired"/"canceled"."""

    def __init__(self, *kinds):
        from types import SimpleNamespace as NS
        msg = NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps(BATCH_READING))],
                 usage=NS(input_tokens=1000, output_tokens=100))
        cut = NS(stop_reason="max_tokens", content=[], usage=msg.usage)
        err = NS(type="error", error=NS(type="overloaded_error", message="Overloaded"))

        def result(kind):
            if kind in ("succeeded", "truncated"):
                return NS(type="succeeded", message=msg if kind == "succeeded" else cut)
            return NS(type=kind, error=err)
        self.messages = NS(count_tokens=lambda **kw: NS(input_tokens=1000),
                           batches=NS(create=lambda requests: NS(id="batch-1"),
                                      results=lambda bid: [NS(custom_id=f"read-{i}", result=result(k))
                                                           for i, k in enumerate(kinds)]))


def _read_run(monkeypatch, tmp_path, client, text_of, names=("a", "b")):
    from datetime import date
    import read
    decisions = [{**row(n, found=True), "url": f"https://x/{n}.pdf", "first_seen": "2026-11-05"} for n in names]
    monkeypatch.setattr(read, "make_client", lambda: client)
    monkeypatch.setattr(digest, "decision_text", text_of)
    monkeypatch.setattr(digest, "poll", lambda c, bid: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-used")
    assert _run_main(monkeypatch, tmp_path, _listing(*names), decisions) == 0
    out = tmp_path / "digests" / f"{date.today().isoformat()}.json"
    state = tmp_path / "state" / "digested.json"
    assert not state.exists()   # digest.py itself never marks: the workflow does, after the newsletter step succeeded
    data.mark_digested(out, state)   # what that workflow step runs; a held digest lists no files, so nothing is written
    return json.loads(out.read_text()), (json.loads(state.read_text()) if state.exists() else None)


def test_every_call_worked_records_no_failure_and_marks_the_files(monkeypatch, tmp_path):
    d, state = _read_run(monkeypatch, tmp_path, _BatchClient("succeeded", "succeeded"), lambda url: DOC)
    assert d["llm"]["failed"] == 0 and d["llm"]["calls"] == 2 and len(d["results"]) == 2
    assert state["digested_urls"] == ["https://x/a.pdf", "https://x/b.pdf"]


def test_an_errored_expired_or_canceled_batch_result_is_a_failure_and_marks_nothing(monkeypatch, tmp_path):
    for kind in ("errored", "expired", "canceled"):
        (tmp_path / kind).mkdir()
        d, state = _read_run(monkeypatch, tmp_path / kind, _BatchClient("succeeded", kind), lambda url: DOC)
        assert d["llm"]["failed"] == 1 and f"batch result {kind}" in d["llm"]["failures"][0], kind
        assert d["unread"] == {"https://x/b.pdf": f"model request {kind}"} and len(d["results"]) == 1
        assert state is None   # nothing marked digested: a rerun or next week's run reads them again


def test_unusable_output_for_the_only_pick_is_a_refusal_over_the_share_and_holds(monkeypatch, tmp_path):
    # one of one pick: 100% of the items, so the send is held (and nothing is marked)
    d, state = _read_run(monkeypatch, tmp_path, _BatchClient("truncated"), lambda url: DOC, names=("a",))
    assert d["llm"]["failed"] == 0 and d["llm"]["items"] == 1 and "max_tokens" in d["llm"]["item_failures"][0]
    assert d["llm"]["problems"] and state is None


def test_one_unusable_answer_among_several_picks_is_logged_not_held(monkeypatch, tmp_path):
    d, state = _read_run(monkeypatch, tmp_path, _BatchClient("succeeded", "succeeded", "truncated"), lambda url: DOC,
                         names=("a", "b", "c"))
    assert d["llm"]["problems"] == [] and d["llm"]["items"] == 3
    assert len(d["llm"]["notes"]) == 1 and "https://x/c.pdf" in d["llm"]["notes"][0]
    assert d["unread"]["https://x/c.pdf"].startswith("model output unusable")
    assert state is not None   # the email goes out listing it as not read, so the files are marked


def test_a_failed_fetch_is_an_item_failure_and_a_scan_is_not_a_failure(monkeypatch, tmp_path):
    def text_of(url):
        if url.endswith("c.pdf"):
            raise TimeoutError("timed out")
        return DOC
    (tmp_path / "net").mkdir()
    d, state = _read_run(monkeypatch, tmp_path / "net", _BatchClient("succeeded", "succeeded"), text_of,
                         names=("a", "b", "c"))
    assert d["llm"]["failed"] == 0 and "TimeoutError" in d["llm"]["item_failures"][0] and d["llm"]["problems"] == []
    assert state is not None

    def scan(url):
        if url.endswith("b.pdf"):
            raise ValueError("only 12 words of text (a scan with no text layer?)")
        return DOC
    (tmp_path / "scan").mkdir()
    d, state = _read_run(monkeypatch, tmp_path / "scan", _BatchClient("succeeded"), scan)
    assert d["llm"]["item_failures"] == [] and "scan" in d["unread"]["https://x/b.pdf"] and state is not None


def test_more_than_half_of_the_picks_failing_holds_and_marks_nothing(monkeypatch, tmp_path):
    def text_of(url):
        if not url.endswith("a.pdf"):
            raise TimeoutError("timed out")
        return DOC
    d, state = _read_run(monkeypatch, tmp_path, _BatchClient("succeeded"), text_of, names=("a", "b", "c"))
    assert len(d["llm"]["item_failures"]) == 2 and d["llm"]["problems"] and d["llm"]["notes"] == [] and state is None


def test_a_crashed_quote_check_is_our_failure_and_holds(monkeypatch, tmp_path):
    def crash(*a, **k):
        raise RuntimeError("check bug")
    monkeypatch.setattr(digest, "check", crash)
    d, _ = _read_run(monkeypatch, tmp_path, _BatchClient("succeeded", "succeeded"), lambda url: DOC, names=("a", "b", "c")[:2])
    assert len(d["llm"]["failures"]) == 2 and d["llm"]["item_failures"] == [] and d["llm"]["problems"]   # our code broke: holds


def test_one_crashed_quote_check_among_several_picks_still_holds(monkeypatch, tmp_path):
    calls = []
    def crash_once(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("check bug")
        return []
    monkeypatch.setattr(digest, "check", crash_once)
    d, _ = _read_run(monkeypatch, tmp_path, _BatchClient("succeeded", "succeeded", "succeeded"), lambda url: DOC, names=("a", "b", "c"))
    assert len(d["llm"]["failures"]) == 1 and "quote check" in d["llm"]["failures"][0] and d["llm"]["problems"]


def test_the_client_is_built_through_topic_mail_anthropic_client(monkeypatch):
    import read, topic_mail
    seen = {}
    monkeypatch.setattr(topic_mail, "anthropic_client", lambda **kw: seen.update(kw) or "client")
    monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "ws_1")
    assert read.make_client() == "client"
    assert seen["default_headers"] == {"anthropic-workspace-id": "ws_1"}


def test_audit_does_not_append_its_line_twice_on_a_second_run(monkeypatch, tmp_path):
    import json
    d = tmp_path / "2026-11-09.json"
    d.write_text(json.dumps({"results": {"u": {}}}))
    md = tmp_path / "2026-11-09.md"
    md.write_text("# digest\n")
    monkeypatch.setattr(audit, "audit", lambda raw: ("text", {"wrong_page": 0, "not_found": 0, "errors": 0}))
    monkeypatch.setattr(audit, "summary_line", lambda stats: "Audit: all ok.")
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    for _ in range(2):
        monkeypatch.setattr("sys.argv", ["audit.py", str(d), "--append-to", str(md)])
        assert audit.main() == 0
    assert md.read_text().count("Proof:") == 1


# ---- silent failures (2026-12-05): a stalled collector, quiet weeks, marking after the email ----

from datetime import datetime, timedelta, timezone  # noqa: E402

NOW = datetime(2026, 12, 7, 11, tzinfo=timezone.utc)


def _commits(*pairs):
    return lambda: [{"title": t, "date": d} for t, d in pairs]


def test_collector_with_a_listing_update_in_the_last_days_is_fresh():
    ok = _commits(("Update listing 2026-12-06: 0 new rows", "2026-12-06T19:00:00.000Z"))
    assert data.collector_problems(NOW, fetch=ok) == []


def test_a_recrawl_commit_also_counts_as_the_collector_running():
    ok = _commits(("Add extracted fields for 1 files", "2026-12-06T19:00:00.000Z"),
                  ("Recrawl progress: page 500", "2026-12-06T10:00:00.000Z"))
    assert data.collector_problems(NOW, fetch=ok) == []


def test_collector_with_no_listing_update_for_days_is_stalled_even_if_other_commits_are_new():
    stale = _commits(("Add extracted fields for 1 files", "2026-12-06T19:00:00.000Z"),
                     ("Update listing 2026-12-01: 0 new rows", "2026-12-01T19:00:00.000Z"))
    p = data.collector_problems(NOW, fetch=stale)
    assert len(p) == 1 and "stalled" in p[0] and "5 days" in p[0]


def test_no_listing_commit_at_all_and_an_unreachable_api_are_problems_not_fresh():
    assert data.collector_problems(NOW, fetch=_commits(("Add data/files-1.parquet", "2026-12-06T19:00:00.000Z")))

    def down():
        raise OSError("HF unreachable")
    assert "couldn't check" in data.collector_problems(NOW, fetch=down)[0]


def test_quiet_week_with_a_stalled_collector_fails_instead_of_returning_green(monkeypatch, tmp_path):
    monkeypatch.setattr(data, "collector_problems", lambda *a, **k: ["the collector's last listing update was long ago"])
    assert _run_main(monkeypatch, tmp_path, _listing("a"), []) == 3                # nothing extracted: a quiet week
    monkeypatch.setattr(data, "collector_problems", lambda *a, **k: [])
    assert _run_main(monkeypatch, tmp_path / "ok", _listing("a"), []) == 0         # same week, collector healthy


def test_same_day_rerun_of_a_quiet_week_still_checks_the_collector(monkeypatch, tmp_path):
    assert _run_main(monkeypatch, tmp_path, _listing("a"), []) == 0                # writes NOTHING NEW
    monkeypatch.setattr(data, "collector_problems", lambda *a, **k: ["stalled"])
    assert _run_main(monkeypatch, tmp_path, _listing("a"), []) == 3                # the existing file doesn't skip the check


def test_mark_digested_is_idempotent_and_a_held_digest_marks_nothing(tmp_path):
    f, state = tmp_path / "2026-12-07.json", tmp_path / "state" / "digested.json"
    f.write_text(json.dumps({"mark_digested": ["https://x/b.pdf", "https://x/a.pdf"]}))
    assert data.mark_digested(f, state) == 2 and data.mark_digested(f, state) == 2
    s = json.loads(state.read_text())
    assert s["digested_urls"] == ["https://x/a.pdf", "https://x/b.pdf"] and s["last_digest"] == "2026-12-07"
    f.write_text(json.dumps({"mark_digested": []}))
    assert data.mark_digested(f, state) == 0 and data.mark_digested(tmp_path / "none.json", state) == 0
    assert json.loads(state.read_text()) == s
