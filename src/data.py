"""Load EEOC's decisions from the public Hugging Face dataset and find the new batch.

The dataset (abigailhaddad/eeoc-appellate-decisions) is built by a separate daily job:
`listing.parquet` has one row per listed file with the date we first saw it, and
`extracted/decisions.parquet` has model-extracted fields for decisions posted since 2025.
This repo only reads them.

"New" means first listed after the baseline and not yet digested. `first_seen` is used
and not `posted_folder_date` because EEOC posts decisions issued long before (a decision
dated 2012 can appear in this week's folder), and a folder date can be backdated.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "digested.json"
HF = "https://huggingface.co/datasets/abigailhaddad/eeoc-appellate-decisions/resolve/main"
UA = {"User-Agent": "eeoc-digest/0.1 (weekly digest of EEOC decisions; github.com/abigailhaddad)"}


# The collector commits "Update listing <date>: N new rows" to the mirror every day, even with 0 rows, and "Recrawl ..."
# commits during the monthly full recrawl. No such commit for MAX_COLLECTOR_AGE_DAYS means it has stalled, and a week
# with "no new files" can't be told from one where the collector wasn't running.
COMMITS = "https://huggingface.co/api/datasets/abigailhaddad/eeoc-appellate-decisions/commits/main?limit=100"
COLLECTOR_COMMIT_TITLES = ("Update listing", "Recrawl")
MAX_COLLECTOR_AGE_DAYS = 3


def fetch_commits() -> list[dict]:
    """The mirror's newest commits (id, title, date), newest first."""
    req = urllib.request.Request(COMMITS, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def collector_problems(now: dt.datetime | None = None, fetch=None) -> list[str]:
    """Why the listing can't be trusted to be current (empty = the collector ran in the last MAX_COLLECTOR_AGE_DAYS)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        commits = (fetch or fetch_commits)()
    except Exception as e:   # can't look: not the same as fresh
        return [f"couldn't check when the collector last ran ({type(e).__name__}: {e})"]
    times = [dt.datetime.fromisoformat(c["date"].replace("Z", "+00:00")) for c in commits
             if str(c.get("title", "")).startswith(COLLECTOR_COMMIT_TITLES)]
    if not times:
        return ["the mirror's newest commits include no daily listing update from the collector"]
    age = now - max(times)
    if age > dt.timedelta(days=MAX_COLLECTOR_AGE_DAYS):
        return [f"the collector's last listing update was {max(times):%Y-%m-%d %H:%M} UTC, {age.days} days ago "
                f"(more than {MAX_COLLECTOR_AGE_DAYS}): it may have stalled"]
    return []


def fetch_rows(name: str) -> list[dict]:
    req = urllib.request.Request(f"{HF}/{name}", headers=UA)
    with urllib.request.urlopen(req, timeout=180) as r:
        return pq.read_table(io.BytesIO(r.read())).to_pylist()


def load_remote() -> tuple[list[dict], list[dict]]:
    """(listing rows, extracted decision rows)."""
    return fetch_rows("listing.parquet"), fetch_rows("extracted/decisions.parquet")


def load_state(path: Path = STATE) -> dict:
    return json.loads(path.read_text()) if path.exists() else {
        "baseline_first_seen": "2026-11-01",   # the full crawl; everything listed that day is baseline
        "digested_urls": [], "last_digest": None}


def save_state(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")


def day(value) -> str:
    return str(value)[:10] if value else ""


def new_batch(listing: list[dict], decisions: list[dict], state: dict) -> dict:
    """Files first listed after the baseline and not yet digested.

    Returns {"files": listing rows, "decisions": extracted rows for them, "unextracted": urls
    listed but with no extracted row yet (the daily extraction job may lag), "listing_by_url"}.
    """
    done = set(state["digested_urls"])
    files, seen = [], set()
    for r in listing:
        if day(r["first_seen"]) > state["baseline_first_seen"] and r["url"] not in done and r["url"] not in seen:
            seen.add(r["url"])   # the listing can repeat a URL; count it once
            files.append(r)
    by_url = {r["url"]: r for r in decisions}
    return {
        "files": files,
        "decisions": [by_url[r["url"]] for r in files if r["url"] in by_url],
        "unextracted": [r["url"] for r in files if r["url"] not in by_url],
        "listing_by_url": {r["url"]: r for r in listing},
    }


def mark_digested(digest_json: Path, state_path: Path = STATE) -> int:
    """Add the files a digest read to the digested state; returns how many it listed. The weekly workflow calls this
    only after the newsletter step succeeded (src/mark_digested.py), so a week whose email failed is read again.
    A digest that was held (or a test run) lists none. Safe to run twice."""
    if not digest_json.exists():   # a quiet week writes no JSON
        return 0
    d = json.loads(digest_json.read_text())
    urls = d.get("mark_digested") or []
    if urls:
        state = load_state(state_path)
        state["digested_urls"] = sorted(set(state["digested_urls"]) | set(urls))
        state["last_digest"] = digest_json.stem
        save_state(state, state_path)
    return len(urls)
