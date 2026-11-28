"""Turn a week's digest into the "EEOC decisions" email of the Federal Data Stories newsletter.

    python src/newsletter.py digests/2026-11-30.json --mode dry-run --out out/

Reads the digest JSON (digest.py) and the audit JSON (audit.py, digests/proof/<date>.json) and writes a
short email: a lead with at most one number, one bullet per picked decision (agency, date, Claude's
one-sentence headline, one quote), an "Unusual this week" list only when a rate is far from the
all-decisions rate, a line saying Claude wrote the summaries, and one line linking to the methods page.

What goes in, decided in code:
- a headline is used only if both quote checks (verify.py in the run, audit.py on a second extraction)
  confirmed every quote of that decision, the audit found every number in the headline in the source,
  the model's reading agrees with the extracted "discrimination found" field, and the headline passes
  the privacy and style checks below. Otherwise the bullet says only what the extracted fields say.
- a quote is used only if both checks confirmed it on the cited page and it passes the privacy check.
- privacy: no complainant pseudonym (read from the decision's caption), no state name, and no city that
  the decision names next to a state. Agencies are named; people and places are not.
- style (the whole email, refused if it fails): at most one number in the lead; no digits in headings
  and none in the subject apart from the dates; no he/she outside quotes; no hype or reader advice;
  the methods link is the last line.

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

import posts  # noqa: E402

TOPIC, SLUG = "EEOC decisions", "eeoc"
METHODS_URL = f"https://data-stories.abigailhaddad.com/{SLUG}/#how"
CLAUDE_LINE = ("*Summaries written by Claude, an AI model, from each decision's full text. Every quote is checked "
               "in code against the decision, on the page cited; the summaries are not checked by a person.*")
FOOTER = f"*How this is made, and past editions: {METHODS_URL}*"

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
    return f"EEOC decisions: week of {short_week(week)}"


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

def headline_problems(h: str) -> list[str]:
    out = []
    if m := PRONOUN.search(h):
        out.append(f"pronoun {m.group(0)!r}")
    if m := HYPE.search(h):
        out.append(f"hype {m.group(0)!r}")
    if m := ADVICE.search(h):
        out.append(f"advice {m.group(0)!r}")
    if len(h.split()) > 60:
        out.append(f"{len(h.split())} words")
    return out


def facts_only(row: dict) -> str:
    """What the extracted fields say, for a bullet with no usable headline."""
    bits = []
    if row.get("discrimination_found") is True:
        bits.append("the Commission found discrimination")
    if row.get("commission_changed_result") is True:
        bits.append("the Commission changed the result under review")
    if row.get("complainant_got_relief") is True:
        bits.append("the complainant got relief")
    if not bits:
        return "Per the decision's extracted fields, no finding of discrimination, change of result or relief."
    s = bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]
    return "Per the decision's extracted fields, " + s + "."


def bullet(row: dict, res: dict | None, audit_u: dict | None, text: str | None) -> tuple[list[str], dict]:
    """(markdown lines, log). The log says what was used and why anything was held back."""
    log = {"url": row["url"], "held_back": []}
    names = caption_names(text) if text else []
    places = place_names(text) if text else set()
    log["pseudonym_words"] = len(names)
    head, quote = None, None
    if not res:
        log["held_back"].append("no summary (not read)")
    elif text is None:
        log["held_back"].append("decision text unavailable for the privacy check")
    elif not audit_u or audit_u.get("error"):
        log["held_back"].append("audit did not run for this decision")
    else:
        r = res["reading"]
        pipe = [v["status"] for v in res["verification"]]
        aud = audit_u.get("quotes", [])
        all_ok = len(aud) == len(pipe) == len(r["points"]) and all(p == "ok" for p in pipe) and all(a == "ok" for a in aud)
        h = " ".join(r["headline"].split())
        nums_bad = [t for t in audit_u.get("numbers_missing", []) if t in h]
        probs = headline_problems(h) + privacy_problems(h, names, places)
        if not all_ok:
            log["held_back"].append("headline: not every quote confirmed by both checks")
        elif nums_bad:
            log["held_back"].append(f"headline: numbers not found in source {nums_bad}")
        elif row.get("disagreement"):
            log["held_back"].append(f"headline: {row['disagreement']}")
        elif probs:
            log["held_back"].append("headline: " + "; ".join(probs))
        else:
            head = h
        for p, pv, av in zip(r["points"], pipe, aud):
            q = " ".join(p["quote"].split())
            if pv == "ok" and av == "ok" and not privacy_problems(q, names, places):
                quote = (q, p["page"])
                break
        if quote is None:
            log["held_back"].append("quote: none confirmed by both checks and clear of names and places")
    no = row.get("numbers") or "decision"
    link = f"[{'No. ' + no if row.get('numbers') else 'Decision'}]({row['url'].replace(' ', '%20')})"
    when = short_date(row.get("decision_date"))
    lead = f"- **{row.get('agency') or 'Agency not stated'}**" + (f", decided {when}" if when else "") + ": "
    lines = [lead + (head if head else facts_only(row)) + " " + link]
    if head and quote:
        lines.append(f"  > “{quote[0]}” (p. {quote[1]})")
    log["used_headline"] = head is not None
    log["used_quote"] = bool(head and quote)
    return lines, log


# ---------- the batch ----------

def notable(st: dict) -> list[str]:
    """Rates far from the all-decisions rate: at least 3 and at least double what the overall rate predicts,
    or under half of a prediction of 5 or more. Empty most weeks, and then the section is left out."""
    n, n_all = st["n"], st["n_all"]
    rows = [(label, c, c_all) for label, c, c_all in st.get("outcomes", [])]
    if "telework_all" in st:
        rows.append(("telework came up", st["telework"], st["telework_all"]))
    for (label, c), (_, c_all) in zip(st.get("bases", []), st.get("bases_all", [])):
        rows.append((f"{label} was cited as a basis", c, c_all))
    out = []
    for label, c, c_all in rows:
        if not n or not n_all:
            continue
        exp = c_all / n_all * n
        if (c >= 3 and c >= 2 * exp) or (exp >= 5 and c <= exp / 2):
            what = label[0].upper() + label[1:]
            out.append(f"- {what} in {c} of the {n} decisions, against {c_all / n_all:.0%} of all "
                       f"{n_all:,} decisions since 2025.")
    return out


def lead(d: dict, week: dt.date) -> str:
    st = d["stats"]
    when = "this week" if d["first_seen_min"] >= week.isoformat() else "since the last edition"
    s = f"EEOC posted {st['n']} federal-sector appeals decisions {when}."
    if d.get("pick_rows"):
        s += (" Below are the ones where the Commission found discrimination, changed the result under review, "
              "or gave the complainant relief, according to fields extracted from each decision.")
    else:
        s += (" In none of them, according to fields extracted from each decision, did the Commission find "
              "discrimination, change the result under review, or give the complainant relief.")
    return s


def style_problems(subj: str, body: str, claude_used: bool) -> list[str]:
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
    if body.rstrip().splitlines()[-1] != FOOTER:
        out.append("last line is not the methods link")
    if body.count("data-stories.abigailhaddad.com") != 1:
        out.append("expected exactly one link to the hub")
    if claude_used != (CLAUDE_LINE in body):
        out.append("Claude line present without Claude text, or missing with it")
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
        more = "One more decision" if extra == 1 else f"{extra} more decisions"
        lines += ["", f"{more} met the same rule but {'was' if extra == 1 else 'were'} not read; "
                      f"the cap is {len(d['pick_rows'])} a week."]
    unusual = notable(d["stats"])
    if unusual:
        lines += ["", "## Unusual this week", ""] + unusual
    claude_used = any(lg.get("used_headline") for lg in logs)
    lines += [""] + ([CLAUDE_LINE, ""] if claude_used else []) + [FOOTER]
    body = "\n".join(lines) + "\n"
    subj = subject(week)
    probs = style_problems(subj, body, claude_used)
    every_name = []
    for row in d.get("pick_rows", []):
        try:
            every_name += caption_names(text_of(row["url"]))
        except Exception:
            pass
    probs += [f"privacy: {p}" for p in privacy_problems(body, every_name, set())
              if not p.startswith("state")]   # agency names may hold a state; Claude text was checked above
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
        print(f"no audit JSON at {proof}: every summary is held back", file=sys.stderr)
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
    from topic_mail import send
    subj = ("[Example] " if a.example else "") + e["subject"]
    edition = f"{e['week']}-example" if a.example else e["week"]
    r = send(TOPIC, subj, e["body"], edition=edition, mode=a.mode, preview_to=a.preview_to or None)
    print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
    if a.mode == "send" and not a.example and posts.was_sent(r):
        p = posts.write_post(ROOT, TOPIC, SLUG, e["week"], e["subject"], e["body"])
        print(json.dumps({"post": str(p.relative_to(ROOT))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
