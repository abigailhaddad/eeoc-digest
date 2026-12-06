"""The email step is topic-mail's send-mode action (dispatches default to a dry run), and the notify job is
topic-mail's notify workflow: it opens an issue when a real run fails or is cancelled; dry-run and example dispatches
are tests and open none."""
from pathlib import Path

import yaml

TM = "abigailhaddad/topic-mail/.github/"
PIN = "@15335284bae4b61bf3212f8d4fb349de39259eed"
WF = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github" / "workflows" / "weekly.yml").read_text())
NOTIFY = WF["jobs"]["notify"]
STEP = next(s for s in WF["jobs"]["weekly"]["steps"] if s.get("id") == "newsletter")
REQS = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text()


def test_topic_mail_is_pinned_to_one_commit_everywhere():
    assert f"topic-mail @ git+https://github.com/abigailhaddad/topic-mail{PIN}" in REQS
    assert STEP["uses"] == TM + "actions/send-mode" + PIN
    assert NOTIFY["uses"] == TM + "workflows/notify.yml" + PIN


def test_email_step_uses_send_mode_with_dry_run_as_the_dispatch_default():
    w = STEP["with"]
    assert w["default-mode"] == "dry-run"
    assert w["example"] == "${{ inputs.example }}" and w["mode"] == "${{ inputs.mode }}"
    assert w["send-enabled"] == "${{ vars.SEND_ENABLED }}"
    assert "${{" not in w["run"]   # inputs reach the command through env, not pasted into the script
    assert '"$@"' in w["run"] and "src/newsletter.py" in w["run"]
    assert STEP["continue-on-error"] is True   # the digest and state are still committed; a later step fails the run


def test_notify_job_calls_topic_mail_with_only_issue_permission():
    assert NOTIFY["needs"] == "weekly"
    assert NOTIFY["if"] == "always()"
    assert NOTIFY["permissions"] == {"issues": "write"}
    assert WF["permissions"]["contents"] == "write"          # the workflow's own permissions are unchanged
    w = NOTIFY["with"]
    assert w["result"] == "${{ needs.weekly.result }}"
    assert w["title"] == "EEOC decisions weekly run failed"
    assert w["example"] == "${{ inputs.example == true }}" and w["mode"] == "${{ inputs.mode || '' }}"
    assert w["show_event"] is True


def test_a_scheduled_dispatch_acts_as_the_scheduled_run():
    # The newsletter-cron Worker (abigailhaddad/topic-mail cron-trigger/) starts the Monday run with a dispatch,
    # scheduled: true, because GitHub's schedule fired hours late or not at all. send-mode gives it the scheduled run's
    # arguments (not the dispatch's dry-run default) and notify treats it as a real run. The keepalive already runs on
    # both events; nothing else tells them apart.
    assert list(WF[True]) == ["workflow_dispatch"]   # no GitHub schedule: only the Worker's dispatch starts the run
    assert WF[True]["workflow_dispatch"]["inputs"]["scheduled"] == {
        "description": "Act as the scheduled run (used by the newsletter-cron Worker)", "type": "boolean", "default": False}
    assert STEP["with"]["scheduled"] == "${{ inputs.scheduled }}"
    assert NOTIFY["with"]["scheduled"] == "${{ inputs.scheduled == true }}"
    text = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "weekly.yml").read_text()
    assert text.count("event_name") == 2
    assert "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')" in text


def test_files_are_marked_digested_only_after_the_newsletter_step_succeeded_and_before_the_commit():
    steps = WF["jobs"]["weekly"]["steps"]
    names = [x.get("name", "") for x in steps]
    mark = next(x for x in steps if "digested" in x.get("name", "") and "Mark" in x["name"])
    assert "steps.newsletter.outcome == 'success'" in mark["if"]
    assert "mark_digested.py" in mark["run"]
    assert names.index(mark["name"]) < names.index("Commit the digest, state and sent edition")
    assert names.index("Newsletter email (Federal Data Stories, topic \"EEOC decisions\")") < names.index(mark["name"])


def _marks(example=False, scheduled=False, mode="dry-run", outcome="success"):
    """Evaluate the mark step's `if:` the way Actions would, for the inputs it uses."""
    cond = WF_MARK_IF.strip()[3:-2].strip()
    env = {"steps": type("S", (), {"newsletter": type("N", (), {"outcome": outcome})})(),
           "inputs": type("I", (), {"example": example, "scheduled": scheduled, "mode": mode})()}
    py = cond.replace("&&", " and ").replace("||", " or ").replace("!inputs", "not inputs")
    return eval(py, {}, env)


WF_MARK_IF = next(x for x in WF["jobs"]["weekly"]["steps"] if x.get("name", "").startswith("Mark"))["if"]


def test_dry_run_and_example_dispatches_never_mark_files_digested():
    assert not _marks(mode="dry-run")
    assert not _marks(mode="draft", example=True)
    assert not _marks(mode="send", example=True)
    assert not _marks(scheduled=True, example=True)
    assert not _marks(mode="send", outcome="failure")


def test_scheduled_runs_and_real_draft_or_send_dispatches_mark():
    assert _marks(scheduled=True, mode="dry-run")   # the Worker's dispatch: send-mode gives it the scheduled run's mode
    assert _marks(mode="draft") and _marks(mode="send")
