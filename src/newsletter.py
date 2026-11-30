"""Turn a week's digest into the EEOC email of the Federal Data Stories newsletter.

    python src/newsletter.py digests/2026-11-30.json --mode dry-run --out out/

Every word of the email is in config/eeoc.yaml (text:), apart from the footer line, which is topic-mail's. Reads the
digest JSON (digest.py) and the audit JSON (audit.py, digests/proof/<date>.json) and writes a short email: a lead
with at most one number, one bullet per picked decision (agency, date, one line on what the case was about, the
outcome sentence(s), a link to the decision), an "Unusual this week" list only when a rate is far from the all-decisions rate, and one footer
line (topic-mail's footer()). No quotes.

The outcome (fixed wording, from fields only): what the Commission did (affirmed, reversed, modified, remanded,
dismissed, granted or denied reconsideration) comes from Claude's reading (commission_decision, a fixed list) and is
used only if it agrees with the dataset's commission_changed_result, which a different model extracted; otherwise
the sentence says only whether the Commission changed the result under review. The discrimination sentence comes
from the dataset's discrimination_found and is left out when Claude's reading disagrees with it.

The line on what the case was about (since 2026-11-29, before the outcome; the verbatim quote is no longer used):
- Claude's `about` sentence (read.py asks for one of at most MAX_ABOUT_WORDS words), or for a digest read before
  that field existed, the first sentence of its what_happened. Used only if every check passes
  (candidate_problems): verify.line_problems against the decision's text (the word limit; every number and every
  capitalized word after the first must appear in the decision), none of its numbers on the audit's list of
  numbers a second extraction couldn't find (audit.py), the privacy check, no quotation marks, and no he/she,
  hype or reader advice. Claude's headline and its points are never used.
- otherwise a code-only line from the extracted fields (fields_line: the bases the complainant alleged and the
  issues flagged), so a case is never dropped. The run log (out/<week>_eeoc.log.json) says which was used and why.
- privacy: no complainant pseudonym (read from the decision's caption), no state name, and no city that
  the decision names next to a state. Agencies are named; people and places are not.
- style (the whole email, refused if it fails): at most one number in the lead; no digits in headings
  and none in the subject apart from the dates; no he/she, hype or reader advice; no double quotation marks;
  the footer is the last line and the only mention of Claude.

--mode dry-run (default) writes out/<week>_eeoc.md only. draft saves a Buttondown draft; send sends to
the topic's subscribers (topic-mail). --example labels the draft "[Example]" with its own edition id so
it never counts as the week's edition; with --preview-to it emails a test copy to that address only.
A real send also writes posts/eeoc/<week>.md for the hub.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402
import topic_mail  # noqa: E402
from topic_mail import how_url, posts  # noqa: E402

T = yaml.safe_load((ROOT / "config" / "eeoc.yaml").read_text(encoding="utf-8"))["text"]   # every word of the email
TOPIC, SLUG = T["tag"], "eeoc"
METHODS_URL = how_url(SLUG)
REPO = "https://github.com/abigailhaddad/eeoc-digest"   # the one place the repo URL is written


def footer(has_picks: bool) -> str:
    """The last line, and the only one about how the email is made (topic-mail's footer; what Claude and code do is
    on the methods page). "Written with Claude." only in a week with a decision Claude read."""
    return topic_mail.footer(METHODS_URL, REPO, claude=has_picks)

STATES = ["Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "Florida",
          "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
          "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska",
          "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio",
          "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee",
          "Texas", "Utah", "Vermont", "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming",
          "District of Columbia", "Puerto Rico", "Guam", "Virgin Islands", "American Samoa"]
ABBR = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK "
        "OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR GU VI").split()
STATE_RE = re.compile(r"\b(" + "|".join(STATES) + r")\b")
CITY_RE = re.compile(r"\b([A-Z][A-Za-z.'\-]+(?:[ \t]+[A-Z][A-Za-z.'\-]+){0,2}),[ \t]*(?:" + "|".join(STATES)
                     + r"|" + "|".join(ABBR) + r")\b")
NOT_CITIES = {"Box", "Commission", "Agency", "Complainant", "Inc", "Inc.", "U.S.", "Department"}

PRONOUN = re.compile(r"\b(he|she|him|her|his|hers|himself|herself)\b", re.I)
HYPE = re.compile(r"\b(landmark|sweeping|historic|dramatic(?:ally)?|unprecedented|striking(?:ly)?|game-?changer|"
                  r"stunning|shocking|remarkabl[ey]|notabl[ey]|groundbreaking|must-read|explosive)\b|!", re.I)
ADVICE = re.compile(r"\b(you|your|readers?|subscribers?|worth (?:reading|watching|noting|following)|keep an eye|"
                    r"stay tuned|watch for|look out)\b", re.I)
NUMBER = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")
DATE_IN_SUBJECT = re.compile(r"[A-Z][a-z]{2} \d{1,2}(?:–\d{1,2})?(?: – [A-Z][a-z]{2} \d{1,2})?, \d{4}")


# ---------- dates ----------

def edition_week(d: dict) -> dt.date:
    """The Monday of the week the newest file in the batch was first listed. A Monday run covers the
    Monday-Sunday week before it, so this is that week."""
    last = dt.date.fromisoformat(d["first_seen_max"])
    return last - dt.timedelta(days=last.weekday())


def short_date(s: str) -> str:
    try:
        x = dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        return ""
    return f"{x:%b} {x.day}, {x.year}"


def short_week(start: dt.date) -> str:
    end = start + dt.timedelta(days=6)
    return (f"{start:%b} {start.day}–{end.day}, {end.year}" if start.month == end.month
            else f"{start:%b} {start.day} – {end:%b} {end.day}, {end.year}")


def subject(week: dt.date) -> str:
    return T["subject"].format(week=short_week(week))


# ---------- privacy ----------

def caption_names(text: str) -> list[str]:
    """The complainant's pseudonym ("Jefferey K.") from the caption before the first "Complainant", as its
    name words (["Jefferey"]). PDF extraction can split a name across lines ("J" / "efferey K.,1"), so the
    caption's lines are joined without spaces before matching. Empty if the caption has no text layer."""
    head = text[:4000]
    i = head.find("Complainant")
    if i < 0:
        return []
    lines = [ln.strip() for ln in head[:i].splitlines()]
    lines = [ln for ln in lines if ln and not re.match(
        r"(\[\[Page|U\.S\. EQUAL|Office of|P\.O\. Box|Washington, DC)", ln)]
    joined = "".join(lines)
    m = re.search(r"([A-Za-z'\- ]+?)\s*([A-Z])\.{0,2}\s*,?\s*\d*\s*$", joined)
    if not m:
        return []
    words = re.findall(r"[A-Z][a-z'\-]+", m.group(1))
    return [w for w in words if len(w) >= 3]


def place_names(text: str) -> set[str]:
    """Cities the decision names next to a state ("Bethesda, Maryland", "Tampa, FL")."""
    out = set()
    for m in CITY_RE.finditer(text):
        city = m.group(1).strip()
        if city not in NOT_CITIES and not city.isupper():
            out.add(city)
    return out


def privacy_problems(s: str, names: list[str], places: set[str]) -> list[str]:
    out = []
    for n in names:
        if re.search(rf"\b{re.escape(n)}\b", s):
            out.append(f"complainant pseudonym {n!r}")
    if m := STATE_RE.search(s):
        out.append(f"state {m.group(0)!r}")
    for p in places:
        if re.search(rf"\b{re.escape(p)}\b", s):
            out.append(f"place {p!r}")
    return out


# ---------- one decision ----------

MAX_ABOUT_WORDS = 25
FIELD_ORDER = ("basis_disability", "basis_reprisal", "basis_race", "basis_sex", "basis_age",
               "issue_non_selection_or_promotion", "issue_performance_appraisal")   # labels: config/eeoc.yaml
QUOTE_MARKS = re.compile(r"[\"“”‘’`]|(?<![A-Za-z])'|(?<![sS])'(?![a-z])")   # agency's and Services' are fine


def first_sentence(s: str) -> str:
    """The first sentence of Claude's what_happened (which the prompt asks to open with what the complainant
    alleged). Splits at a period, ? or ! followed by a space and a capital; abbreviations like U.S. stay whole."""
    s = " ".join((s or "").split())
    m = re.search(r"(?<!\b[A-Z])(?<!\bNo)(?<!\bv)[.?!](?=\s+[A-Z])", s)
    return s[:m.end()] if m else s


def candidate_problems(c: str, text: str, names: list[str], places: set[str], audit_u: dict | None) -> list[str]:
    """Everything that keeps a Claude line out of the email: verify.line_problems against the decision text
    (word limit, numbers and capitalized names present), the second extraction's list of numbers it couldn't find
    (audit.py), the privacy check, no quotation marks, and the email's style rules (no he/she, hype, advice)."""
    from verify import line_problems
    out = line_problems(text, c, MAX_ABOUT_WORDS)
    missing = set((audit_u or {}).get("numbers_missing") or [])
    out += [f"number {t!r} not found by the audit's second extraction" for t in NUMBER.findall(c) if t in missing]
    out += privacy_problems(c, names, places)
    if QUOTE_MARKS.search(c):
        out.append("quotation marks")
    for name, rx in (("pronoun", PRONOUN), ("hype", HYPE), ("advice", ADVICE)):
        if m := rx.search(c):
            out.append(f"{name} {m.group(0)!r}")
    if "Claude" in c or not c.endswith("."):
        out.append("not one plain sentence")
    return out


def fields_line(row: dict) -> str:
    """The code-only line from the extracted fields: the bases the complainant alleged and the issues flagged.
    Used when Claude's line fails a check or the decision wasn't read; never empty, so no case is dropped."""
    labels = T["field_labels"]
    keys = [k for k in FIELD_ORDER if k in (row.get("fields") or [])]
    bases = [labels[k] for k in keys if k.startswith("basis_")]
    issues = [labels[k] for k in keys if k.startswith("issue_")]
    parts = []
    if bases:
        parts.append(T["fields_bases"].format(bases=and_list(bases)))
    if issues:
        parts.append(T["fields_issues"].format(issues=and_list(issues)))
    if row.get("telework"):
        parts.append(T["fields_telework"])
    return " ".join(parts) or T["fields_none"]


def and_list(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + T["and"] + xs[-1]


def about(row: dict, res: dict | None, audit_u: dict | None, text: str | None,
          names: list[str], places: set[str]) -> tuple[str, list[str]]:
    """(the one line on what the case was about, notes on what was held back). Claude's `about` line, else the
    first sentence of its what_happened, whichever first passes every check; otherwise the code-only line."""
    notes = []
    if not res:
        notes.append("line: decision not read")
    elif text is None:
        notes.append("line: decision text unavailable for the checks")
    else:
        r = res["reading"]
        for label, c in (("about", r.get("about")), ("what_happened", first_sentence(r.get("what_happened", "")))):
            c = " ".join((c or "").split())
            if not c:
                continue
            probs = candidate_problems(c, text, names, places, audit_u)
            if not probs:
                return c, notes
            notes.append(f"line: Claude's {label} not used: " + "; ".join(probs))
    line = fields_line(row)
    if p := privacy_problems(line, names, places):   # fixed wording and field labels; a failure here is a bug
        notes.append("fields line: " + "; ".join(p))
        line = T["about_held_back"]
    return line, notes


# what the Commission did, from Claude's reading (a fixed list), and whether that means the result changed
DISPOSITION_CHANGES = {"affirmed_agency": False, "reversed_agency": True, "modified": True, "remanded": True,
                       "dismissed": False, "reconsideration_granted": True, "reconsideration_denied": False}
DISPOSITION = {k: (T["dispositions"][k], changes) for k, changes in DISPOSITION_CHANGES.items()}   # wording: config/eeoc.yaml
LEAVES_IN_PLACE = {"affirmed_agency", "reconsideration_denied"}


def outcome(row: dict, reading: dict | None) -> tuple[str, list[str]]:
    """(the outcome sentence(s), notes on anything left out). Fixed wording filled from fields only."""
    notes = []
    changed = row.get("commission_changed_result")
    kind = (reading or {}).get("commission_decision")
    disp = None
    if kind in DISPOSITION and DISPOSITION[kind][1] == changed:
        disp = DISPOSITION[kind][0]
    else:
        if kind:
            notes.append(f"disposition: Claude's '{kind}' not used (no fixed wording, or it disagrees with commission_changed_result={changed})")
        disp = {True: T["changed"], False: T["not_changed"]}.get(changed)
        kind = None
    found = row.get("discrimination_found") is True
    if found and row.get("disagreement"):
        notes.append(f"discrimination: {row['disagreement']}")
        found = False
    if disp and found and kind in LEAVES_IN_PLACE:
        return disp[:-1] + T["finding_left_in_place"], notes
    parts = [x for x in (disp, T["discrimination_found"] if found else None) if x]
    return (" ".join(parts) or T["no_outcome"]), notes


def bullet(row: dict, res: dict | None, audit_u: dict | None, text: str | None) -> tuple[list[str], dict]:
    """(markdown lines, log). The log says which line was used and why anything was held back."""
    log = {"url": row["url"], "held_back": []}
    names = caption_names(text) if text else []
    places = place_names(text) if text else set()
    log["pseudonym_words"] = len(names)
    line, notes = about(row, res, audit_u, text, names, places)
    log["held_back"] += notes
    out, notes = outcome(row, res["reading"] if res else None)
    log["held_back"] += notes
    if p := privacy_problems(out, names, places):   # fixed wording; a failure here is a bug
        log["held_back"].append("outcome: " + "; ".join(p))
        out = T["outcome_held_back"]
    label = T["link_numbered"].format(numbers=row["numbers"]) if row.get("numbers") else T["link_unnumbered"]
    link = f"[{label}]({row['url'].replace(' ', '%20')})"
    when = short_date(row.get("decision_date"))
    lead = f"- **{row.get('agency') or T['agency_not_stated']}**" + (T["decided"].format(date=when) if when else "") + ": "
    log["line"] = line
    log["line_from_claude"] = bool(res) and line not in (fields_line(row), T["about_held_back"])
    log["outcome"] = out
    return [lead + line + " " + out + " " + link], log


# ---------- the batch ----------

def notable(st: dict) -> list[str]:
    """Rates far from the all-decisions rate: at least 3 and at least double what the overall rate predicts,
    or under half of a prediction of 5 or more. Empty most weeks, and then the section is left out."""
    n, n_all = st["n"], st["n_all"]
    rows = [(label, c, c_all) for label, c, c_all in st.get("outcomes", [])]
    if "telework_all" in st:
        rows.append((T["unusual_telework"], st["telework"], st["telework_all"]))
    for (label, c), (_, c_all) in zip(st.get("bases", []), st.get("bases_all", [])):
        rows.append((T["unusual_basis"].format(basis=label), c, c_all))
    out = []
    for label, c, c_all in rows:
        if not n or not n_all:
            continue
        exp = c_all / n_all * n
        if (c >= 3 and c >= 2 * exp) or (exp >= 5 and c <= exp / 2):
            what = label[0].upper() + label[1:]
            out.append(T["unusual_line"].format(what=what, c=c, n=n, rate=f"{c_all / n_all:.0%}", n_all=f"{n_all:,}"))
    return out


def lead(d: dict, week: dt.date) -> str:
    st = d["stats"]
    when = T["lead_this_week"] if d["first_seen_min"] >= week.isoformat() else T["lead_since_last"]
    picks = d.get("pick_rows") or []
    capped = d.get("n_scoring", 0) > len(picks)   # say so up front when the cap left some out
    tail = (T["lead_picks_capped"] if capped else T["lead_picks"]) if picks else T["lead_no_picks"]
    return T["lead"].format(n=st["n"], when=when) + tail


def style_problems(subj: str, body: str, has_picks: bool, quotes_used: bool) -> list[str]:
    out = []
    if re.search(r"\d", DATE_IN_SUBJECT.sub("", subj)):
        out.append(f"subject has a number besides the dates: {subj!r}")
    paras = body.split("\n\n")
    if len(NUMBER.findall(paras[0])) > 1:
        out.append("lead has more than one number")
    prose = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith(">"))
    prose = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", prose)   # link targets aren't prose
    for ln in body.splitlines():
        if ln.startswith("#") and re.search(r"\d", ln):
            out.append(f"heading has a number: {ln!r}")
    for name, rx in (("pronoun", PRONOUN), ("hype", HYPE), ("advice", ADVICE)):
        if m := rx.search(prose):
            out.append(f"{name} outside quotes: {m.group(0)!r}")
    if body.rstrip().splitlines()[-1] != footer(has_picks):
        out.append("last line is not the one-line footer")
    if body.count("data-stories.abigailhaddad.com") != 1:
        out.append("expected exactly one link to the hub")
    if re.search(r'["“”]', body):
        out.append("quotation marks in the email")
    if body.count("Claude") != (1 if has_picks else 0):
        out.append("Claude is named outside the footer, or the footer is wrong for this email")
    return out


def build(d: dict, audit: dict | None, text_of) -> dict:
    """{"subject", "body", "week", "log"}. text_of(url) returns the decision's text (or raises)."""
    week = edition_week(d)
    per_url = (audit or {}).get("per_url", {})
    lines, logs = [lead(d, week), ""], []
    for row in d.get("pick_rows", []):
        try:
            text = text_of(row["url"])
        except Exception as e:   # held back, never silently dropped
            text = None
            logs.append({"url": row["url"], "text_error": f"{type(e).__name__}: {e}"})
        b, log = bullet(row, d["results"].get(row["url"]), per_url.get(row["url"]), text)
        lines += b
        logs.append(log)
    extra = d.get("n_scoring", 0) - len(d.get("pick_rows", []))
    if extra > 0:
        lines += ["", (T["more_one"] if extra == 1 else T["more_many"]).format(n=extra, cap=len(d["pick_rows"]))]
    unusual = notable(d["stats"])
    if unusual:
        lines += ["", T["unusual_heading"], ""] + unusual
    has_picks = bool(d.get("pick_rows"))
    quotes_used = False   # the email carries no quotes (2026-11-29)
    lines += ["", footer(has_picks)]
    body = "\n".join(lines) + "\n"
    subj = subject(week)
    probs = style_problems(subj, body, has_picks, quotes_used)
    every_name = []
    for row in d.get("pick_rows", []):
        try:
            every_name += caption_names(text_of(row["url"]))
        except Exception:
            pass
    probs += [f"privacy: {p}" for p in privacy_problems(body, every_name, set())
              if not p.startswith("state")]   # agency names may hold a state; quotes were checked above
    return {"subject": subj, "body": body, "week": week.isoformat(), "log": logs, "problems": probs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("digest_json", type=Path)
    ap.add_argument("--proof", type=Path, help="audit JSON (default: proof/<date>.json next to the digest)")
    ap.add_argument("--mode", choices=["dry-run", "draft", "send"], default="dry-run")
    ap.add_argument("--example", action="store_true", help="label the draft an example; never the week's edition")
    ap.add_argument("--preview-to", action="append", default=[], help="with --mode draft: email a test copy here")
    ap.add_argument("--out", type=Path, default=Path("out"))
    a = ap.parse_args(argv)
    if a.preview_to and a.mode != "draft":
        ap.error("--preview-to needs --mode draft (a test copy of a draft, never a send)")
    if a.example and a.mode == "send":
        ap.error("--example never sends")
    if not a.digest_json.exists():
        print(f"no digest JSON at {a.digest_json} (nothing new this week): nothing to send")
        return 0
    d = json.loads(a.digest_json.read_text())
    proof = a.proof or a.digest_json.parent / "proof" / (a.digest_json.stem + ".json")
    audit = json.loads(proof.read_text()) if proof.exists() else None
    if audit is None:
        print(f"no audit JSON at {proof}: every quote is held back", file=sys.stderr)
    from text import decision_text
    e = build(d, audit, decision_text)
    a.out.mkdir(parents=True, exist_ok=True)
    stem = a.out / f"{e['week']}_{SLUG}"
    stem.with_suffix(".md").write_text(e["subject"] + "\n\n" + e["body"], encoding="utf-8")
    stem.with_suffix(".log.json").write_text(json.dumps({k: e[k] for k in ("week", "log", "problems")}, indent=1))
    for lg in e["log"]:
        if lg.get("held_back") or lg.get("text_error"):
            print(json.dumps(lg), file=sys.stderr)
    print(json.dumps({"week": e["week"], "subject": e["subject"], "file": str(stem.with_suffix(".md"))}))
    if e["problems"]:
        print("NOT SENDING; the email fails checks: " + "; ".join(e["problems"]), file=sys.stderr)
        return 1
    if a.mode == "dry-run":
        return 0
    subj = (T["example_prefix"] if a.example else "") + e["subject"]
    edition = f"{e['week']}-example" if a.example else e["week"]
    r = topic_mail.send(TOPIC, subj, e["body"], edition=edition, mode=a.mode, preview_to=a.preview_to or None)
    print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
    if a.mode == "send" and not a.example and posts.was_sent(r):
        p = posts.write_post(ROOT, TOPIC, SLUG, e["week"], e["subject"], e["body"])
        print(json.dumps({"post": str(p.relative_to(ROOT))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
