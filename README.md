# eeoc-digest

A weekly digest of the federal-sector appeals decisions EEOC posts, and the "EEOC decisions" email of the Federal Data Stories newsletter.

Unofficial; not affiliated with EEOC. Code keeps complainants' pseudonyms, states and cities out of the emails. Read a decision before relying on its one-line description or outcome: no person checks them.

## Links

- Website, archive and sign-up: [EEOC decisions on Federal Data Stories](https://data-stories.abigailhaddad.com/eeoc/), with "How this is made" on the same page (written from [`methods/eeoc.md`](methods/eeoc.md))
- Data: [the decisions and their extracted fields on Hugging Face](https://huggingface.co/datasets/abigailhaddad/eeoc-appellate-decisions), collected by [eeoc-appellate-decisions](https://github.com/abigailhaddad/eeoc-appellate-decisions); this repo only reads it
- Weekly digests: [`digests/`](digests/), with quote audits in [`digests/proof/`](digests/proof/)

## How it works

- [`.github/workflows/weekly.yml`](.github/workflows/weekly.yml): the schedule, the spending limit (over it the run fails and nothing is sent), and when the email saves a draft or sends; a failed Claude call (an outage, overload or an out-of-credit key), a missing API key, or more than half of the picked decisions failing to download or read holds the send (a draft is saved and the run fails); one decision that fails alone goes out as a plain line and is logged
- [`data.py`](src/data.py): the decisions first listed since the last digest
- [`stats.py`](src/stats.py): counts from the extracted fields, no model
- [`pick.py`](src/pick.py): which decisions are read in full, by a fixed score
- [`config/eeoc.yaml`](config/eeoc.yaml): Claude's prompts, model and settings, used by [`read.py`](src/read.py), [`digest.py`](src/digest.py) and [`newsletter.py`](src/newsletter.py) (the subject), and every word of the email (topic name, subject, outcome sentences, the code-only line about a case) except the footer line, which comes from [topic-mail](https://github.com/abigailhaddad/topic-mail)
- [`verify.py`](src/verify.py) and [`audit.py`](src/audit.py): every quote in the digest, and the email's one line about each case, checked against the decision, then again against a second download
- [`newsletter.py`](src/newsletter.py): the email, with its privacy and style checks

## Running locally

```
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python src/digest.py --no-read                                  # counts and picks only, no model
.venv/bin/python src/newsletter.py digests/<date>.json --mode dry-run --out out
.venv/bin/python -m pytest tests
```

## License

MIT (see [`LICENSE`](LICENSE)).
