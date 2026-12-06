"""Independent audit of a digest: re-check every quote, page and number against the source.

verify.py runs inside the pipeline on the text the pipeline extracted. This re-fetches each
decision and extracts the text a different way (pdfminer, where the pipeline uses pypdf), so
a bug in fetching or extraction can't hide itself.

Quotes are matched on letters and digits only (case, spacing, hyphens, quote marks and line
breaks ignored), so this pass can't raise a false alarm over formatting. Every number in a
reading's headline, summary or points is looked up in the source; numbers not found are listed
for a human (a number written as words is not checked).

Writes digests/proof/<date>.md: our quote and page next to the source's own text, with a link.
Usage: python src/audit.py digests/2026-11-08.json [--append-to digests/2026-11-08.md]
Exit 1 if any quote isn't confirmed, so the workflow step is visibly red.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from text import fetch  # noqa: E402

NUM = re.compile(r"\$?\d[\d,]*(?:\.\d+)?%?")


def source_pages(url: str) -> dict[int, str]:
    raw = fetch(url)
    if url.lower().endswith(".pdf"):
        from pdfminer.high_level import extract_text
        import pdfminer.pdfpage as pp
        n = sum(1 for _ in pp.PDFPage.get_pages(io.BytesIO(raw)))
        return {i + 1: extract_text(io.BytesIO(raw), page_numbers=[i]) for i in range(n)}
    return {1: raw.decode("utf-8", "ignore")}


def loose(s: str) -> tuple[str, list[int]]:
    """Letters and digits only, lowercased, plus each kept character's index in s."""
    keep = [(c.lower(), i) for i, c in enumerate(s) if c.isalnum()]
    return "".join(c for c, _ in keep), [i for _, i in keep]


class Source:
    def __init__(self, url: str):
        self.pages = source_pages(url)
        self.loose = {p: loose(t) for p, t in self.pages.items()}

    def find(self, quote: str, page: int | None):
        """-> (status, found_page, excerpt). status: ok | wrong_page | not_found | too_short"""
        q, _ = loose(quote)
        if len(q) < 30:
            return "too_short", None, ""
        hits = [(p, lt.find(q)) for p, (lt, _) in self.loose.items()]
        hits = [(p, i) for p, i in hits if i >= 0]
        if not hits:   # a quote that runs across a page break
            nums = sorted(self.loose)
            for a, b in zip(nums, nums[1:]):
                i = (self.loose[a][0] + self.loose[b][0]).find(q)
                if 0 <= i < len(self.loose[a][0]):
                    hits = [(a, i)]
                    break
        if not hits:
            return "not_found", None, ""
        p, i = next(((p, i) for p, i in hits if p == page), hits[0])
        text, idx = self.pages[p], self.loose[p][1]
        a, b = max(0, idx[i] - 150), min(len(text), idx[min(i + len(q), len(idx)) - 1] + 150)
        excerpt = re.sub(r"\s+", " ", text[a:b]).strip()
        return ("ok" if page in (p, p + 1) else "wrong_page"), p, excerpt

    def has_number(self, tok: str) -> bool:
        digits = tok.strip("$%").replace(",", "")
        pat = re.compile(r"(?<![\d.])" + re.escape(digits) + r"(?!\d)")   # whole number: 3.8 must not match 13.85
        return any(pat.search(t.replace(",", "")) for t in self.pages.values())


def audit(raw: dict) -> tuple[str, dict]:
    L = ["# Audit proof", "",
         "Each quote and page, as the model gave them, next to the text of the same page re-extracted "
         "from the decision by a different method. Quotes are matched on letters and digits only. "
         "Numbers listed as 'not found in source' may be written differently in the decision and need a human look.", ""]
    stats = dict(quotes=0, ok=0, wrong_page=0, not_found=0, too_short=0, nums_unmatched=0,
                 pipeline_disagree=0, errors=0)
    per_url = {}   # url -> {"quotes": [audit status per point], "numbers_missing": [...], "error": str}
    for url, res in raw["results"].items():
        r = res["reading"]
        L += ["", f"## {r['headline'][:110]}", f"Source: {url}"]
        try:
            src = Source(url)
        except Exception as e:   # never silently skipped
            stats["errors"] += 1
            L.append(f"- ❌ could not re-fetch the source for audit: {type(e).__name__}: {e}")
            per_url[url] = {"quotes": [], "numbers_missing": [], "error": f"{type(e).__name__}: {e}"}
            continue
        per_url[url] = {"quotes": [], "numbers_missing": [], "error": ""}
        L.append(f"Source re-extracted with pdfminer: {len(src.pages)} page(s).")
        for p, v in zip(r["points"], res["verification"]):
            status, found, excerpt = src.find(p["quote"], p["page"])
            stats["quotes"] += 1
            stats[status] += 1
            per_url[url]["quotes"].append(status)
            if (v["status"] == "ok") != (status == "ok"):
                stats["pipeline_disagree"] += 1
            mark = {"ok": "✅", "too_short": "➖"}.get(status, "❌")
            L += [f"- {mark} cited p. {p['page']}; audit: {status}"
                  + (f" (found p. {found})" if found and found != p["page"] else "")
                  + f"; pipeline said: {v['status']}",
                  f"  - ours: “{' '.join(p['quote'].split())}”",
                  f"  - source p. {found}: “{excerpt}”" if excerpt else "  - source: no match"]
        blob = " ".join([r.get("about", ""), r["headline"], r["what_happened"], r["relief"]]
                        + [p["point"] for p in r["points"]])
        missing = sorted({t for t in NUM.findall(blob) if len(t.strip("$%")) >= 2 and not src.has_number(t)})
        if missing:
            stats["nums_unmatched"] += len(missing)
            per_url[url]["numbers_missing"] = missing
            L.append(f"- numbers not found in source: {', '.join(missing)}")
    stats["per_url"] = per_url
    return "\n".join(L) + "\n", stats


def summary_line(s: dict) -> str:
    bad = s["wrong_page"] + s["not_found"] + s["errors"]
    return (f"Independent audit: {s['ok']} of {s['quotes']} quotes confirmed on the cited page by a second extraction"
            f"{'' if not bad else f'; {bad} NOT confirmed (see proof file)'}"
            f"{'' if not s['too_short'] else f'; {s['too_short']} too short to check'}"
            f"{'' if not s['nums_unmatched'] else f'; {s['nums_unmatched']} numbers not found verbatim in the source (written differently or unchecked)'}.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("digest_json")
    ap.add_argument("--append-to")
    a = ap.parse_args()
    path = Path(a.digest_json).resolve()
    if not path.exists():   # a week with nothing new writes no JSON
        print("nothing to audit: no digest JSON")
        return 0
    raw = json.loads(path.read_text())
    if not raw["results"]:
        print("nothing to audit")
        return 0
    text, stats = audit(raw)
    line = summary_line(stats)
    out = path.parent / "proof" / (path.stem + ".md")
    out.parent.mkdir(exist_ok=True)
    out.write_text(f"{line}\n\n" + text, encoding="utf-8")
    # the same results by quote, for newsletter.py: the email uses only quotes both checks confirmed
    out.with_suffix(".json").write_text(json.dumps(stats, indent=1, ensure_ascii=False))
    print(line, f"\nproof: {out}", {k: v for k, v in stats.items() if k != "per_url"})
    if a.append_to:
        repo = os.environ.get("GITHUB_REPOSITORY")   # absolute link so it works in the issue and email
        link = f"https://github.com/{repo}/blob/main/digests/proof/{out.name}" if repo else f"proof/{out.name}"
        target = Path(a.append_to).resolve()
        note = f"\n{line} Proof: [{out.name}]({link})\n"
        if note not in target.read_text(encoding="utf-8"):   # a second run of the same day must not append it again
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(note)
    return 1 if (stats["wrong_page"] or stats["not_found"] or stats["errors"]) else 0


if __name__ == "__main__":
    sys.exit(main())
