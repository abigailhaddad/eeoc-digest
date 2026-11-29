"""README.md stays short enough not to go out of date: no model ids, dollar amounts or numbers in its prose
(counts, dates, thresholds, schedules belong in the files it links to), it links the data and the website, and its
relative links point at files that exist."""
from pathlib import Path

from topic_mail import checks

README = Path(__file__).resolve().parents[1] / "README.md"
MUST_LINK = ["https://huggingface.co/datasets/abigailhaddad/eeoc-appellate-decisions", "https://data-stories.abigailhaddad.com/eeoc/"]


def test_readme():
    assert not checks.readme_problems(README, must_link=MUST_LINK)
