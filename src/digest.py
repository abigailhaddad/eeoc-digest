"""The weekly run: new decisions -> counts -> picks -> one Opus batch -> verify -> digest.

  1. New = files first listed after the baseline and not yet digested (data.new_batch).
  2. Counts come straight from the extracted fields (stats.py); no model involved.
  3. Picks: a fixed rule on those fields, capped at --k (pick.py).
  4. Fetch each pick's text, count tokens (free); an estimate above --cap stops the run (exit nonzero, nothing
     written or sent), and so does an actual batch cost above --cap.
  5. One Message Batch (50% price): one read per pick.
  6. Verify every quote against its document and page; compare the model's reading of
     "was discrimination found" with the extracted field.
  7. Write digests/<date>.md and .json. The files it read are listed in the JSON ("mark_digested", empty when the send is
   held); the workflow marks them digested (src/mark_digested.py) only after the newsletter step succeeded.

A quiet week ("NOTHING NEW") ends through topic_mail.quiet_exit after a freshness check on the collector
(data.collector_problems): a collector that stopped looks exactly like a week with nothing posted, so with no
daily listing update from it in 3 days the run fails (exit 3). On a week with new files a stale collector only warns.

Failures (owner's rule, revised 2026-12-05), recorded in one topic_mail.LLMCheck:
- A model call that failed (a batch result that is errored, expired or canceled; a missing ANTHROPIC_API_KEY) holds
  the send: llm.failed. So does a quote check that crashed (our own code breaking, not the pick's fault).
- One pick that broke on its own is an item failure and holds nothing by itself: a pick whose text couldn't be fetched
  (llm.item_failed), a response the model gave no usable answer for (refusal, truncation, invalid JSON: llm.refused). It is listed in the digest as not read, goes out as a code-only
  line, and is logged in the JSON ("llm": item_failures, notes). The items are the picks the run tried to read
  (llm.items(len(picks))); more than half failing holds the send.
The digest JSON carries the check's summary ("llm"), which newsletter.py reads. A held run (a failed call, or more than half the picks failing) doesn't mark
its files digested, so a rerun or next week's run reads them again; a run with only item failures under the share
does mark them (the email said which were not read). A pick that is a scan with no text layer, or a file type that
isn't read, is not a failure: text.decision_text rejects it the same way every time. Failing to load the listing or
decisions at all (data.load_remote) raises and ends the run before any digest or email.

The GitHub issue (email) is created by the workflow from the digest file.
Usage: python src/digest.py [--k 8] [--cap 5] [--dry-run] [--no-read]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from anthropic.types.message_create_params import MessageCreateParamsNonStreaming  # noqa: E402
from anthropic.types.messages.batch_create_params import Request  # noqa: E402
from topic_mail import LLMCheck, quiet_exit, retry_waited  # noqa: E402

import data  # noqa: E402
import pick as picker  # noqa: E402
import read  # noqa: E402
import stats as statsmod  # noqa: E402
from text import decision_text  # noqa: E402
from verify import check  # noqa: E402

MODEL, EFFORT = read.CONFIG["model"], read.CONFIG["effort"]   # config/eeoc.yaml
EST_OUTPUT_PER_REQUEST = 4000
# --cap default, USD per run (the batch's estimate up front, and its actual cost after). Evidence (2026-12-01): the only
# run that has read decisions, 2026-11-08 (Actions run 42527698548, 8 decisions, 72,274 input tokens), estimated
# $0.46 and cost $0.29 (digests/2026-11-08.json); every later run through 2026-12-01 had nothing new. At most
# decisions_read_per_week (8) are read, so spend grows only with decision length: $5 is ~11x that estimate and would
# take ~8 decisions averaging ~300k input tokens. Was $3 until 2026-12-01.
DEFAULT_CAP_USD = 5.0
FIELDS_FOR_EMAIL = ("basis_disability", "basis_reprisal", "basis_race", "basis_sex", "basis_age",
                    "issue_non_selection_or_promotion", "issue_performance_appraisal")
DIGESTS = ROOT / "digests"


def poll(client, batch_id: str, max_hours: float = 3.0):
    deadline = time.time() + max_hours * 3600
    while True:
        b = client.messages.batches.retrieve(batch_id)
        if b.processing_status == "ended":
            return b
        if time.time() > deadline:
            raise TimeoutError(f"batch {batch_id} not finished after {max_hours} h")
        print(f"  batch {b.processing_status}: {b.request_counts.processing} processing", flush=True)
        time.sleep(60)


def yesno(v) -> str:
    return {True: "yes", False: "no"}.get(v, "unknown")


def link(url: str) -> str:
    return urllib.parse.quote(url, safe=":/%")


def numbers_of(row: dict) -> str:
    n = row.get("numbers")
    return ", ".join(n) if isinstance(n, (list, tuple)) else (n or "")


def disagreement(row: dict, reading: dict) -> str:
    """Extraction vs the model's reading of the decision, on the one field both record."""
    ext, got = row.get("discrimination_found"), reading["discrimination"]
    if ext is True and got != "found":
        return f"extracted field says discrimination was found; reading the decision says '{got}'"
    if ext is False and got == "found":
        return "extracted field says no discrimination was found; reading the decision says 'found'"
    return ""


def plain_list(items: list[str]) -> str:
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def pct(c: int, n: int) -> str:
    return f"{c / n:.1%}"


def posted_in_prose(st: dict) -> list[str]:
    """The batch's counts as two short paragraphs. Every number comes from stats.summarize."""
    n, n_all = st["n"], st["n_all"]
    (a1, c1), rest = st["agencies"][0], st["agencies"][1:3]
    lead = f"{a1} accounted for {c1} of the {n} decisions"
    if rest:
        lead += ", followed by " + plain_list([f"{a} ({c})" for a, c in rest])
    lead += f"; {st['n_agencies']} {'agency' if st['n_agencies'] == 1 else 'agencies'} in all."
    bases = plain_list([f"{b} in {c}" for b, c in st["bases"]])
    out = [f"{lead} Bases cited, counting each decision under every basis it cites: {bases}."]
    o = {label: (c, c_all) for label, c, c_all in st["outcomes"]}
    found, changed, relief = (o[k] for k in ("a finding of discrimination", "the Commission changed the result under review",
                                             "the complainant got relief"))
    out.append(f"A finding of discrimination appears in {found[0]} of the {n} ({pct(found[0], n)}), against {pct(found[1], n_all)} "
               f"across all {n_all:,} decisions since 2025. The Commission changed the result under review in {changed[0]} "
               f"({pct(changed[0], n)}, against {pct(changed[1], n_all)}), and the complainant got relief in {relief[0]} "
               f"({pct(relief[0], n)}, against {pct(relief[1], n_all)}). Telework came up in {st['telework']}.")
    return out


def render(today, batch, st, picks, n_scoring, results, unread, cost, k) -> str:
    L = [f"# EEOC federal-sector decisions: {today}", ""]
    firsts = sorted(data.day(r["first_seen"]) for r in batch["files"])
    L.append(f"{len(batch['files'])} files posted since the last digest (first listed {firsts[0]}"
             + (f" to {firsts[-1]}" if firsts[-1] != firsts[0] else "") + f"); {st['n']} have extracted fields.")
    if batch["unextracted"]:
        L.append(f"{len(batch['unextracted'])} more were listed but not yet processed by the extraction job, "
                 "so they aren't counted below.")
    L.append("Counts below come from fields a model extracted from each decision, not from a person."
             + (" The decisions summarized under \"Worth reading\" were read in full, and their quotes were checked "
                "against the source by script." if results else ""))
    if st["lag_median"] is not None:
        L.append(f"EEOC posts decisions long after issuing them: the median gap here is {st['lag_median']:.0f} days, "
                 f"and {st['lag_over_year']} of {st['lag_known']} were decided more than a year before posting. "
                 "This digest is about what was posted, not what was decided this week.")
    L += ["", "## What was posted", ""]
    for para in posted_in_prose(st):
        L += [para, ""]
    L.pop()

    if picks:
        L += ["", "## Worth reading", "",
              f"Picked by rule, not by the model: {picker.RULE}. {n_scoring} scored above zero; "
              f"up to {k} are read in full.", ""]
    for i, row in enumerate(picks, 1):
        res = results.get(row["url"])
        head = res["reading"]["headline"] if res else (row.get("file_name") or row["url"])
        L += [f"### {i}. {head}", ""]
        meta = [row.get("agency") or "agency not stated", f"decided {data.day(row.get('decision_date')) or 'date not stated'}",
                f"posted {data.day(batch['listing_by_url'].get(row['url'], {}).get('posted_folder_date'))}"]
        if numbers_of(row):
            meta.append(f"no. {numbers_of(row)}")
        L += [" · ".join(meta) + f" · [decision]({link(row['url'])})", ""]
        if res:
            r = res["reading"]
            L += [r["what_happened"], "", f"Relief: {r['relief']}", ""]
            for p, v in zip(r["points"], res["verification"]):
                flag = "" if v["status"] == "ok" else f" ⚠️ quote {v['status'].replace('_', ' ')}"
                quote = " ".join(p["quote"].split())   # a quote wrapped across PDF lines would break the blockquote
                L += ["", f"{p['point']} (p. {p['page']}){flag}", "", f"> “{quote}”"]
            if r["not_stated"]:
                L += ["", "The decision doesn't say: " + "; ".join(x.strip().rstrip(".") for x in r["not_stated"]) + "."]
            if d := disagreement(row, r):
                L += ["", f"⚠️ {d}."]
        L += ["", "Extracted fields: discrimination found: " + yesno(row.get("discrimination_found"))
              + "; Commission changed result: " + yesno(row.get("commission_changed_result"))
              + "; relief: " + yesno(row.get("complainant_got_relief")) + "."]
        if row["url"] in unread:
            L += ["", f"Not read: {unread[row['url']]}."]
        L.append("")
    if n_scoring > len(picks):
        L += ["", f"{n_scoring - len(picks)} more scored above zero and were not picked (the cap is {k})."]
    L += ["", "---", f"Model: {MODEL} (batch, effort {EFFORT}). Cost this run: ${cost:.2f}."]
    return "\n".join(L) + "\n"


def pick_row(row: dict, batch: dict, results: dict) -> dict:
    res = results.get(row["url"])
    return {"url": row["url"], "agency": row.get("agency"), "numbers": numbers_of(row),
            "decision_date": data.day(row.get("decision_date")),
            "posted": data.day(batch["listing_by_url"].get(row["url"], {}).get("posted_folder_date")),
            "discrimination_found": row.get("discrimination_found"),
            "commission_changed_result": row.get("commission_changed_result"),
            "complainant_got_relief": row.get("complainant_got_relief"),
            # for the email's code-only line about the case (newsletter.fields_line)
            "fields": [k for k in FIELDS_FOR_EMAIL if row.get(k) is True], "telework": row.get("theme_telework") is True,
            "disagreement": disagreement(row, res["reading"]) if res else ""}


def other_rows(batch: dict, picks: list[dict], results: dict, k: int) -> list[dict]:
    """In a thin week (at most k decisions in all), every decision that wasn't picked, so the email can list it with
    a link; nothing in a bigger week. Newest decision first."""
    if len(batch["decisions"]) > k:
        return []
    picked = {p["url"] for p in picks}
    rows = [pick_row(r, batch, results) for r in batch["decisions"] if r["url"] not in picked]
    return sorted(rows, key=lambda r: (r["decision_date"], r["url"]), reverse=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=read.CONFIG["decisions_read_per_week"], help="most decisions to read in full")
    ap.add_argument("--cap", type=float, default=DEFAULT_CAP_USD,
                    help="spending limit in USD: an estimate or actual cost above it stops the run, nothing sent")
    ap.add_argument("--dry-run", action="store_true", help="count tokens and cost, submit nothing")
    ap.add_argument("--no-read", action="store_true", help="counts and picks only; no model, nothing marked digested")
    ap.add_argument("--no-mark", action="store_true", help="do not mark files digested (for test runs)")
    ap.add_argument("--state", type=Path, default=data.STATE,
                    help="state file listing the files already digested (another path for test runs)")
    ap.add_argument("--out-dir", type=Path, default=DIGESTS, help="where the digest .md and .json go")
    args = ap.parse_args()

    today = date.today().isoformat()
    listing, decisions = data.load_remote()
    state = data.load_state(args.state)
    batch = data.new_batch(listing, decisions, state)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"{today}.md"
    stale = data.collector_problems()   # before anything can end the run as "quiet"
    if not batch["files"] or not batch["decisions"]:
        if out.exists():   # a rerun the same day must not overwrite that day's real digest
            print(f"{out.name} already exists; leaving it")
            return quiet_exit(stale, "eeoc-digest")
        note = ("no files were listed since the last digest." if not batch["files"] else
                f"{len(batch['files'])} files were listed since the last digest but none has extracted fields yet; "
                "they will be counted once the extraction job reaches them.")
        out.write_text(f"NOTHING NEW: {note}\n", encoding="utf-8")
        print("nothing new:", note)
        return quiet_exit(stale, "eeoc-digest")
    for s_ in stale:
        print(f"WARNING collector may be stale: {s_}", file=sys.stderr)

    st = statsmod.summarize(batch["decisions"], decisions, batch["listing_by_url"])
    picks, n_scoring = picker.pick(batch["decisions"], args.k)
    print(f"{len(batch['files'])} new files, {st['n']} extracted; {n_scoring} score above zero, reading {len(picks)}")

    llm = LLMCheck()   # newsletter.py reads the summary: a failed call holds the send; one failed pick doesn't
    llm.items(len(picks))   # the denominator for "more than half of the picks failed"
    texts, unread = {}, {}
    if not args.no_read:
        for row in picks:
            try:
                texts[row["url"]] = decision_text(row["url"])
            except ValueError as e:  # a scan or a file type that isn't read: the same every run, not a failure
                unread[row["url"]] = str(e)
            except Exception as e:  # a fetch that failed for this one pick: listed in the digest, not a hold
                unread[row["url"]] = str(e)
                llm.item_failed(f"text of {row['url']}", e)

    results, cost = {}, 0.0
    if texts and not args.no_read:
        client = read.make_client()
        reqs = {f"read-{i}": (row, read.build_request(row, texts[row["url"]], MODEL, EFFORT))
                for i, row in enumerate(r for r in picks if r["url"] in texts)}
        n_in = sum(read.count_input_tokens(client, q) for _, q in reqs.values())
        pin, pout = read.PRICES[MODEL]
        est = (n_in * pin + len(reqs) * EST_OUTPUT_PER_REQUEST * pout) / 1e6 * 0.5
        print(f"{len(reqs)} requests, {n_in:,} input tokens; estimated batch cost ${est:.2f} (cap ${args.cap:.2f})")
        if est > args.cap:   # before the batch: nothing is spent, written, committed or sent
            raise read.SpendLimitError(f"estimated batch cost ${est:.2f} is over this run's ${args.cap:.2f} spending "
                                       "limit; nothing was sent to the model and no digest or email is written")
        if args.dry_run:
            return 0
        b = client.messages.batches.create(requests=[
            Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**q)) for cid, (_, q) in reqs.items()])
        print("batch", b.id, flush=True)
        poll(client, b.id)
        for res in client.messages.batches.results(b.id):
            row = reqs[res.custom_id][0]
            if res.result.type != "succeeded":   # errored, expired or canceled: a failed API call, holds the send
                unread[row["url"]] = f"model request {res.result.type}"
                err = getattr(getattr(res.result, "error", None), "error", None)
                llm.failed(f"read {row['url']}", f"batch result {res.result.type}"
                           + (f": {getattr(err, 'message', err)}" if err else ""))
                continue
            cost += read.batch_cost(res.result.message, MODEL)   # billed whatever happens next, usable or not
            try:
                r = read.parse_message(res.result.message, MODEL)
            except Exception as e:
                unread[row["url"]] = f"model output unusable: {e}"   # a refusal, truncation or invalid JSON
                llm.refused(f"read {row['url']}", f"{type(e).__name__}: {e}")
                continue
            try:
                r["verification"] = check(texts[row["url"]], [{"quote": p["quote"], "page": p["page"]}
                                                              for p in r["reading"]["points"]])
            except Exception as e:   # the check crashed (not a quote it rejected): this pick's reading is lost
                unread[row["url"]] = f"quote check failed: {type(e).__name__}: {e}"
                llm.failed(f"quote check {row['url']}", e)   # our own code broke: that is on us, so it holds
                continue
            llm.ok()
            results[row["url"]] = r
        if cost > args.cap:   # the running tally: the batch is paid for, but nothing is written, committed or sent
            raise read.SpendLimitError(f"this run's batch cost ${cost:.2f}, over its ${args.cap:.2f} spending limit "
                                       f"(estimated ${est:.2f}); no digest or email is written")
    elif args.dry_run:
        return 0

    # a failed call, a cap or past half the picks failing holds the email; the files stay unread so a rerun or next
    # week's run reads them again (a missing key alone doesn't stop the marking: no pick was sent to the model)
    held = bool(llm.failures or llm.capped_items or llm.sources_down or llm.items_over_share)
    md = render(today, batch, st, picks, n_scoring, results, unread, cost, args.k)
    out.write_text(md, encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(
        {"results": results, "unread": unread, "cost_usd": round(cost, 4),
         "stats": st, "picks": [p["url"] for p in picks],
         # what the newsletter (newsletter.py) needs about each pick, so it never re-reads the dataset
         "pick_rows": [pick_row(p, batch, results) for p in picks],
         "other_rows": other_rows(batch, picks, results, args.k),
         "first_seen_min": min(data.day(r["first_seen"]) for r in batch["files"]),
         "first_seen_max": max(data.day(r["first_seen"]) for r in batch["files"]),
         "n_files": len(batch["files"]), "n_unextracted": len(batch["unextracted"]),
         "n_scoring": n_scoring,
         # the files this digest covered: marked digested by the workflow once the email step succeeded (not held)
         "mark_digested": [] if (held or args.no_read or args.no_mark) else sorted({r["url"] for r in batch["decisions"]}),
         "llm": {**llm.summary(), "notes": llm.notes, "problems": llm.problems,
                 "retry_waited_s": round(retry_waited(), 1)}}, indent=1, ensure_ascii=False, default=str))
    if llm.notes:
        print(f"{len(llm.notes)} pick(s) not read, under the share that holds a send: " + " | ".join(llm.notes),
              file=sys.stderr)
    if held:
        print("not marking files digested: " + "; ".join(llm.problems), file=sys.stderr)
    print(f"wrote {out.name}; cost ${cost:.2f}; unread: {len(unread)}; failed calls: {len(llm.failures)}; failed picks: {len(llm.item_failures)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
