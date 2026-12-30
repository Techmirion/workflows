"""The `sanitize` workflow: remove agent attribution from text already posted on GitHub.

On the free plan nothing can stop a PR body, an issue, a comment, a review or release
notes from being posted with a "Generated with …" line or a session link in it. This is
the after-the-fact fix (git.md 5, ai-guardrails.md 3): for one GitHub event it reads the
text as it is NOW (not the copy in the event, which may be stale), removes the agent lines
with `fmt.strip_attribution` (the one definition, shared with the hooks and CI), and writes
it back only when something changed.

It never loops on its own edit:
- `fmt.strip_attribution` is idempotent, so the `edited` event that our edit causes finds
  nothing to remove and writes nothing;
- the edit is made with the job's GITHUB_TOKEN, and GitHub starts no workflow run for an
  event caused by that token;
- an event sent by `github-actions[bot]` is skipped before anything is read.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from . import fmt

#: The account the job's GITHUB_TOKEN acts as.
SELF_LOGINS = ("github-actions[bot]",)


class ApiError(RuntimeError):
    def __init__(self, status: int | None, msg: str):
        super().__init__(msg)
        self.status = status


def target(event_name: str, event: dict, repo: str):
    """What the event's text is and where it lives: a dict with `what`, `path` (REST path to
    GET), `method` and `field`, or None when the event carries no text we edit."""
    action = event.get("action")
    if event_name in ("pull_request", "pull_request_target") and action in ("opened", "edited", "reopened"):
        n = event["pull_request"]["number"]
        return {"what": f"PR #{n} body", "path": f"repos/{repo}/pulls/{n}", "method": "PATCH", "field": "body"}
    if event_name == "issues" and action in ("opened", "edited", "reopened"):
        n = event["issue"]["number"]
        return {"what": f"issue #{n} body", "path": f"repos/{repo}/issues/{n}", "method": "PATCH", "field": "body"}
    if event_name == "issue_comment" and action in ("created", "edited"):
        c = event["comment"]["id"]
        return {"what": f"comment {c} on #{event['issue']['number']}", "path": f"repos/{repo}/issues/comments/{c}",
                "method": "PATCH", "field": "body"}
    if event_name == "pull_request_review" and action in ("submitted", "edited"):
        n, r = event["pull_request"]["number"], event["review"]["id"]
        return {"what": f"review {r} on PR #{n}", "path": f"repos/{repo}/pulls/{n}/reviews/{r}",
                "method": "PUT", "field": "body"}
    if event_name == "pull_request_review_comment" and action in ("created", "edited"):
        c = event["comment"]["id"]
        return {"what": f"review comment {c} on PR #{event['pull_request']['number']}",
                "path": f"repos/{repo}/pulls/comments/{c}", "method": "PATCH", "field": "body"}
    if event_name == "release" and action in ("published", "edited", "created", "released", "prereleased"):
        r = event["release"]["id"]
        return {"what": f"release {event['release'].get('tag_name') or r} notes", "path": f"repos/{repo}/releases/{r}",
                "method": "PATCH", "field": "body"}
    return None


def gh_api(method: str, path: str, payload: dict | None = None) -> dict:
    """The GitHub REST API with the token in GH_TOKEN; the team runner has no `gh`. Raises ApiError
    with the HTTP status when it fails (None when GitHub was not reached)."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ApiError(None, "no token: set GH_TOKEN")
    base = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(f"{base}/{path.lstrip('/')}", data=body, method=method, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "techmirion-workflows",
        **({"Content-Type": "application/json"} if body is not None else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        raise ApiError(e.code, f"{method} {path}: HTTP {e.code} {detail}") from None
    except OSError as e:  # URLError and timeouts
        raise ApiError(None, f"{method} {path}: {e}") from None
    return json.loads(raw) if raw.strip() else {}


def sanitize_event(event_name: str, event: dict, repo: str, api=gh_api, dry_run: bool = False) -> dict:
    """Sanitize the text of one event. Returns {"status", "what", "removed"}; status is one of
    `skipped` (not ours to look at), `clean` (nothing to remove), `edited`, `would-edit` (dry run),
    `denied` (the token may not edit it: a fork's PR, someone's review)."""
    sender = (event.get("sender") or {}).get("login") or ""
    if sender in SELF_LOGINS:
        return {"status": "skipped", "what": f"an event sent by {sender} (our own edit)", "removed": []}
    t = target(event_name, event, repo)
    if t is None:
        return {"status": "skipped", "what": f"{event_name}/{event.get('action')}: no text to check", "removed": []}
    try:
        current = api("GET", t["path"]).get(t["field"]) or ""
    except ApiError as e:
        if e.status in (403, 404):
            return {"status": "denied", "what": t["what"], "removed": [], "error": str(e)}
        raise
    new, removed = fmt.strip_attribution(current)
    if not removed:
        return {"status": "clean", "what": t["what"], "removed": []}
    if dry_run:
        return {"status": "would-edit", "what": t["what"], "removed": removed}
    try:
        api(t["method"], t["path"], {t["field"]: new})
    except ApiError as e:
        if e.status in (403, 404, 422):
            return {"status": "denied", "what": t["what"], "removed": removed, "error": str(e)}
        raise
    return {"status": "edited", "what": t["what"], "removed": removed}
