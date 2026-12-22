"""Recorded passes of the `checks` workflow: do not test again a tree that already passed.

A green run with `reuse-pass: true` uploads a small artifact named after what it tested
(`pass_key`). A push looks for that artifact and, when it comes from a successful run of the same
workflow file, skips setup, tests and lint. gitleaks and the attribution checks always run.

There is no separate rule for changes to `.github/` or a lockfile: the key holds the git tree, which
is every file of the repo, so a pass is only ever found for exactly the same files.
"""
from __future__ import annotations

import hashlib
import json

PREFIX = "checks-pass-"
#: How many artifacts of one name are looked at (each costs an API call). Re-runs can leave a few.
MAX_LOOKED_AT = 5


def pass_key(tree: str, inputs: dict, automation_tree: str) -> str:
    """What a pass is good for: the tree of the tested commit (for a PR, of the merge commit), all
    inputs of the caller (commands, versions, runner, workflows-ref), and the tree of the shared
    automation, because `v1` moves."""
    if not tree or not automation_tree:
        raise ValueError("no git tree to make a key from")
    facts = json.dumps([tree, inputs, automation_tree], sort_keys=True)
    return hashlib.sha256(facts.encode()).hexdigest()


def workflow_path(workflow_ref: str, repo: str) -> str:
    """`.github/workflows/checks.yml` from GITHUB_WORKFLOW_REF (`owner/repo/<path>@<ref>`): the
    caller's file, also inside a reusable workflow."""
    path = workflow_ref.split("@", 1)[0]
    if not path.startswith(f"{repo}/"):
        raise ValueError(f"unexpected workflow ref {workflow_ref!r}")
    return path[len(repo) + 1:]


def run_counts(run: dict, *, repo: str, path: str) -> bool:
    """A run whose pass may be reused: finished green, of the same workflow file, and not from a
    fork, whose PR can change the workflow that uploads the artifact."""
    return (run.get("status") == "completed" and run.get("conclusion") == "success"
            and (run.get("path") or "").split("@", 1)[0] == path
            and (run.get("head_repository") or {}).get("full_name") == repo)


def find_pass(forge, key: str, *, path: str) -> dict | None:
    """The run that recorded this pass, or None. The name of an artifact proves nothing, so the run
    it belongs to is read and checked."""
    name = PREFIX + key
    found = [a for a in forge.artifacts(name) if a.get("name") == name and not a.get("expired", True)]
    for artifact in found[:MAX_LOOKED_AT]:
        run_id = (artifact.get("workflow_run") or {}).get("id")
        run = forge.workflow_run(run_id) if run_id else None
        if run and run_counts(run, repo=forge.repo, path=path):
            return run
    return None
