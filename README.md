# eeoc-digest

A weekly look at the federal-sector appeals decisions EEOC posts. It counts what was posted (by agency, by basis, by outcome) and summarizes the handful most worth reading.

Unofficial; not affiliated with EEOC. The counts come from fields a model extracted from each decision, and Claude Opus 5.5 writes the summaries. A script checks that every quote is in the decision, on the page cited. Nothing checks whether the summaries are right, so read the decision before relying on one.

## How it works

The decisions themselves are collected by [eeoc-appellate-decisions](https://github.com/abigailhaddad/eeoc-appellate-decisions), which posts them to a public [Hugging Face dataset](https://huggingface.co/datasets/abigailhaddad/eeoc-appellate-decisions) every day. This repo only reads that dataset. A GitHub Action runs it Monday mornings.

1. `data.py` finds the files first listed since the last digest. It goes by when we first saw a file, not EEOC's posting date, because EEOC posts decisions issued long before.
2. `stats.py` counts the batch from the extracted fields. No model involved.
3. `pick.py` picks the decisions to read by a fixed rule: a finding of discrimination, the Commission changing the result under review, and relief to the complainant, scored and capped. The cap keeps a big week affordable.
4. `digest.py` sends the picks' full text to Claude Opus 5.5 in one batch, capped at $3 a run, and checks every quote with `verify.py`. It also flags any pick where the model's reading of "was discrimination found" disagrees with the extracted field.
5. `audit.py` re-fetches each decision, extracts the text a second way, and rechecks every quote, page and number. Results go in `digests/proof/`, with a one-line result in the digest. If a quote can't be confirmed the run is marked failed, but the digest still goes out.
6. The digest goes in `digests/` and gets posted as a GitHub issue. Nothing new, no issue.
7. `newsletter.py` turns the digest into the "EEOC decisions" email of the Federal Data Stories newsletter (Buttondown, via [topic-mail](https://github.com/abigailhaddad/topic-mail)): a one-number lead, one bullet per pick, and a link to the methods page (`methods/eeoc.md`, shown at data-stories.abigailhaddad.com/eeoc/#how). Each bullet is an outcome line that code writes from extracted fields (agency, date, what the Commission did, whether discrimination was found) plus at most one verbatim quote. The email carries no Claude-written prose: Claude's headline is not used, because code can't check a paraphrase. A quote is used only if both quote checks confirmed it and it names no pseudonym, state or city. Scheduled runs send only when the repository variable `SEND_ENABLED` is `true`, and otherwise save a draft. A real send commits `posts/eeoc/<week>.md`, which the hub reads with a read-only deploy key.

Things to know:
- EEOC posts in lumps, not a steady flow, and often long after deciding. The digest is about what was posted, not what was decided that week.
- Complainants appear in the decisions under EEOC's random pseudonyms. The summaries leave out the pseudonym and describe the job in general terms, with no facility or city.

## Running

    python -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python src/digest.py --no-read      # counts and picks only, no model
    ANTHROPIC_API_KEY=... .venv/bin/python src/digest.py --dry-run     # token count and cost, submits nothing
    ANTHROPIC_API_KEY=... .venv/bin/python src/digest.py --no-mark     # real run that leaves files undigested
    .venv/bin/python src/audit.py digests/<date>.json
    .venv/bin/python src/newsletter.py digests/<date>.json --mode dry-run --out out   # writes the email only
    .venv/bin/pip install pytest && .venv/bin/python -m pytest tests

## License

MIT (see `LICENSE`).
