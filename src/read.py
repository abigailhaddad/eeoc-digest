"""Read one EEOC decision in full and return a structured summary with verbatim quotes.

One request per decision, sent as a Message Batch (half price). Each point carries a verbatim
quote and its page, which verify.py and audit.py check afterwards. `discrimination` is
the model's own reading of the same thing the extracted field `discrimination_found` records,
so the digest can flag a decision where the two disagree.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent

# $ per million tokens, from the Claude API pricing table (cached 2026-10-06). Batch is 50%.
PRICES = {"claude-opus-5-5": (4.00, 20.00), "claude-sonnet-5-5": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50)}

DECISIONS = ["affirmed_agency", "reversed_agency", "modified", "remanded", "dismissed",
             "reconsideration_granted", "reconsideration_denied", "other"]
DISCRIMINATION = ["found", "not_found", "not_reached"]


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_WORKSPACE_ID"):
                if line.startswith(name + "=") and not os.environ.get(name):
                    os.environ[name] = line.split("=", 1)[1].strip().strip('"').strip("'")


def make_client() -> anthropic.Anthropic:
    """The key isn't scoped to a workspace, so requests name one in a header."""
    load_env()
    ws = os.environ.get("ANTHROPIC_WORKSPACE_ID")
    return anthropic.Anthropic(default_headers={"anthropic-workspace-id": ws} if ws else None)


class Point(BaseModel):
    point: str
    quote: str
    page: int


class Reading(BaseModel):
    headline: str
    what_happened: str
    commission_decision: Literal[tuple(DECISIONS)]  # type: ignore[valid-type]
    discrimination: Literal[tuple(DISCRIMINATION)]  # type: ignore[valid-type]
    relief: str
    points: list[Point]
    not_stated: list[str]


SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["headline", "what_happened", "commission_decision", "discrimination", "relief", "points", "not_stated"],
    "properties": {
        "headline": {"type": "string"},
        "what_happened": {"type": "string"},
        "commission_decision": {"type": "string", "enum": DECISIONS},
        "discrimination": {"type": "string", "enum": DISCRIMINATION},
        "relief": {"type": "string"},
        "not_stated": {"type": "array", "items": {"type": "string"}},
        "points": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["point", "quote", "page"],
            "properties": {"point": {"type": "string"}, "quote": {"type": "string"}, "page": {"type": "integer"}}}},
    },
}

SYSTEM = """You read decisions of the U.S. Equal Employment Opportunity Commission (EEOC) on federal-sector appeals, for readers who work with or represent federal employees and who will not read the decision themselves. Describe what the decision says and does, in plain language, without editorializing about whether it is right.

EEOC replaces complainants' names with random pseudonyms. Never repeat one: say "the complainant". Name the agency and refer to officials by title.

These summaries will be published in a newsletter, so do not make the complainant identifiable. Describe the complainant's job in general terms (for example "a dental assistant at a VA medical center" or "a Postal Service letter carrier") and leave out the facility's name, city and state, the exact unit, and dates of birth or hire. Keep what matters to the legal point: the agency, the type of job, the bases alleged, and what happened. Verbatim quotes are copied exactly as written.

In your own words (everything except the verbatim quotes), never use he, she, him, her, his or hers for anyone: say "the complainant" or the official's title, and repeat the noun if needed."""

INSTRUCTIONS = """Decision file: {file_name}
Agency (from our records): {agency}

Read the whole decision below and return:

- headline: one plain sentence of at most 40 words saying what the Commission decided and why it matters, with no names, no place names and no he/she. Put anything unusual about the case first.
- what_happened: two or three sentences: what the complainant alleged, what the agency or administrative judge did, and what the Commission decided.
- commission_decision: how the Commission disposed of the appeal or request.
- discrimination: "found" if the Commission, or a decision it leaves in place, found discrimination in this case (even if the finding came earlier and this decision deals with remedies or compliance); "not_found" if it found none; "not_reached" if the decision turns on procedure and never reaches the merits.
- relief: what the decision gives the complainant (back pay, a remand, fees, training for officials and so on), or "none".
- points: the two to four things most worth knowing, most important first: the holding, the reasoning that decided it, remedies ordered, anything unusual. For each, an EXACT verbatim quote of one to three sentences copied character for character, not combining text from two places and not crossing a [[Page N]] marker, and page = the number in the last [[Page N]] marker before the quote.
- not_stated: up to three things a reader would want that the decision does not say (for example the amount of damages).

<decision>
{text}
</decision>"""


def build_request(row: dict, text: str, model: str, effort: str) -> dict:
    return dict(
        model=model, max_tokens=16000, system=SYSTEM,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": INSTRUCTIONS.format(
            file_name=row.get("file_name") or "", agency=row.get("agency") or "not stated", text=text)}],
    )


def count_input_tokens(client: anthropic.Anthropic, req: dict) -> int:
    r = client.messages.count_tokens(model=req["model"], system=req["system"], messages=req["messages"],
                                     output_config=req["output_config"])
    return r.input_tokens


def parse_message(msg, model: str) -> dict:
    """Validate a finished batch response. Raises on refusal, truncation or invalid JSON:
    nothing is silently dropped. Batch results are billed at half price."""
    if msg.stop_reason == "refusal":
        raise RuntimeError(f"refusal: {getattr(msg, 'stop_details', None)}")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("hit max_tokens; output truncated")
    text = "".join(b.text for b in msg.content if b.type == "text")
    parsed = Reading.model_validate(json.loads(text))
    pin, pout = PRICES[model]
    u = msg.usage
    return {"reading": parsed.model_dump(), "model": model,
            "usage": {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens},
            "cost_usd": round((u.input_tokens * pin + u.output_tokens * pout) / 1e6 * 0.5, 4)}
