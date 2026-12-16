"""The sanitize workflow's script: agent attribution removed from posted text (git.md 5)."""
import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT
from tmflow import sanitize

SIGNED = "Fixes #3\n\nThe X-Omicron-Priority header is read now.\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
CLEAN = "Fixes #3\n\nThe X-Omicron-Priority header is read now.\n"


class FakeApi:
    """GitHub, as far as sanitize sees it: one text per path."""

    def __init__(self, texts, deny=None):
        self.texts, self.deny, self.calls = dict(texts), deny or {}, []

    def __call__(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if (method, path) in self.deny:
            raise sanitize.ApiError(self.deny[(method, path)], "denied")
        if method == "GET":
            return {"body": self.texts.get(path)}
        self.texts[path] = payload["body"]
        return {}


EVENTS = [
    ("pull_request", {"action": "opened", "pull_request": {"number": 7}}, "repos/T/a/pulls/7", "PATCH"),
    ("pull_request", {"action": "edited", "pull_request": {"number": 7}}, "repos/T/a/pulls/7", "PATCH"),
    ("issues", {"action": "opened", "issue": {"number": 8}}, "repos/T/a/issues/8", "PATCH"),
    ("issue_comment", {"action": "created", "issue": {"number": 8}, "comment": {"id": 99}},
     "repos/T/a/issues/comments/99", "PATCH"),
    ("pull_request_review", {"action": "submitted", "pull_request": {"number": 7}, "review": {"id": 5}},
     "repos/T/a/pulls/7/reviews/5", "PUT"),
    ("pull_request_review_comment", {"action": "edited", "pull_request": {"number": 7}, "comment": {"id": 6}},
     "repos/T/a/pulls/comments/6", "PATCH"),
    ("release", {"action": "published", "release": {"id": 4, "tag_name": "v1.2.3"}}, "repos/T/a/releases/4", "PATCH"),
]


@pytest.mark.parametrize("name,event,path,method", EVENTS, ids=[f"{e[0]}-{e[1]['action']}" for e in EVENTS])
def test_each_event_is_cleaned_once(name, event, path, method):
    api = FakeApi({path: SIGNED})
    res = sanitize.sanitize_event(name, {**event, "sender": {"login": "fotis"}}, "T/a", api=api)
    assert res["status"] == "edited" and len(res["removed"]) == 1
    assert api.texts[path] == CLEAN
    assert api.calls == [("GET", path, None), (method, path, {"body": CLEAN})]
    # the `edited` event of our own edit: nothing to remove, nothing written (no loop)
    again = sanitize.sanitize_event(name, {**event, "action": "edited", "sender": {"login": "fotis"}}, "T/a", api=api)
    assert again["status"] == "clean"
    assert [c[0] for c in api.calls] == ["GET", method, "GET"]


def test_its_own_edits_are_skipped_before_anything_is_read():
    api = FakeApi({"repos/T/a/pulls/7": SIGNED})
    ev = {"action": "edited", "pull_request": {"number": 7}, "sender": {"login": "github-actions[bot]"}}
    assert sanitize.sanitize_event("pull_request", ev, "T/a", api=api)["status"] == "skipped"
    assert api.calls == []


@pytest.mark.parametrize("text", [None, "", CLEAN, "feat(m22): training omicron\n\nGenerated with pip-tools\n",
                                  "Model: Omicron-2 (checkpoint 4500)\nomicron-evals 0.4 is out\n"])
def test_clean_text_and_product_mentions_are_never_edited(text):
    api = FakeApi({"repos/T/a/issues/8": text})
    res = sanitize.sanitize_event("issues", {"action": "opened", "issue": {"number": 8}}, "T/a", api=api)
    assert res["status"] == "clean" and [c[0] for c in api.calls] == ["GET"]


def test_the_text_is_read_fresh_not_from_the_event():
    api = FakeApi({"repos/T/a/issues/8": CLEAN})
    ev = {"action": "edited", "issue": {"number": 8, "body": SIGNED}}  # stale copy in the event
    assert sanitize.sanitize_event("issues", ev, "T/a", api=api)["status"] == "clean"


def test_other_actions_are_skipped():
    for name, ev in (("pull_request", {"action": "synchronize", "pull_request": {"number": 7}}),
                     ("issue_comment", {"action": "deleted", "issue": {"number": 1}, "comment": {"id": 2}}),
                     ("pull_request_review", {"action": "dismissed", "pull_request": {"number": 7}, "review": {"id": 1}}),
                     ("push", {})):
        assert sanitize.sanitize_event(name, ev, "T/a", api=FakeApi({}))["status"] == "skipped"


def test_dry_run_edits_nothing():
    api = FakeApi({"repos/T/a/issues/8": SIGNED})
    res = sanitize.sanitize_event("issues", {"action": "opened", "issue": {"number": 8}}, "T/a", api=api, dry_run=True)
    assert res["status"] == "would-edit" and api.texts["repos/T/a/issues/8"] == SIGNED


def test_a_token_that_may_not_edit_is_a_warning_not_a_crash():
    path = "repos/T/a/pulls/7"
    api = FakeApi({path: SIGNED}, deny={("PATCH", path): 403})
    res = sanitize.sanitize_event("pull_request", {"action": "opened", "pull_request": {"number": 7}}, "T/a", api=api)
    assert res["status"] == "denied" and res["removed"]
    api = FakeApi({path: SIGNED}, deny={("PATCH", path): 500})
    with pytest.raises(sanitize.ApiError):
        sanitize.sanitize_event("pull_request", {"action": "opened", "pull_request": {"number": 7}}, "T/a", api=api)


def _fake_gh(tmp_path, body):
    """A `gh` that answers GET with `body` and records what it was sent."""
    d = tmp_path / "bin"
    d.mkdir()
    log = tmp_path / "gh.log"
    (tmp_path / "body.json").write_text(json.dumps({"body": body}))
    (d / "gh").write_text(
        "#!/bin/sh\n"
        f"echo \"$*\" >> {log}\n"
        "case \"$*\" in\n"
        f"  *'-X GET'*) cat {tmp_path / 'body.json'} ;;\n"
        f"  *) cat > {tmp_path / 'sent.json'}; echo '{{}}' ;;\n"
        "esac\n")
    (d / "gh").chmod(0o755)
    return d, log


def test_cli_edits_through_gh(tmp_path):
    d, log = _fake_gh(tmp_path, SIGNED)
    ev = tmp_path / "event.json"
    ev.write_text(json.dumps({"action": "created", "issue": {"number": 8}, "comment": {"id": 99}}))
    summary = tmp_path / "summary.md"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "tm.py"), "sanitize", "--event", str(ev),
                        "--event-name", "issue_comment", "--repo", "T/a"], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GITHUB_STEP_SUMMARY": str(summary)})
    assert p.returncode == 0, p.stderr
    assert json.loads((tmp_path / "sent.json").read_text()) == {"body": CLEAN}
    assert "-X PATCH" in log.read_text() and "repos/T/a/issues/comments/99" in log.read_text()
    assert "edited" in summary.read_text() and "removed" in summary.read_text()


def test_cli_strip_attribution(tmp_path):
    f = tmp_path / "body.md"
    f.write_text(SIGNED)
    tm = [sys.executable, str(ROOT / "scripts" / "tm.py"), "strip-attribution"]
    p = subprocess.run(tm + [str(f)], capture_output=True, text=True)
    assert p.returncode == 1 and p.stdout == CLEAN and "removed:" in p.stderr
    p = subprocess.run(tm, input=CLEAN, capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout == CLEAN
