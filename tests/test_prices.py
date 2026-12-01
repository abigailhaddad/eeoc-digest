"""The price table is Anthropic's list price per million tokens (claude-api pricing table, cached 2026-11-03),
checked 2026-12-01: Claude Opus 5.5 $4 input / $20 output, Claude Sonnet 5.5 $2 / $10, Claude Haiku 5.5 $0.10 / $0.50
(prompts up to 100K tokens; the subject prompt is a few thousand characters). The reads go through the Message
Batches API, billed at half price (read.batch_cost, digest.py's estimate). The spending limits count at these prices."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import newsletter  # noqa: E402
import read  # noqa: E402


def test_prices():
    assert read.PRICES == {"claude-opus-5-5": (4.00, 20.00), "claude-sonnet-5-5": (2.00, 10.00),
                           "claude-haiku-5-5": (0.10, 0.50)}
    assert read.CONFIG["model"] in read.PRICES and newsletter.SUBJECT_STAGE["model"] in read.PRICES


def test_batch_reads_are_half_price():
    msg = NS(usage=NS(input_tokens=1_000_000, output_tokens=1_000_000))
    assert read.batch_cost(msg, "claude-opus-5-5") == pytest.approx(12.0)   # ($4 + $20) / 2
