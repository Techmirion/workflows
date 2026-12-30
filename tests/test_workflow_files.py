"""Static rules for the workflow files and templates (git.md 13 and 14)."""
import re
from pathlib import Path

import pytest
import yaml

from conftest import ROOT
from tmflow import fmt, labels

REUSABLE = ["checks", "checks-packages", "pr-text", "assign-reviewers", "cleanup", "release-pr", "release", "sync-dev", "sanitize"]
WF = ROOT / ".github" / "workflows"
TPL = ROOT / "templates" / ".github" / "workflows"
ALL = sorted(WF.glob("*.yml")) + sorted(TPL.glob("*.yml"))
USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(?P<ref>\S+)(?P<comment>.*)$")


def load(p):
    return yaml.safe_load(p.read_text())


def on(doc):
    return doc.get("on", doc.get(True))  # PyYAML reads the key `on` as True


@pytest.mark.parametrize("name", REUSABLE)
def test_reusable_workflows_exist_and_are_workflow_call(name):
    doc = load(WF / f"{name}.yml")
    assert "workflow_call" in on(doc)
    inputs = on(doc)["workflow_call"]["inputs"]
    assert inputs["workflows-ref"]["default"] == "v1"
    assert inputs["workflows-repo"]["default"] == "Techmirion/workflows"


@pytest.mark.parametrize("path", ALL, ids=lambda p: str(p.relative_to(ROOT)))
def test_permissions_are_explicit(path):
    doc = load(path)
    if path in (WF / "checks.yml", WF / "checks-packages.yml"):
        # they take the caller's: asking for actions: read would stop callers that do not allow it
        assert "permissions" not in doc and "permissions" not in doc["jobs"]["checks"]
        assert "No `permissions` here" in path.read_text()
        return
    assert "permissions" in doc, "top-level permissions missing"
    for job_id, job in doc["jobs"].items():
        if "uses" not in job:
            assert "permissions" in job, f"{job_id}: job permissions missing"


@pytest.mark.parametrize("path", ALL, ids=lambda p: str(p.relative_to(ROOT)))
def test_actions_pinned_to_full_sha_with_version_comment(path):
    for line in path.read_text().splitlines():
        m = USES_RE.match(line)
        if not m:
            continue
        ref = m.group("ref")
        if ref.startswith("./"):
            continue
        if ref.startswith("Techmirion/workflows/.github/workflows/"):
            assert ref.endswith("@v1"), line  # callers use the moving major tag (git.md 14)
            continue
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), f"not pinned to a SHA: {line}"
        assert re.search(r"#\s*v\d+\.\d+\.\d+\s*$", m.group("comment")), f"no version comment: {line}"


@pytest.mark.parametrize("path", ALL, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_expressions_inside_run_scripts(path):
    """Inputs reach scripts through env:, never pasted into the shell (script injection)."""
    for job in load(path)["jobs"].values():
        for step in job.get("steps", []):
            assert "${{" not in step.get("run", ""), step.get("name")


@pytest.mark.parametrize("path", ALL, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_secrets_inherit_and_no_default_token_for_writes(path):
    text = path.read_text()
    assert "secrets: inherit" not in text
    doc = load(path)
    for job in doc["jobs"].values():
        perms = job.get("permissions") or {}
        if isinstance(perms, dict) and perms.get("contents") == "write":
            # only cleanup deletes branches with the job token; tags, PRs and dev use the App.
            # sanitize edits release notes, which GitHub allows only with contents: write.
            assert "cleanup" in path.name or "sanitize" in path.name, path


def test_writes_go_through_the_automation_app():
    for name in ("release-pr", "release", "sync-dev"):
        doc = load(WF / f"{name}.yml")
        steps = doc["jobs"][name]["steps"]
        app = next(s for s in steps if s.get("id") == "app")
        assert app["uses"].startswith("actions/create-github-app-token@")
        assert app["with"]["private-key"] == "${{ secrets.AUTOMATION_APP_KEY }}"
        run = steps[-1]
        assert run["env"]["GH_TOKEN"] == "${{ steps.app.outputs.token }}"
        assert doc["jobs"][name]["permissions"] == {"contents": "read"}


@pytest.mark.parametrize("name", [n for n in REUSABLE if n != "checks-packages"])  # opt-in, no template
def test_templates_call_the_shared_workflow(name):
    doc = load(TPL / f"{name}.yml")
    (job,) = doc["jobs"].values()
    assert job["uses"] == f"Techmirion/workflows/.github/workflows/{name}.yml@v1"
    assert job.get("with", {}).get("workflows-ref") == "v1"


def test_template_triggers():
    assert set(on(load(TPL / "checks.yml"))) == {"pull_request", "push"}
    assert on(load(TPL / "checks.yml"))["push"]["branches"] == ["dev", "main"]
    assert "edited" in on(load(TPL / "checks.yml"))["pull_request"]["types"]
    assert on(load(TPL / "pr-text.yml")) == {
        "pull_request": {"branches": ["dev", "main"], "types": ["opened", "edited", "reopened"]}}
    assert "pull_request_target" in on(load(TPL / "assign-reviewers.yml"))
    assert on(load(TPL / "cleanup.yml"))["pull_request"]["types"] == ["closed"]
    assert "workflow_dispatch" in on(load(TPL / "release-pr.yml"))
    assert on(load(TPL / "release.yml"))["push"]["branches"] == ["main"]
    assert on(load(TPL / "sync-dev.yml"))["push"]["branches"] == ["main"]


@pytest.mark.parametrize("path", [TPL / "checks.yml", WF / "self-checks.yml"], ids=lambda p: p.name)
def test_a_text_edit_runs_no_tests_and_a_new_base_does(path):
    doc = load(path)
    job = doc["jobs"]["checks"]
    assert job["if"] == "github.event.action != 'edited' || github.event.changes.base.ref.from"
    assert job["with"]["block-on-pr-text"] is False
    # the skipped run is in no group of a real run, so it cannot cancel one
    group = doc["concurrency"]["group"]
    assert group == ("checks-${{ github.event.pull_request.number || github.sha }}-${{ github.event.action == 'edited' "
                     "&& !github.event.changes.base.ref.from && github.run_id || 'code' }}")


@pytest.mark.parametrize("path", [TPL / "pr-text.yml", WF / "self-pr-text.yml"], ids=lambda p: p.name)
def test_pr_text_has_its_own_check_and_group(path):
    doc = load(path)
    assert list(doc["jobs"]) == ["pr-text"]
    assert doc["concurrency"]["group"] == "pr-text-${{ github.event.pull_request.number }}"
    assert on(doc) == on(load(TPL / "pr-text.yml"))


def test_pr_text_only_reads_the_event():
    job = load(WF / "pr-text.yml")["jobs"]["pr-text"]
    assert len(job["steps"]) == 2
    assert job["steps"][0]["with"]["repository"] == "${{ inputs.workflows-repo }}"
    assert "check-pr-text" in job["steps"][1]["run"]


def test_checks_block_on_pr_text_unless_the_caller_says_otherwise():
    for name in ("checks", "checks-packages"):
        doc = load(WF / f"{name}.yml")
        assert on(doc)["workflow_call"]["inputs"]["block-on-pr-text"]["default"] is True


def test_which_workflows_pick_the_team_runner():
    """tm-ci is for private repos: chosen only on `private == true`, so a missing value is not enough."""
    picks = {"checks", "checks-packages", "pr-text", "sanitize", "assign-reviewers", "cleanup"}
    for name in REUSABLE:
        doc = load(WF / f"{name}.yml")
        default = on(doc)["workflow_call"]["inputs"]["runs-on"]["default"]
        for job in doc["jobs"].values():
            if name in picks:
                assert default == ""
                assert job["runs-on"] == ("${{ inputs.runs-on || (github.event.repository.private == true "
                                          "&& 'tm-ci' || 'ubuntu-latest') }}")
            else:  # these carry the key of the automation App
                assert default.startswith("ubuntu-") and job["runs-on"] == "${{ inputs.runs-on }}"
    for path in ALL:
        for job in load(path)["jobs"].values():
            assert "tm-ci" not in str(job.get("with", "")), path


def test_a_job_that_can_write_never_runs_code_of_the_repo():
    """Every workflow except checks holds a token that writes. On the team runner that is acceptable only
    because these jobs run the shared scripts and nothing else: no command of the repo or of a PR."""
    for name in REUSABLE:
        if name in ("checks", "checks-packages"):
            continue
        for job in load(WF / f"{name}.yml")["jobs"].values():
            for st in job["steps"]:
                if st.get("uses", "").startswith("actions/checkout@"):
                    assert st["with"]["persist-credentials"] is False, name
                    assert "pull_request" not in str(st["with"]), name  # never the head of a PR
                elif "uses" in st:
                    assert st["uses"].startswith("actions/create-github-app-token@"), name
                else:
                    assert "working-directory" not in st, name
                    commands = [l for l in st["run"].splitlines() if re.search(r"\b(python3|sh|bash|npm|npx|node|make)\b", l)]
                    assert all(l.strip().startswith("python3 wf/scripts/tm.py ") for l in commands), name


def test_checks_templates_say_how_to_opt_out_of_the_team_runner():
    for name in ("checks", "pr-text"):
        assert "`runs-on: ubuntu-latest` here opts it out" in (TPL / f"{name}.yml").read_text()


def test_sync_dev_is_not_copied_by_repo_init():
    """A repo on the full flow syncs through release; running both would race."""
    from tmflow import repoinit
    assert ".github/workflows/sync-dev.yml" not in repoinit.TEMPLATE_FILES
    assert ".github/workflows/release.yml" in repoinit.TEMPLATE_FILES


def test_sync_dev_says_what_is_missing_without_the_app_secrets():
    steps = load(WF / "sync-dev.yml")["jobs"]["sync-dev"]["steps"]
    assert "AUTOMATION_APP_KEY" in steps[0]["run"] and "exit 1" in steps[0]["run"]
    assert steps[1].get("id") == "app"


def test_self_callers_use_local_workflows():
    for p in WF.glob("self-*.yml"):
        (job,) = load(p)["jobs"].values()
        assert job["uses"].startswith("./.github/workflows/"), p
    (job,) = load(WF / "self-release.yml")["jobs"].values()
    assert job["with"]["move-major-tag"] is True


# --- issue forms, PR template, dependabot ------------------------------------

def test_issue_forms_use_the_label_set():
    names = {lab["name"] for lab in labels.load_labels()}
    for form in ("bug", "feature"):
        doc = load(ROOT / "templates" / ".github" / "ISSUE_TEMPLATE" / f"{form}.yml")
        assert set(doc["labels"]) <= names
        assert "needs-triage" in doc["labels"]
    bug = load(ROOT / "templates" / ".github" / "ISSUE_TEMPLATE" / "bug.yml")
    sev = next(b for b in bug["body"] if b.get("id") == "severity")
    assert [o[:2] for o in sev["attributes"]["options"]] == ["S1", "S2", "S3", "S4"]
    assert load(ROOT / "templates" / ".github" / "ISSUE_TEMPLATE" / "config.yml")["blank_issues_enabled"] is False


def test_pr_template_matches_the_body_check():
    text = (ROOT / "templates" / ".github" / "pull_request_template.md").read_text()
    assert fmt.check_body(text)  # untouched template warns
    assert fmt.check_body(text.replace("Fixes #\n", "Fixes #34\n")) == []
    assert fmt.check_body(text.replace("- [ ] No issue needed", "- [x] No issue needed")) == []
    # the template names no agent, ticked or not (git.md 6)
    assert "AI assistant" not in text
    assert fmt.check_no_agent(text.replace("[ ]", "[x]")) == []


def test_own_pr_template_is_the_template():
    own = (ROOT / ".github" / "pull_request_template.md").read_text()
    assert own == (ROOT / "templates" / ".github" / "pull_request_template.md").read_text()
    for line in ("It changes a UI:", "It changes snapshots or golden files:"):
        assert line in own


def test_dependabot_template():
    doc = load(ROOT / "templates" / ".github" / "dependabot.yml")
    for u in doc["updates"]:
        assert u["target-branch"] == "dev"
        assert u["labels"] == ["deps"]
        assert u["commit-message"]["prefix"] == "chore(deps)"
        assert u["groups"]
    assert fmt.check_subject("chore(deps): bump the github-actions group with 2 updates") == []


def test_pre_commit_files():
    hooks = load(ROOT / ".pre-commit-hooks.yaml")
    assert [h["id"] for h in hooks] == ["gitleaks", "issue-ref", "commit-format"]
    for h in hooks:
        assert (ROOT / h["entry"]).exists()
    tpl = load(ROOT / "templates" / ".pre-commit-config.yaml")
    assert tpl["repos"][0]["rev"] == "v1.0.0"
    assert set(tpl["default_install_hook_types"]) == {"pre-commit", "prepare-commit-msg", "commit-msg"}


def test_gitignore_template_covers_section_11():
    lines = set((ROOT / "templates" / "gitignore").read_text().splitlines())
    for must in (".env", ".env.*", "*.key", ".venv/", "node_modules/", "dist/", ".omicron/", ".claude/*", "*.bak",
                 "!.claude/", "!.claude/settings.json", "!.claude/hooks/"):
        assert must in lines, must


def test_every_path_in_template_list_exists():
    from tmflow import repoinit
    for rel in repoinit.TEMPLATE_FILES:
        assert (ROOT / "templates" / rel).exists(), rel
    for rel in (*repoinit.LICENCES.values(), repoinit.ENV_EXAMPLE):
        assert (ROOT / "templates" / rel).exists(), rel
    assert Path(ROOT / "templates" / "gitignore").exists()


def test_checks_fail_on_a_coauthor_trailer():
    steps = load(WF / "checks.yml")["jobs"]["checks"]["steps"]
    trailer = [s for s in steps if "check-trailers" in s.get("run", "")]
    assert len(trailer) == 1
    assert "continue-on-error" not in trailer[0]
    assert trailer[0]["if"] == "${{ !cancelled() }}"


def test_checks_npm_token_reaches_only_the_setup_step():
    wf = load(WF / "checks.yml")
    secret = on(wf)["workflow_call"]["secrets"]["NPM_TOKEN"]
    assert secret["required"] is False
    steps = wf["jobs"]["checks"]["steps"]
    holders = [s["name"] for s in steps if "NPM_TOKEN" in s.get("env", {})]
    assert holders == ["Setup"]


def test_checks_packages_is_checks_plus_the_package_token():
    a = (WF / "checks.yml").read_text()
    b = (WF / "checks-packages.yml").read_text()
    drop = lambda text: [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    extra = [l for l in drop(b) if l not in drop(a)]
    assert [x.strip() for x in extra] == ["NPM_TOKEN: ${{ secrets.NPM_TOKEN || github.token }}"]
    assert [l for l in drop(a) if l not in drop(b)] == ["          NPM_TOKEN: ${{ secrets.NPM_TOKEN }}"]


@pytest.mark.parametrize("name", ["checks", "checks-packages"])
def test_a_reused_pass_skips_the_tests_and_never_the_checks(name):
    doc = load(WF / f"{name}.yml")
    assert on(doc)["workflow_call"]["inputs"]["reuse-pass"]["default"] is False
    steps = doc["jobs"]["checks"]["steps"]
    names = [s["name"].split(" (")[0] for s in steps]
    guarded = [n for n, s in zip(names, steps) if "steps.pass.outputs.reused != 'true'" in s.get("if", "")]
    assert guarded == ["Set up Python", "Set up Node", "Setup", "Tests", "Lint", "Record the pass"]
    look = next(s for s in steps if s.get("id") == "pass")
    assert look["if"] == "inputs.reuse-pass" and look["continue-on-error"] is True
    assert steps.index(look) < names.index("Set up Python")
    record = steps[-1]  # last: every other step has passed
    assert "success()" in record["if"] and "inputs.reuse-pass" in record["if"]
    assert record["continue-on-error"] is True and record["with"]["retention-days"] == 14
    # the job token goes to the lookup, and to the setup command of checks-packages only
    holders = [n for n, s in zip(names, steps) if "github.token" in str(s.get("env", ""))]
    assert holders == ["Look for a recorded pass of this tree"] + (["Setup"] if name == "checks-packages" else [])


def test_checks_template_reuses_passes_and_may_read_them():
    doc = load(TPL / "checks.yml")
    assert doc["permissions"] == {"contents": "read", "actions": "read"}
    assert doc["jobs"]["checks"]["with"]["reuse-pass"] is True


# --- sanitize (git.md 5: no agent attribution) --------------------------------

def test_sanitize_triggers_and_permissions():
    tpl = load(TPL / "sanitize.yml")
    assert on(tpl) == {
        "pull_request": {"types": ["opened", "edited"]},
        "issues": {"types": ["opened", "edited"]},
        "issue_comment": {"types": ["created", "edited"]},
        "pull_request_review": {"types": ["submitted", "edited"]},
        "pull_request_review_comment": {"types": ["created", "edited"]},
        "release": {"types": ["published", "edited"]},
    }
    assert tpl["permissions"] == {}
    assert tpl["concurrency"]["cancel-in-progress"] is False
    assert on(load(WF / "self-sanitize.yml")) == on(tpl)
    wf = load(WF / "sanitize.yml")
    assert wf["permissions"] == {}
    jobs = wf["jobs"]
    assert jobs["text"]["permissions"] == {"contents": "read", "issues": "write", "pull-requests": "write"}
    assert jobs["release-notes"]["permissions"] == {"contents": "write"}
    for job in jobs.values():
        # never on its own edit, and never the code of a PR: only the shared scripts are checked out
        assert "github.actor != 'github-actions[bot]'" in job["if"]
        checkouts = [st for st in job["steps"] if st.get("uses", "").startswith("actions/checkout@")]
        assert len(checkouts) == 1 and checkouts[0]["with"]["repository"] == "${{ inputs.workflows-repo }}"
        assert checkouts[0]["with"]["persist-credentials"] is False
        run = job["steps"][-1]
        assert "tm.py sanitize" in run["run"] and run["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert "github.event_name != 'release'" in jobs["text"]["if"]
    assert "github.event_name == 'release'" in jobs["release-notes"]["if"]


def test_no_third_party_actions_in_sanitize():
    for path in (WF / "sanitize.yml", TPL / "sanitize.yml", WF / "self-sanitize.yml"):
        for line in path.read_text().splitlines():
            m = USES_RE.match(line)
            if m:
                ref = m.group("ref")
                assert ref.startswith(("actions/checkout@", "Techmirion/workflows/", "./")), line
