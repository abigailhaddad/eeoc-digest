Federal-sector appeals decisions that first appeared on EEOC's decisions listing that week, picked by a fixed score and shown with a code-written outcome line and one quote. Not affiliated with EEOC.

- Data: [EEOC's decisions listing](https://www.eeoc.gov/federal-sector/appellate-decisions), with fields extracted from each decision, [published on Hugging Face](https://huggingface.co/datasets/abigailhaddad/eeoc-appellate-decisions)
- Selection: a fixed score on the extracted fields ([pick.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/pick.py))
- Claude: reads each picked decision in full and picks the outcome and the passages to quote ([config/eeoc.yaml](https://github.com/abigailhaddad/eeoc-digest/blob/main/config/eeoc.yaml), [read.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/read.py))
- Outcome line: written by code from the extracted fields and Claude's reading, and left out where they disagree ([newsletter.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/newsletter.py))
- Quote checks: word for word against the decision, then again against a second download and extraction ([verify.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/verify.py), [audit.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/audit.py))
- Privacy checks: pseudonyms, states and cities kept out of the email ([newsletter.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/newsletter.py))
- Unusual this week: the week's rates compared with all decisions in the dataset (counts in [stats.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/stats.py), cutoffs in [newsletter.py](https://github.com/abigailhaddad/eeoc-digest/blob/main/src/newsletter.py))
- Caveat: no person checks the outcome lines against the decision; read the decision before relying on one.
- Caveat: the fields are extracted by a model, so a decision can be listed or left out because of an extraction error.
