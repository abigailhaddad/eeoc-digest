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
import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
CONFIG = yaml.safe_load((ROOT / "config" / "eeoc.yaml").read_text(encoding="utf-8"))   # model, prompts, settings

# $ per million tokens, from the Claude API pricing table (cached 2026-10-06). Batch is 50%.


class SpendLimitError(RuntimeError):
    """A run's spending limit was hit (an up-front estimate over the cap, or the running cost over it). Never caught:
    the run stops before anything is written, committed or sent, so the workflow fails and its failure alert fires
    (decision 2026-12-01: no partial email with a note)."""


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
    from topic_mail import anthropic_client   # retries overloads for minutes (waits of 2 to 120 s), not seconds
    return anthropic_client(default_headers={"anthropic-workspace-id": ws} if ws else None)


class Point(BaseModel):
    point: str
    quote: str
    page: int


class Reading(BaseModel):
    about: str
    headline: str
    what_happened: str
    commission_decision: Literal[tuple(DECISIONS)]  # type: ignore[valid-type]
    discrimination: Literal[tuple(DISCRIMINATION)]  # type: ignore[valid-type]
    relief: str
    points: list[Point]
    not_stated: list[str]


SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["about", "headline", "what_happened", "commission_decision", "discrimination", "relief", "points", "not_stated"],
    "properties": {
        "about": {"type": "string"},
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

SYSTEM = CONFIG["prompts"]["system"]

INSTRUCTIONS = CONFIG["prompts"]["instructions"]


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
    u = msg.usage
    return {"reading": parsed.model_dump(), "model": model,
            "usage": {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens},
            "cost_usd": round(batch_cost(msg, model), 4)}


def batch_cost(msg, model: str) -> float:
    """What one batch response is billed (half price), whether or not its output is usable."""
    pin, pout = PRICES[model]
    u = msg.usage
    return (u.input_tokens * pin + u.output_tokens * pout) / 1e6 * 0.5
