"""Turn a week's digest into the EEOC email of the Federal Data Stories newsletter.

    python src/newsletter.py digests/2026-11-30.json --mode dry-run --out out/

Every word of the email is in config/eeoc.yaml (text:), apart from the footer line, which is topic-mail's. Reads the
digest JSON (digest.py) and the audit JSON (audit.py, digests/proof/<date>.json) and writes a short email: a lead
with at most one number, one bullet per picked decision (agency, date, one line on what the case was about, the
outcome sentence(s), a link to the decision), in a thin week (at most decisions_read_per_week decisions) the same
for every other decision with the bases alleged from extracted fields only, an "Unusual this week" list only when a rate is far from the all-decisions rate, and one footer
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
- subject (2026-11-30, no date): "EEOC decisions: " and a short subject for the top decision that a Haiku call
  writes from that bullet's checked text only (subject_card) and the code checks (subject_problems: no date, every
  number in that text, every name in it or the decision, the privacy and style rules); otherwise the decision's
  outcome and agency in fixed words (fallback_subject), and only then the bullet's line cut at a word (top_subject).
  "EEOC decisions" alone when no decision was picked.
- style (the whole email, refused if it fails): at most one number in the lead; no digits in headings;
  no date in the subject and no number that isn't in the top decision's text; the subject at most
  SUBJECT_MAX_CHARS; no he/she, hype or reader advice; no double quotation marks;
  the footer is the last line and the only mention of Claude.

Model calls that fail (owner's rule, revised 2026-12-05): the subject call failing, a failed model call digest.py
recorded (its JSON's "llm"), and a missing ANTHROPIC_API_KEY each go in one topic_mail.LLMCheck and hold a send: with
--mode send topic-mail saves a draft instead of sending and this exits HELD_EXIT (3), which fails the run. One pick
that broke on its own (its text couldn't be fetched, the model gave no usable answer, its quote check crashed) holds
nothing: it goes out as the plain code-only line, and is logged ("llm" in the log JSON). More than half of the picks
(d["pick_rows"]) failing that way holds the send. Drafts and dry runs still build the email with the fallbacks above.
A line or subject the checks above turn down is not a failure.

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

CONFIG = yaml.safe_load((ROOT / "config" / "eeoc.yaml").read_text(encoding="utf-8"))
T = CONFIG["text"]   # every word of the email
SUBJECT_STAGE = CONFIG["subject"]   # the subject's model, cap and prompt
TOPIC, SLUG = T["tag"], "eeoc"
METHODS_URL = how_url(SLUG)
REPO = "https://github.com/abigailhaddad/eeoc-digest"   # the one place the repo URL is written


def footer(claude_used: bool) -> str:
    """The last line, and the only one about how the email is made (topic-mail's footer; what Claude and code do is
    on the methods page). "Written with Claude." only when a Claude call worked for this email: a decision Claude
    read, or a subject the model wrote."""
    return topic_mail.footer(METHODS_URL, REPO, claude=claude_used)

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
# a date in a subject: a month name or abbreviation next to a number, a year, or a numeric date (2026-11-30: no
# date in any subject; the email's own date shows it)
DATE_IN_SUBJECT = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d|"
                             r"\b(?:19|20)\d\d\b|\b\d{1,2}/\d{1,2}\b")
FINDING = re.compile(r"\b(found|finds?|finding)\b", re.I)
WIN_LOSE = re.compile(r"\b(wins?|won|loses?|lost|victory|defeat)\b", re.I)
NUMBER_WORDS = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozens?|hundreds?|"
                          r"thousands?|millions?|billions?)\b", re.I)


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


# ---------- the subject ----------
# "EEOC decisions: <short subject for the top decision>" (2026-11-30: no date). Most inboxes show 60-70 characters
# on a phone; federal-ja-documents' digest uses the same cap.
SUBJECT_MAX_CHARS = 70
# Words a subject cut at a word should not end on ("... alleged reprisal and" reads as broken); federal-ja-documents'
# render.py list, plus the joining words EEOC lines use ("alleged that", "when", "over").
_DANGLING = frozenset({"a", "an", "and", "or", "of", "the", "for", "on", "in", "to", "at", "by", "with", "under",
                       "after", "from", "as", "its", "their", "while", "amid", "up",
                       "that", "when", "over", "but", "because", "who", "which", "into", "about", "including",
                       "alleged", "sought", "claimed"})


def subject_prefix() -> str:
    """The subject up to the model-written part ('EEOC decisions: ')."""
    return T["subject"].format(prefix=T["subject_prefix"], top="")


def subject_room() -> int:
    """Characters left for the part after the prefix."""
    return SUBJECT_MAX_CHARS - len(subject_prefix())


def cut_at_word(s: str, n: int) -> str:
    """s without its ending period, cut at a word boundary to at most n characters, with no ellipsis and no
    dangling small word or punctuation at the cut. Empty if not even one word fits."""
    s = " ".join((s or "").split()).rstrip(".")
    if len(s) <= n:
        return s
    words = s[:n].split()
    if s[n] != " " and words:   # the last word was cut through: drop it
        words.pop()
    while words and (words[-1].lower().strip(",;:") in _DANGLING or words[-1] in {"—", "-", "–"}):
        words.pop()
    return " ".join(words).rstrip(",;:—–-")


def subject(top: str | None) -> str:
    """The prefix and the top decision's short subject; the topic name alone when no decision was picked."""
    if not top:
        return T["subject_prefix"]
    return T["subject"].format(prefix=T["subject_prefix"], top=top)


def subject_card(row: dict, line: str, out: str) -> str:
    """What the subject model sees: the top bullet's checked text only (agency, the line on what the case was about,
    the outcome sentence(s)), not the date or the docket number, so a subject can say nothing the bullet does not."""
    parts = [SUBJECT_STAGE["card_agency"].format(agency=row.get("agency") or T["agency_not_stated"])]
    if line != T["about_held_back"]:
        parts.append(SUBJECT_STAGE["card_line"].format(line=line))
    if out != T["outcome_held_back"]:
        parts.append(SUBJECT_STAGE["card_outcome"].format(outcome=out))
    return "\n".join(parts)


def numbers_not_in(s: str, hay: str) -> list[str]:
    """Numbers in s (digits, commas ignored; number words such as "three") that hay doesn't contain."""
    flat = hay.replace(",", "")
    out = []
    for tok in NUMBER.findall(s):
        digits = tok.strip("$%").replace(",", "").rstrip(".")
        if not re.search(r"(?<![\d.])" + re.escape(digits) + r"(?!\d)", flat):
            out.append(tok)
    out += [w for w in NUMBER_WORDS.findall(s) if not re.search(rf"\b{re.escape(w)}\b", hay, re.I)]
    return out


def subject_problems(s: str, card: str, decision: str | None, names: list[str], places: set[str]) -> list[str]:
    """Problems with a model-written subject for the top decision (empty list = fine): no date; every number in the
    bullet's checked text (card); every capitalized word after the first in that text or the decision; the email's
    privacy, quotation-mark and style rules; no question or exclamation mark."""
    from verify import CAPITALIZED, PagedText, norm
    out = []
    if m := DATE_IN_SUBJECT.search(s):
        out.append(f"date {m.group(0)!r}")
    out += [f"number {t!r} not in the top decision's text" for t in numbers_not_in(s, card)]
    hay = norm(card) + " " + (PagedText(decision).full if decision else "")
    for i, w in enumerate(s.split()):
        for tok in CAPITALIZED.findall(norm(w)):
            tok = re.sub(r"'s$", "", tok).rstrip(".'-")
            if not tok or re.search(r"(?<![A-Za-z])" + re.escape(tok) + r"(?![a-z])", hay):
                continue
            # the first word is capitalized for sentence case: fine if the text has it in lower case ("Cook")
            if i == 0 and re.search(rf"(?<![A-Za-z]){re.escape(tok.lower())}(?![a-z])", hay):
                continue
            out.append(f"name {tok!r} not in the top decision's text")
    out += privacy_problems(s, names, places)
    if QUOTE_MARKS.search(s):
        out.append("quotation marks")
    for name, rx in (("pronoun", PRONOUN), ("hype", HYPE), ("advice", ADVICE)):
        if m := rx.search(s):
            out.append(f"{name} {m.group(0)!r}")
    if "?" in s or "Claude" in s:
        out.append("question mark or Claude")
    # a finding only as the outcome states one ("Discrimination was found in this case"), and only of discrimination:
    # "harassment found" turned an allegation into a finding (Haiku, Nov 2-8 edition, Postal Service ramp clerk)
    found_in_outcome = T["discrimination_found"] in card or T["finding_left_in_place"].strip(" ,.") in card
    if FINDING.search(s) and not (found_in_outcome and re.search(r"\bdiscrimination\b", s, re.I)):
        out.append(f"a finding the outcome doesn't state: {FINDING.search(s).group(0)!r}")
    if m := WIN_LOSE.search(s):
        out.append(f"win or lose {m.group(0)!r}")
    return out


def choose_subject(options, card: str, decision: str | None, names: list[str], places: set[str],
                   max_chars: int) -> tuple[str | None, list[dict]]:
    """(the first option at most max_chars long that passes subject_problems, or None; the options turned down,
    with reasons). The model is asked for its options longest first."""
    turned_down = []
    for o in options or []:
        o = " ".join(str(o or "").split()).rstrip(".")
        if o.startswith(subject_prefix()):
            o = o[len(subject_prefix()):].strip()
        if not o:
            continue
        problems = subject_problems(o, card, decision, names, places)
        if len(o) > max_chars:
            problems.insert(0, f"longer than {max_chars} characters ({len(o)})")
        if not problems:
            return o, turned_down
        turned_down.append({"value": o, "reason": "; ".join(problems)})
    return None, turned_down


SUBJECT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["options"],
                  "properties": {"options": {"type": "array", "items": {"type": "string"}}}}


def subject_prompt(card: str) -> str:
    return (SUBJECT_STAGE["prompt"].replace("<<MAX>>", str(subject_room())).replace("<<PREFIX>>", subject_prefix())
            .replace("<<AIM>>", str(SUBJECT_STAGE["aim"]))
            + "\n\n" + card)


def worst_cost(prompt: str) -> float:
    """An upper bound on one subject call's cost: about 3 characters a token in, max_tokens out (full price)."""
    from read import PRICES
    pin, pout = PRICES[SUBJECT_STAGE["model"]]
    return (len(prompt) / 3 * pin + SUBJECT_STAGE["max_tokens"] * pout) / 1e6


def anthropic_call(model: str, prompt: str, max_tokens: int) -> tuple[dict, float]:
    """One subject call (not batched, thinking off: Haiku otherwise spends max_tokens thinking): ({"options": [...]},
    cost in dollars). Raises on refusal or truncation, with the cost of the failed call as the error's cost_usd."""
    from read import PRICES, make_client
    msg = make_client().messages.create(
        model=model, max_tokens=max_tokens, messages=[{"role": "user", "content": prompt}],
        thinking={"type": "disabled"}, output_config={"format": {"type": "json_schema", "schema": SUBJECT_SCHEMA}})
    pin, pout = PRICES[model]
    cost = (msg.usage.input_tokens * pin + msg.usage.output_tokens * pout) / 1e6
    if msg.stop_reason in ("refusal", "max_tokens"):
        err = RuntimeError(f"stop_reason {msg.stop_reason}")
        err.cost_usd = cost
        raise err
    return json.loads("".join(b.text for b in msg.content if b.type == "text")), cost


def subject_options(card: str, call_fn) -> tuple[list[str], float]:
    """One cheap call (the subject: stage) for the top decision: up to three subjects, longest first, and its cost.
    Raises SpendLimitError when the worst-case cost is over the stage's max_usd (before the call) or the call's actual
    cost is (after it); either stops the email (top_subject never catches it). choose_subject decides which is used."""
    from read import SpendLimitError
    prompt = subject_prompt(card)
    if worst_cost(prompt) > SUBJECT_STAGE["max_usd"]:
        raise SpendLimitError(f"subject call's worst-case cost ${worst_cost(prompt):.4f} is over its "
                              f"${SUBJECT_STAGE['max_usd']} spending limit; the email is not sent")
    raw, cost = call_fn(SUBJECT_STAGE["model"], prompt, SUBJECT_STAGE["max_tokens"])
    if cost > SUBJECT_STAGE["max_usd"]:
        raise SpendLimitError(f"subject call cost ${cost:.4f}, over its ${SUBJECT_STAGE['max_usd']} spending limit; "
                              "the email is not sent")
    return [" ".join(str(o or "").split()) for o in (raw or {}).get("options") or []], cost


def top_subject(row: dict, line: str, out: str, decision: str | None, names: list[str], places: set[str],
                call_fn=None, llm=None) -> tuple[str | None, dict]:
    """(the part after the prefix for the top decision, or None; the log). The model's first option that passes,
    else the bullet's checked line cut at a word, else None (the line was held back). A model error falls back and is
    recorded in llm (it holds a send: an API failure); options the checks turn down fall back and are not a failure. Hitting the
    spending limit (SpendLimitError) is re-raised and stops the email."""
    from read import SpendLimitError
    card = subject_card(row, line, out)
    log: dict = {"card": card}
    if call_fn is None:
        log["model"] = "not called"
    else:
        try:
            options, cost = subject_options(card, call_fn)
            if llm is not None:
                llm.ok()
            written, turned_down = choose_subject(options, card, decision, names, places, subject_room())
            log.update(options=options, chosen=written, turned_down=turned_down, cost_usd=round(cost, 6))
            if written:
                return written, log
        except SpendLimitError:
            raise
        except Exception as exc:
            log["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            if llm is not None:
                llm.failed("subject", exc)
            if hasattr(exc, "cost_usd"):   # a failed call is still billed
                log["cost_usd"] = round(exc.cost_usd, 6)
    fallback = fallback_subject(row, out, card, decision, names, places)
    if not fallback:
        fallback = cut_at_word(line, subject_room()) if line != T["about_held_back"] else ""
    log["fallback"] = fallback or None
    return (fallback or None), log


FALLBACK = T["subject_fallback"]


def outcome_form(out: str) -> str | None:
    """The subject_fallback form for the bullet's outcome sentence(s), or None (held back, or no outcome)."""
    if T["finding_left_in_place"].strip(" ,.") in out:
        return FALLBACK["left_in_place"]
    if T["discrimination_found"] in out:
        return FALLBACK["found"]
    for k, sentence in T["dispositions"].items():
        if sentence in out:
            return FALLBACK["dispositions"][k]
    for k in ("changed", "not_changed"):
        if T[k] in out:
            return FALLBACK[k]
    return None


def fallback_subject(row: dict, out: str, card: str, decision: str | None, names: list[str],
                     places: set[str]) -> str:
    """The top decision's outcome and agency in fixed words (text.subject_fallback): the first that fits
    subject_room() and passes subject_problems, else the outcome's first sentence if it does; '' when none does."""
    room = subject_room()
    form = outcome_form(out)
    agency = " ".join(str(row.get("agency") or "").split())
    options = []
    if form and agency:
        short = next((agency[len(p):] for p in FALLBACK["agency_prefixes"] if agency.startswith(p)), agency)
        options += [form.format(agency=a) for a in dict.fromkeys([agency, short])]
    if out not in (T["outcome_held_back"], T["no_outcome"]):
        options.append(first_sentence(out).rstrip("."))
    for o in options:
        if len(o) <= room and not subject_problems(o, card, decision, names, places):
            return o
    return ""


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
    one = st["n"] == 1
    if picks:
        tail = T["lead_picks_one"] if one else T["lead_picks_capped"] if capped else T["lead_picks"]
    else:
        tail = T["lead_no_picks_one"] if one else T["lead_no_picks"]
    return (T["lead_one"] if one else T["lead"]).format(n=st["n"], when=when) + tail


def style_problems(subj: str, body: str, claude_used: bool, quotes_used: bool, top_text: str = "") -> list[str]:
    """The whole email's rules. claude_used: whether the footer should name Claude (footer()). top_text is the top
    decision's checked text (subject_card): the only place a number in the subject may come from."""
    out = []
    if DATE_IN_SUBJECT.search(subj):
        out.append(f"subject has a date: {subj!r}")
    if bad := numbers_not_in(subj, top_text):
        out.append(f"subject has a number not in the top decision's text: {bad!r}")
    if len(subj) > SUBJECT_MAX_CHARS:
        out.append(f"subject longer than {SUBJECT_MAX_CHARS} characters")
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
    if body.rstrip().splitlines()[-1] != footer(claude_used):
        out.append("last line is not the one-line footer")
    if body.count("data-stories.abigailhaddad.com") != 1:
        out.append("expected exactly one link to the hub")
    if re.search(r'["“”]', body):
        out.append("quotation marks in the email")
    if body.count("Claude") != (1 if claude_used else 0):
        out.append("Claude is named outside the footer, or the footer is wrong for this email")
    return out


def build(d: dict, audit: dict | None, text_of, call_fn=None, llm=None) -> dict:
    """{"subject", "body", "week", "log", "subject_log", "problems"}. text_of(url) returns the decision's text (or
    raises). call_fn(model, prompt, max_tokens) -> (dict, cost) writes the subject's options (anthropic_call); None
    means no model call, so the subject is the top decision's checked line cut at a word. llm (topic_mail.LLMCheck)
    records a failed subject call (holds a send) and a decision text that couldn't be fetched (one item failure,
    which holds only when more than half of the picks fail; llm.items is set by the caller)."""
    week = edition_week(d)
    per_url = (audit or {}).get("per_url", {})
    lines, logs, top = [lead(d, week), ""], [], None
    for row in d.get("pick_rows", []):
        try:
            text = text_of(row["url"])
        except Exception as e:   # held back, never silently dropped
            text = None
            logs.append({"url": row["url"], "text_error": f"{type(e).__name__}: {e}"})
            if llm is not None and not isinstance(e, ValueError):   # ValueError: a scan, the same every run
                if not any(row["url"] in f for f in llm.item_failures):   # digest.py may have recorded this pick
                    llm.item_failed(f"text of {row['url']}", e)
        b, log = bullet(row, d["results"].get(row["url"]), per_url.get(row["url"]), text)
        lines += b
        logs.append(log)
        if top is None:   # the first bullet is the top decision (pick.py's order)
            top = (row, log, text)
    extra = d.get("n_scoring", 0) - len(d.get("pick_rows", []))
    if extra > 0:
        lines += ["", (T["more_one"] if extra == 1 else T["more_many"]).format(n=extra, cap=len(d["pick_rows"]))]
    # a thin week: the decisions that weren't picked, from fields only (no decision text, no model)
    others = d.get("other_rows") or []
    if others:
        if d.get("pick_rows"):
            lines += ["", T["others_heading"], ""]
        for row in others:
            # bases only: nobody read this one, and the issue flags can mislabel it (2026-12-07: a reservist's
            # non-reappointment, No. 2023002531, flagged as non-selection for a job or promotion)
            bases = [k for k in row.get("fields") or [] if k.startswith("basis_")]
            b, log = bullet({**row, "fields": bases, "telework": False}, None, None, None)
            log["held_back"] = []   # not read on purpose: nothing was held back
            lines += b
            logs.append(log)
    unusual = notable(d["stats"])
    if unusual:
        lines += ["", T["unusual_heading"], ""] + unusual
    quotes_used = False   # the email carries no quotes (2026-11-29)
    top_text, subject_log, written = "", {"top": None}, None
    if top:
        row, log, text = top
        names, places = (caption_names(text), place_names(text)) if text else ([], set())
        written, subject_log = top_subject(row, log["line"], log["outcome"], text, names, places, call_fn, llm)
        top_text = subject_log["card"]
    subj = subject(written)
    # "Written with Claude." only when a Claude call worked for this email: a decision it read, or the subject
    claude_used = (any(d["results"].get(row["url"]) for row in d.get("pick_rows", []))
                   or bool(subject_log.get("chosen")))
    lines += ["", footer(claude_used)]
    body = "\n".join(lines) + "\n"
    probs = style_problems(subj, body, claude_used, quotes_used, top_text)
    every_name = []
    for row in d.get("pick_rows", []):
        try:
            every_name += caption_names(text_of(row["url"]))
        except Exception:
            pass
    probs += [f"privacy: {p}" for p in privacy_problems(body, every_name, set())
              if not p.startswith("state")]   # agency names may hold a state; quotes were checked above
    return {"subject": subj, "body": body, "week": week.isoformat(), "log": logs, "subject_log": subject_log,
            "problems": probs, "claude_used": claude_used}


def record_digest(llm, d: dict) -> None:
    """Put what digest.py recorded in its JSON ("llm") into llm: failed calls, caps and down sources hold; failed
    picks are item failures against this email's picks. A digest written before that field existed: each decision it
    couldn't read is an item failure, since its reasons don't tell a failure from a scan."""
    rec = d.get("llm")
    llm.items(len(d.get("pick_rows") or []))   # the picks this email is built from (digest.py's denominator too)
    if rec is None:
        for url, why in (d.get("unread") or {}).items():
            llm.item_failed(f"digest: {url}", why)
        return
    for f in rec.get("failures") or []:
        llm.failed("digest", f)
    for f in rec.get("capped_items") or []:
        llm.capped("digest", f)
    for f in rec.get("sources_down") or []:
        llm.source_down("digest", f)
    for f in rec.get("item_failures") or []:
        llm.item_failed("digest", f)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("digest_json", type=Path)
    ap.add_argument("--proof", type=Path, help="audit JSON (default: proof/<date>.json next to the digest)")
    ap.add_argument("--mode", choices=["dry-run", "draft", "send"], default="dry-run")
    ap.add_argument("--example", action="store_true", help="label the draft an example; never the week's edition")
    ap.add_argument("--preview-to", action="append", default=[], help="with --mode draft: email a test copy here")
    ap.add_argument("--out", type=Path, default=Path("out"))
    ap.add_argument("--no-subject-model", action="store_true",
                    help="no model call for the subject: use the top decision's checked line cut at a word")
    a = ap.parse_args(argv)
    if a.preview_to and a.mode != "draft":
        ap.error("--preview-to needs --mode draft (a test copy of a draft, never a send)")
    if a.example and a.mode == "send":
        ap.error("--example never sends")
    from read import load_env
    from text import decision_text
    load_env()
    llm = topic_mail.LLMCheck()   # a missing key or a failed call holds a send; one failed pick doesn't
    if not a.digest_json.exists():
        # digest.py already checked the collector's freshness before it called the week quiet (and failed the run if
        # it was stale). A quiet week is still a failed run when the key is missing.
        print(f"no digest JSON at {a.digest_json} (nothing new this week): nothing to send")
        return topic_mail.quiet_exit(llm.problems if a.mode == "send" else [], "eeoc-digest")
    d = json.loads(a.digest_json.read_text())
    if a.mode == "send" and not a.example:
        # An automatic second run of the workflow, hours after one that sent: stop before the subject call (and its
        # cost). The edition is the Monday of the digest's newest first_seen, not the clock, so it matches the first
        # run's. topic_mail.send() would skip it too, but only after the model call.
        from topic_mail import core
        week = edition_week(d).isoformat()
        done = [x for x in core.find_edition(TOPIC, week) if x.get("status") in core.DONE]
        if done:
            print(json.dumps({"topic": TOPIC, "action": "skipped: already sent or scheduled before any model call",
                              "id": done[0].get("id"), "status": done[0].get("status"), "week": week}))
            return 0
    record_digest(llm, d)
    proof = a.proof or a.digest_json.parent / "proof" / (a.digest_json.stem + ".json")
    audit = json.loads(proof.read_text()) if proof.exists() else None
    if audit is None:
        print(f"no audit JSON at {proof}: every quote is held back", file=sys.stderr)
    call_fn = None if a.no_subject_model or not llm.available else anthropic_call
    e = build(d, audit, decision_text, call_fn, llm)
    a.out.mkdir(parents=True, exist_ok=True)
    stem = a.out / f"{e['week']}_{SLUG}"
    stem.with_suffix(".md").write_text(e["subject"] + "\n\n" + e["body"], encoding="utf-8")
    stem.with_suffix(".log.json").write_text(json.dumps({**{k: e[k] for k in ("week", "subject", "subject_log", "log", "problems")},
                                                         "llm": {**llm.summary(), "notes": llm.notes}}, indent=1))
    for lg in e["log"]:
        if lg.get("held_back") or lg.get("text_error"):
            print(json.dumps(lg), file=sys.stderr)
    print(json.dumps({"week": e["week"], "subject": e["subject"], "file": str(stem.with_suffix(".md"))}))
    if e["problems"]:
        print("NOT SENDING; the email fails checks: " + "; ".join(e["problems"]), file=sys.stderr)
        return 1
    if llm.problems:
        print("model calls that didn't work (a send is held): " + " | ".join(llm.problems), file=sys.stderr)
    if a.mode == "dry-run":
        return 0
    subj = (T["example_prefix"] if a.example else "") + e["subject"]
    edition = f"{e['week']}-example" if a.example else e["week"]
    try:
        r = topic_mail.send(TOPIC, subj, e["body"], edition=edition, mode=a.mode, preview_to=a.preview_to or None,
                            llm=llm)
    except topic_mail.HeldSend as held:   # the draft is saved; the run fails so the notify job opens an issue
        print(json.dumps({"topic": TOPIC, "held": True, "draft": {x: held.result.get(x) for x in ("action", "id", "status")}}))
        return topic_mail.HELD_EXIT
    print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
    if a.mode == "send" and not a.example and posts.was_sent(r):
        sj, bd, when = posts.sent_copy(r, e["subject"], e["body"])   # on a rerun, what Buttondown actually sent
        p = posts.write_post(ROOT, TOPIC, SLUG, e["week"], sj, bd, sent_at=when)
        print(json.dumps({"post": str(p.relative_to(ROOT))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
