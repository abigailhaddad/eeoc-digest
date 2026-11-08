"""Get a decision's full text with [[Page N]] markers, so quotes can be checked by page.

PDFs: one marker per PDF page (pypdf). Plain text: a single page. Anything else, and PDFs with
no text layer (scans), raise: the digest lists them as not read, with the reason.
Text is cached under data/raw/ (gitignored).
"""
from __future__ import annotations

import hashlib
import io
import logging
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "raw"
UA = {"User-Agent": "eeoc-digest/0.1 (weekly digest of EEOC decisions; github.com/abigailhaddad)"}
MIN_WORDS = 150


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url.replace(" ", "%20"), headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    time.sleep(1.0)   # one request a second at most
    return data


def pdf_text(raw: bytes) -> str:
    from pypdf import PdfReader
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    pages = PdfReader(io.BytesIO(raw)).pages
    return "\n".join(f"[[Page {i}]]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(pages, 1))


def decision_text(url: str) -> str:
    """Full text with page markers. Raises ValueError for unreadable files."""
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".txt")
    if path.exists():
        return path.read_text(encoding="utf-8")
    ext = url.lower().rsplit(".", 1)[-1]
    raw = fetch(url)
    if ext == "pdf":
        text = pdf_text(raw)
    elif ext == "txt":
        text = "[[Page 1]]\n" + raw.decode("utf-8", "ignore")
    else:
        raise ValueError(f"file type .{ext} is not read")
    text = text.replace("\x00", "")
    if len(text.split()) < MIN_WORDS:
        raise ValueError(f"only {len(text.split())} words of text (a scan with no text layer?)")
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text
