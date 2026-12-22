"""Command line of the shared automation: `python3 scripts/tm.py <command> ...`.

The reusable workflows call these commands; people can run them locally too.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import checks, fmt, gitutil, labels, passes, releaselib, repoinit, reviewers, sanitize
from .forge import ForgeError, GitHubForge, make_forge


def _gha() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def _emit(level: str, msg: str) -> None:
    if _gha():
        print(f"::{level}::" + msg.replace("%", "%25").replace("\n", "%0A"))
    else:
        print(f"{level}: {msg}", file=sys.stderr if level == "error" else sys.stdout)


def _summary(text: str) -> None:
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def _output(name: str, value: str) -> None:
    """A step output, when run by GitHub Actions."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def _forge(a):
    kw = {}
    if a.forge == "local":
        kw = {"origin": a.origin, "state": a.state, "workdir": a.workdir}
    return make_forge(a.forge, a.repo, **kw)


def _event(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _print_problems(problems, strict):
    for p in problems:
        print(f"{'error' if strict else 'warning'}: {p}")
    if not problems:
        print("ok")
    return 1 if (strict and problems) else 0


# --- format ---------------------------------------------------------------

def cmd_check_branch(a):
    return _print_problems(fmt.check_branch(a.name), a.strict)


def cmd_check_subject(a):
    return _print_problems(fmt.check_subject(a.subject), a.strict)


def cmd_check_title(a):
    return _print_problems(fmt.check_title(a.title), a.strict)


def cmd_check_body(a):
    body = Path(a.file).read_text(encoding="utf-8")
    return _print_problems(fmt.check_body(body, branch_issue=fmt.issue_from_branch(a.branch or "")), a.strict)


def cmd_check_commits(a):
    return _print_problems(checks.commit_problems(a.range, cwd=a.git_dir), a.strict)


def cmd_check_format(a):
    try:
        ev = _event(a.event)
        if a.event_name in ("pull_request", "pull_request_target") and "pull_request" in ev:
            problems = checks.pr_problems(ev, cwd=a.git_dir)
        elif a.event_name == "push":
            problems = checks.push_problems(ev, cwd=a.git_dir)
        else:
            problems = []
    except Exception as e:  # a format check must never turn into a blocker
        problems = [f"the format checks could not run: {type(e).__name__}: {e}"]
    checks.report(problems)
    return 0  # warnings only, never a blocker (git.md 14)


def _trailer_errors(problems) -> int:
    gha = os.environ.get("GITHUB_ACTIONS") == "true"
    for p in problems:
        if gha:
            msg = p.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title=trailers::{msg}")
        else:
            print(f"error: {p}")
    return 1 if problems else 0


def cmd_check_pr_text(a):
    """The title and body of a PR, from its event (the `pr-text` workflow): a line that names the
    agent fails, a format problem warns."""
    try:
        pr = _event(a.event)["pull_request"]
        problems, warnings = checks.pr_text_agent_problems(pr), checks.pr_text_problems(pr)
    except Exception as e:  # fail closed, like check-trailers
        problems, warnings = [f"the PR text check could not run: {type(e).__name__}: {e}"], []
    checks.report(warnings)
    if not problems:
        print("PR text: no agent named in the title or body")
    return _trailer_errors(problems)


def cmd_check_trailers(a):
    """Fails on attribution (git.md 5): a `Co-Authored-By:` trailer or a line that names the agent,
    an agent or operator as author, committer or tagger, a branch or PR under an agent's name.
    Blocking, unlike the format checks."""
    try:
        if a.range:
            problems = checks.trailer_problems(a.range, cwd=a.git_dir)
        elif a.event and a.event_name:
            ev = _event(a.event)
            problems = checks.event_trailer_problems(a.event_name, ev, cwd=a.git_dir, pr_text=a.pr_text == "fail")
            if a.pr_text == "warn" and "pull_request" in ev:
                for p in checks.pr_text_agent_problems(ev["pull_request"]):
                    _emit("warning", f"{p} (the pr-text check fails on it)")
        else:
            problems = ["give a RANGE, or --event and --event-name"]
    except Exception as e:  # fail closed: an unchecked push is not a clean one
        problems = [f"the trailer check could not run: {type(e).__name__}: {e}"]
    if not problems:
        print("trailers: no Co-Authored-By, no agent named, no agent as author, committer or tagger")
    return _trailer_errors(problems)


def cmd_sanitize(a):
    """Remove agent attribution lines from the text of one GitHub event (the `sanitize` workflow)."""
    try:
        res = sanitize.sanitize_event(a.event_name, _event(a.event), a.repo, dry_run=a.dry_run)
    except (sanitize.ApiError, KeyError, ValueError) as e:
        _emit("error", f"sanitize could not run: {type(e).__name__}: {e}")
        return 1
    if res["status"] == "denied":
        _emit("warning", f"{res['what']}: has {len(res['removed']) or 'maybe some'} agent line(s), but this token may not "
              f"edit it ({res.get('error')}); the person who posted it removes them")
    lines = [f"sanitize: {res['what']}: {res['status']}"] + [f"- removed: `{r[:100]}`" for r in res["removed"]]
    _summary("\n".join(lines))
    return 0


def cmd_strip_attribution(a):
    """Print a file (or stdin) without its agent lines; exit 1 if any was removed."""
    text = sys.stdin.read() if a.file in (None, "-") else Path(a.file).read_text(encoding="utf-8")
    new, removed = fmt.strip_attribution(text)
    sys.stdout.write(new)
    for r in removed:
        print(f"removed: {r}", file=sys.stderr)
    return 1 if removed else 0


def cmd_secret_scan(a):
    ev = _event(a.event) if a.event else {}
    rng = checks.scan_range(a.event_name or "", ev)
    argv = [a.gitleaks, "git", "--redact", "--no-banner", "--verbose", "--log-level", "warn"]
    if rng:
        argv += ["--log-opts", rng]
    argv.append(a.source)
    print("gitleaks scan:", f"commits {rng}" if rng else "the whole history")
    return subprocess.run(argv).returncode


def cmd_find_pass(a):
    """The key of this checks run and, on a push, whether an earlier run already passed with it.
    Step outputs: `key`, and `reused=true` only when a pass was found. Whatever goes wrong here
    means that the tests run: it never fails the job and never skips by mistake."""
    try:
        tree = gitutil.tree(cwd=a.git_dir)
        key = passes.pass_key(tree, json.loads(os.environ["CHECKS_INPUTS"]), gitutil.tree(cwd=a.automation_dir))
        Path(a.record).write_text(json.dumps({"key": key, "tree": tree}) + "\n", encoding="utf-8")
        _output("key", key)
        if a.event_name != "push":
            print(f"pass: tree {tree[:7]} is tested here, and recorded if everything passes")
            return 0
        path = passes.workflow_path(os.environ["GITHUB_WORKFLOW_REF"], a.repo)
        run = passes.find_pass(GitHubForge(a.repo), key, path=path)
        if run:
            line = (f"pass: reused from run {run['html_url']} ({run['event']}, {run['head_sha'][:7]}), which tested the "
                    f"same tree {tree[:7]}: setup, tests and lint are skipped")
            _summary(line)
            _output("reused", "true")
        else:
            _summary(f"pass: none recorded for tree {tree[:7]}, so everything runs")
    except Exception as e:  # fail open to testing, never to skipping
        _emit("warning", f"pass: could not look for a recorded pass, so everything runs: {type(e).__name__}: {e} "
              "(the caller needs `actions: read`)")
    return 0


# --- reviewers and cleanup -----------------------------------------------

def cmd_assign_reviewers(a):
    forge = _forge(a)
    text = None
    for path in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        text = forge.get_file(path, a.base)
        if text is not None:
            break
    co = reviewers.parse_codeowners(text or "")
    users, teams, warnings = reviewers.pick_reviewers(a.author, co["owner"], co["deputy"])
    for w in warnings:
        _emit("warning", w)
    if users or teams:
        forge.request_reviewers(a.pr, users, teams)
        _summary(f"PR #{a.pr} by {a.author}: review requested from {', '.join(users + ['team ' + t for t in teams])}")
    else:
        _summary(f"PR #{a.pr} by {a.author}: no reviewer requested")
    return 0


def cmd_cleanup(a):
    forge = _forge(a)
    if a.event:
        ev = _event(a.event)
        pr = ev["pull_request"]
        facts = {
            "number": pr["number"], "merged": bool(pr.get("merged")), "head": pr["head"]["ref"],
            "head_repo": (pr["head"].get("repo") or {}).get("full_name"),
            "base_repo": (pr["base"].get("repo") or {}).get("full_name"),
            "head_sha": pr["head"]["sha"],
            "default_branch": (ev.get("repository") or {}).get("default_branch") or "main",
        }
    else:
        pr = forge.get_pr(a.pr)
        facts = {"number": pr["number"], "merged": pr["merged"], "head": pr["head"], "head_repo": pr["head_repo"],
                 "base_repo": pr["base_repo"], "head_sha": pr["head_sha"], "default_branch": forge.default_branch()}
    branch_sha = forge.branch_sha(facts["head"]) if facts["head_repo"] == facts["base_repo"] else None
    others = [p for p in forge.open_prs(head=facts["head"]) if p["number"] != facts["number"]]
    delete, reason = releaselib.plan_cleanup(
        merged=facts["merged"], head=facts["head"], head_repo=facts["head_repo"], base_repo=facts["base_repo"],
        default_branch=facts["default_branch"], protected=a.protected.split(), branch_sha=branch_sha,
        pr_head_sha=facts["head_sha"], other_open_prs=len(others))
    if delete and not a.dry_run and not forge.delete_branch(facts["head"]):
        delete, reason = False, f"`{facts['head']}` was already gone when the delete ran"
    _summary(f"cleanup PR #{facts['number']}: {'delete' if delete else 'keep'} `{facts['head']}`: {reason}"
             + (" (dry run)" if a.dry_run and delete else ""))
    return 0


# --- releases ---------------------------------------------------------------

def _fetch(a):
    if a.fetch:
        gitutil.git("fetch", "-q", "--prune", "--tags", "--force", a.remote, cwd=a.git_dir)


def cmd_release_pr(a):
    forge = _forge(a)
    _fetch(a)
    main_ref, dev_ref = f"{a.remote}/main", f"{a.remote}/dev"
    main_sha, dev_sha = gitutil.rev(main_ref, cwd=a.git_dir), gitutil.rev(dev_ref, cwd=a.git_dir)
    anc = gitutil.is_ancestor(main_sha, dev_sha, cwd=a.git_dir)
    commits = gitutil.first_parent_commits(main_sha, dev_sha, cwd=a.git_dir) if anc else []
    prs = {c["number"]: forge.get_pr(c["number"]) or {} for c in commits if c["number"]}
    entries, warnings = releaselib.collect_entries(commits, prs)
    for w in warnings:
        _emit("warning", w)
    try:
        plan = releaselib.plan_release_pr(
            version=a.version, summary=a.summary, tags=gitutil.tags(cwd=a.git_dir), main_sha=main_sha,
            dev_sha=dev_sha, main_is_ancestor_of_dev=anc, entries=entries,
            open_release_prs=forge.open_prs(head="dev", base="main"))
    except releaselib.Refused as r:
        for reason in r.reasons:
            _emit("error", f"release-pr refused: {reason}")
        return 1
    if a.dry_run:
        _summary(f"(dry run) would open: {plan['title']}\n\n{plan['body']}")
        return 0
    pr = forge.create_pr(plan["title"], plan["body"], head="dev", base="main")
    _summary(f"opened release PR #{pr['number']}: {plan['title']}\n\n{plan['body']}")
    return 0


def _merged_prs_for(forge, sha, git_dir):
    prs = [p for p in forge.prs_for_commit(sha) if p.get("merged") and p.get("merge_commit_sha") == sha]
    if prs:
        return prs
    subject = gitutil.git("log", "-1", "--format=%s", sha, cwd=git_dir).strip()
    m = gitutil.MERGE_PR_RE.match(subject)
    if m:
        pr = forge.get_pr(int(m.group("number")))
        if pr and pr.get("merged") and pr.get("merge_commit_sha") == sha:
            return [pr]
    return []


def cmd_release(a):
    forge = _forge(a)
    _fetch(a)
    sha = gitutil.rev(a.sha, cwd=a.git_dir)
    dev_sha = gitutil.rev(f"{a.remote}/dev", cwd=a.git_dir)
    try:
        plan = releaselib.plan_release(
            sha=sha, prs=_merged_prs_for(forge, sha, a.git_dir), tags=gitutil.tags(cwd=a.git_dir),
            tags_at_sha=gitutil.tags_at(sha, cwd=a.git_dir), release_exists=forge.release_exists,
            sha_is_ancestor_of_dev=gitutil.is_ancestor(sha, dev_sha, cwd=a.git_dir),
            dev_is_ancestor_of_sha=gitutil.is_ancestor(dev_sha, sha, cwd=a.git_dir),
            open_sync_prs=forge.open_prs(head="main", base="dev"), move_major_tag=a.move_major_tag)
    except releaselib.Refused as r:
        for reason in r.reasons:
            _emit("error", f"release refused: {reason}")
        return 1
    for w in plan["warnings"]:
        _emit("warning", w)
    done = []
    tagger = forge.bot_identity(a.app_slug) if plan["actions"] and not a.dry_run else None
    for act in plan["actions"]:
        if a.dry_run:
            done.append(f"(dry run) {act[0]} {act[1]}")
            continue
        if act[0] == "tag":
            forge.create_tag(act[1], sha, act[2], tagger)
            done.append(f"tagged {sha[:7]} as {act[1]} (annotated)")
        elif act[0] == "release":
            forge.create_release(act[1], act[2], act[3])
            done.append(f"GitHub Release {act[2]}")
        elif act[0] == "move-tag":
            forge.move_tag(act[1], act[2])
            done.append(f"moved {act[1]} to {act[2][:7]}")
        elif act[0] in ("fast-forward-dev", "sync-pr"):
            done.append(_sync_dev(forge, act, releaselib.sync_body(plan["version"], {"number": plan["pr"]})))
    head = f"release: {plan['kind']}" + (f" {plan['version']} (PR #{plan.get('pr')})" if plan["version"] else "")
    _summary("\n".join([head] + ([f"- {d}" for d in done] or ["- nothing to do"])))
    return 0


def _sync_dev(forge, act, body):
    """Carry out one action of releaselib.plan_sync; returns what was done."""
    if act[0] == "fast-forward-dev":
        if forge.fast_forward("dev", act[1]):
            return f"fast-forwarded dev to {act[1][:7]}"
        if forge.open_prs(head="main", base="dev"):
            return "dev moved meanwhile; a sync PR is already open"
        pr = forge.create_pr(releaselib.SYNC_TITLE, body, head="main", base="dev")
        return f"dev moved meanwhile: opened sync PR #{pr['number']}"
    pr = forge.create_pr(act[1], act[2], head="main", base="dev")
    return f"dev has moved: opened sync PR #{pr['number']} ({act[1]})"


def cmd_sync_dev(a):
    """After a push to main: fast-forward dev, or open the sync PR. Never tags or releases."""
    forge = _forge(a)
    _fetch(a)
    sha = gitutil.rev(a.sha, cwd=a.git_dir)
    dev_sha = gitutil.try_rev(f"{a.remote}/dev", cwd=a.git_dir)
    prs = _merged_prs_for(forge, sha, a.git_dir)
    body = releaselib.sync_dev_body(sha, prs[0] if prs else None)
    actions, warnings = releaselib.plan_sync(
        sha=sha, dev_exists=dev_sha is not None,
        sha_is_ancestor_of_dev=bool(dev_sha) and gitutil.is_ancestor(sha, dev_sha, cwd=a.git_dir),
        dev_is_ancestor_of_sha=bool(dev_sha) and gitutil.is_ancestor(dev_sha, sha, cwd=a.git_dir),
        open_sync_prs=forge.open_prs(head="main", base="dev") if dev_sha else [], body=body)
    for w in warnings:
        _emit("warning", w)
    done = [f"(dry run) {act[0]} {act[1]}" if a.dry_run else _sync_dev(forge, act, body) for act in actions]
    if not actions and not warnings:
        done = ["dev already contains main"]
    _summary("\n".join([f"sync-dev: main {sha[:7]}"] + [f"- {d}" for d in done or warnings]))
    return 0


# --- labels and repo-init ------------------------------------------------

def cmd_labels(a):
    desired = labels.load_labels(a.labels)
    if a.current_file:
        current = json.loads(Path(a.current_file).read_text(encoding="utf-8"))
    else:
        out = subprocess.run(["gh", "api", "--paginate", f"repos/{a.repo}/labels"],
                             capture_output=True, text=True, check=True).stdout
        current = labels.parse_pages(out)
    cmds = labels.gh_commands(a.repo, labels.plan_labels(desired, current, a.prune))
    if not cmds:
        print("labels: already in step")
    for argv in cmds:
        print(("running: " if a.apply else "(dry run) ") + subprocess.list2cmdline(argv))
        if a.apply:
            subprocess.run(argv, check=True, capture_output=True)
    return 0


def cmd_repo_init(a):
    installs = dict(x.split("=", 1) for x in (a.installation or []))
    steps = repoinit.plan(
        a.repo, visibility=a.visibility, clone=a.clone, owner=a.owner, deputy=a.deputy,
        automation_app_id=a.automation_app_id, installations=installs, app_id_value=a.app_id_value,
        app_key_file=a.app_key_file, hooks=a.hooks, prune_labels=a.prune_labels)
    if not a.apply:
        print(f"# repo-init {a.repo}: DRY RUN, nothing is changed. Add --apply to run it.\n")
        print(repoinit.describe(steps, a.repo))
        return 0
    repoinit.apply(a.repo, steps)  # pragma: no cover
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["doctor"]:  # its own parser, so the skill's standalone copy behaves the same
        from . import doctor
        return doctor.main(argv[1:])
    p = argparse.ArgumentParser(prog="tm.py", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", add_help=False,
                   help="check this clone against the team rules and fix the safe things (tm.py doctor --help)")

    def forge_args(sp):
        sp.add_argument("--repo", required=True, help="owner/name")
        sp.add_argument("--forge", choices=("github", "local"), default="github")
        sp.add_argument("--origin", help="local forge: the bare repo")
        sp.add_argument("--state", help="local forge: the JSON state file")
        sp.add_argument("--workdir", help="local forge: a scratch clone")

    def git_args(sp):
        sp.add_argument("--git-dir", default=".", help="the clone to read git facts from")
        sp.add_argument("--remote", default="origin")
        sp.add_argument("--fetch", action="store_true", help="git fetch the remote first")

    for name, fn, arg in (("check-branch", cmd_check_branch, "name"), ("check-subject", cmd_check_subject, "subject"),
                          ("check-title", cmd_check_title, "title")):
        sp = sub.add_parser(name)
        sp.add_argument(arg)
        sp.add_argument("--strict", action="store_true", help="exit 1 on a problem")
        sp.set_defaults(fn=fn)
    sp = sub.add_parser("check-body")
    sp.add_argument("file")
    sp.add_argument("--branch")
    sp.add_argument("--strict", action="store_true")
    sp.set_defaults(fn=cmd_check_body)
    sp = sub.add_parser("check-commits")
    sp.add_argument("range")
    sp.add_argument("--git-dir", default=".")
    sp.add_argument("--strict", action="store_true")
    sp.set_defaults(fn=cmd_check_commits)

    sp = sub.add_parser("check-format", help="CI: format checks for a GitHub event (warnings only)")
    sp.add_argument("--event", required=True)
    sp.add_argument("--event-name", required=True)
    sp.add_argument("--git-dir", default=".")
    sp.set_defaults(fn=cmd_check_format)

    sp = sub.add_parser("check-trailers", help="refuse Co-Authored-By trailers, lines naming the agent and agent identities (author, committer, tagger) in a range or a GitHub event (blocking)")
    sp.add_argument("range", nargs="?", help="a git range such as origin/dev..HEAD")
    sp.add_argument("--event")
    sp.add_argument("--event-name")
    sp.add_argument("--git-dir", default=".")
    sp.add_argument("--pr-text", choices=("fail", "warn"), default="fail",
                    help="warn: the title and body of the PR only warn, because the pr-text workflow fails on them")
    sp.set_defaults(fn=cmd_check_trailers)

    sp = sub.add_parser("check-pr-text", help="CI: the title and body of a PR event (an agent named fails, the format warns)")
    sp.add_argument("--event", required=True)
    sp.set_defaults(fn=cmd_check_pr_text)

    sp = sub.add_parser("sanitize", help="CI: remove agent attribution lines from a PR, issue, comment, review or release")
    sp.add_argument("--event", required=True)
    sp.add_argument("--event-name", required=True)
    sp.add_argument("--repo", required=True, help="owner/name")
    sp.add_argument("--dry-run", action="store_true", help="say what would be removed, edit nothing")
    sp.set_defaults(fn=cmd_sanitize)

    sp = sub.add_parser("strip-attribution", help="print a text without its agent lines (exit 1 if any was removed)")
    sp.add_argument("file", nargs="?", help="the file (default: stdin)")
    sp.set_defaults(fn=cmd_strip_attribution)

    sp = sub.add_parser("secret-scan", help="CI: gitleaks over the commits of a GitHub event")
    sp.add_argument("--event")
    sp.add_argument("--event-name")
    sp.add_argument("--gitleaks", default="gitleaks")
    sp.add_argument("--source", default=".")
    sp.set_defaults(fn=cmd_secret_scan)

    sp = sub.add_parser("find-pass", help="CI: the key of this checks run and, on a push, a recorded pass to reuse")
    sp.add_argument("--event-name", required=True)
    sp.add_argument("--repo", required=True, help="owner/name")
    sp.add_argument("--git-dir", default=".", help="the checkout that is tested")
    sp.add_argument("--automation-dir", required=True, help="the checkout of the shared automation")
    sp.add_argument("--record", required=True, help="file to write, uploaded when everything passed")
    sp.set_defaults(fn=cmd_find_pass)

    sp = sub.add_parser("assign-reviewers")
    forge_args(sp)
    sp.add_argument("--pr", type=int, required=True)
    sp.add_argument("--author", required=True)
    sp.add_argument("--base", required=True)
    sp.set_defaults(fn=cmd_assign_reviewers)

    sp = sub.add_parser("cleanup")
    forge_args(sp)
    sp.add_argument("--event", help="the pull_request event file (CI)")
    sp.add_argument("--pr", type=int, help="or a PR number")
    sp.add_argument("--protected", default="dev main", help="extra branches never deleted (dev and main always are)")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_cleanup)

    sp = sub.add_parser("release-pr")
    forge_args(sp)
    git_args(sp)
    sp.add_argument("--version", required=True)
    sp.add_argument("--summary", default="")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_release_pr)

    sp = sub.add_parser("release")
    forge_args(sp)
    git_args(sp)
    sp.add_argument("--sha", required=True, help="the commit pushed to main")
    sp.add_argument("--move-major-tag", action="store_true", help="workflows repo only: move vMAJOR")
    sp.add_argument("--app-slug", default=os.environ.get("APP_SLUG"))
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_release)

    sp = sub.add_parser("sync-dev", help="after a push to main: fast-forward dev, or open the sync PR")
    forge_args(sp)
    git_args(sp)
    sp.add_argument("--sha", required=True, help="the commit pushed to main")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_sync_dev)

    sp = sub.add_parser("labels")
    sp.add_argument("--repo", required=True)
    sp.add_argument("--labels", help="label file (default: labels.json of this repo)")
    sp.add_argument("--current-file", help="read the current labels from this JSON file instead of gh")
    sp.add_argument("--prune", action="store_true", help="also delete labels outside the set")
    sp.add_argument("--apply", action="store_true", help="run the commands (default: print them)")
    sp.set_defaults(fn=cmd_labels)

    sp = sub.add_parser("repo-init", help="apply git.md 13 to a repo (dry run unless --apply)")
    sp.add_argument("--repo", required=True)
    sp.add_argument("--visibility", choices=("private", "public"), default="private")
    sp.add_argument("--clone", help="the owner's clone: gets the files and the hooks")
    sp.add_argument("--owner", help="GitHub handle of the repo owner (CODEOWNERS)")
    sp.add_argument("--deputy", help="GitHub handle of the deputy (CODEOWNERS)")
    sp.add_argument("--automation-app-id", help="numeric id of the automation App (ruleset bypass)")
    sp.add_argument("--installation", action="append", help="APP=INSTALLATION_ID, APP one of launchpad, hub, automation")
    sp.add_argument("--app-id-value", help="value for the repo secret AUTOMATION_APP_ID")
    sp.add_argument("--app-key-file", help="key file for the repo secret AUTOMATION_APP_KEY (read by gh, never printed)")
    sp.add_argument("--hooks", choices=("plain", "pre-commit", "none"), default="plain")
    sp.add_argument("--prune-labels", action="store_true")
    sp.add_argument("--apply", action="store_true")
    sp.set_defaults(fn=cmd_repo_init)

    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except (ForgeError, gitutil.GitError) as e:
        _emit("error", str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
