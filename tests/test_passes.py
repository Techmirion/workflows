"""A push reuses the pass of a run that tested the same tree, and tests in every other case."""
import json

import pytest

from conftest import commit_file, git
from tmflow import cli, gitutil, passes
from tmflow.forge import ForgeError, GitHubForge

REPO = "T/app"
PATH = ".github/workflows/checks.yml"
INPUTS = {"test-command": "pytest -q", "workflows-ref": "v1"}


def good_run(**kw):
    return {"id": 7, "status": "completed", "conclusion": "success", "path": PATH, "event": "pull_request",
            "head_sha": "a" * 40, "head_repository": {"full_name": REPO},
            "html_url": "https://github.com/T/app/actions/runs/7", **kw}


class Forge:
    """GitHub with one recorded pass."""
    repo = REPO

    def __init__(self, key, run=None, **artifact):
        self.artifact = {"name": passes.PREFIX + key, "expired": False, "workflow_run": {"id": 7}, **artifact}
        self.run = good_run() if run is None else run

    def artifacts(self, name):
        return [self.artifact]

    def workflow_run(self, run_id):
        assert run_id == 7
        return self.run


def test_key_changes_with_the_tree_the_inputs_and_the_automation():
    key = passes.pass_key("t1", INPUTS, "w1")
    assert key == passes.pass_key("t1", dict(reversed(INPUTS.items())), "w1")
    others = [passes.pass_key("t2", INPUTS, "w1"), passes.pass_key("t1", INPUTS, "w2"),
              passes.pass_key("t1", {**INPUTS, "test-command": "true"}, "w1")]
    assert len({key, *others}) == 4
    with pytest.raises(ValueError):
        passes.pass_key("", INPUTS, "w1")


def test_workflow_path():
    assert passes.workflow_path(f"{REPO}/{PATH}@refs/pull/3/merge", REPO) == PATH
    with pytest.raises(ValueError):
        passes.workflow_path(f"other/repo/{PATH}@refs/heads/dev", REPO)


def test_a_good_pass_is_found():
    assert passes.find_pass(Forge("k"), "k", path=PATH)["id"] == 7
    assert passes.find_pass(Forge("k", good_run(path=PATH + "@refs/heads/dev")), "k", path=PATH)


@pytest.mark.parametrize("run", [
    good_run(conclusion="failure"), good_run(conclusion="cancelled"),
    good_run(status="in_progress", conclusion=None),
    good_run(path=".github/workflows/other.yml"),
    good_run(head_repository={"full_name": "someone/app"}), good_run(head_repository=None), {},
])
def test_a_pass_of_another_kind_of_run_does_not_count(run):
    assert passes.find_pass(Forge("k", run), "k", path=PATH) is None


@pytest.mark.parametrize("artifact", [{"expired": True}, {"name": "checks-pass-other"}, {"workflow_run": None}])
def test_a_bad_artifact_does_not_count(artifact):
    assert passes.find_pass(Forge("k", **artifact), "k", path=PATH) is None


def test_github_answers(monkeypatch):
    asked = []
    forge = GitHubForge(REPO, token="t")
    monkeypatch.setattr(forge, "_req", lambda method, path, **kw: asked.append((method, path)) or {"artifacts": [1]})
    assert forge.artifacts("checks-pass-k") == [1]
    forge.workflow_run(7)
    assert asked == [("GET", "/repos/T/app/actions/artifacts?name=checks-pass-k&per_page=100"),
                     ("GET", "/repos/T/app/actions/runs/7")]


# --- the command, over real merges -------------------------------------------

@pytest.fixture
def ci(repo, tmp_path, monkeypatch, capsys):
    """Run `tm.py find-pass` as the workflow does; returns (outputs, printed text)."""
    out = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", f"{REPO}/{PATH}@refs/heads/dev")
    monkeypatch.setenv("CHECKS_INPUTS", json.dumps(INPUTS))
    automation = tmp_path / "wf"
    automation.mkdir()
    git(automation, "init", "-q")
    commit_file(automation, "tm.py", "1", "chore(x): one")

    def run(event_name, forge=None):
        out.write_text("")
        monkeypatch.setattr(cli, "GitHubForge", lambda repo: forge)
        assert cli.main(["find-pass", "--event-name", event_name, "--repo", REPO, "--git-dir", str(repo),
                         "--automation-dir", str(automation), "--record", str(tmp_path / "pass.json")]) == 0
        return dict(line.split("=", 1) for line in out.read_text().splitlines()), capsys.readouterr().out
    return run


def pr_and_merge(repo, move_dev=False):
    """The merge commit GitHub tests for a PR, then the one the merge button pushes to dev."""
    git(repo, "checkout", "-q", "-b", "dev")
    git(repo, "checkout", "-q", "-b", "fix/1-x")
    commit_file(repo, "x.txt", "x", "fix(x): y (#1)")
    git(repo, "checkout", "-q", "--detach", "dev")
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge fix/1-x into dev", "fix/1-x")
    tested = gitutil.rev("HEAD", cwd=repo)
    git(repo, "checkout", "-q", "dev")
    if move_dev:
        commit_file(repo, "other.txt", "o", "fix(o): p (#2)")
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #1 from T/fix/1-x", "fix/1-x")
    pushed = gitutil.rev("HEAD", cwd=repo)
    assert tested != pushed
    return tested, pushed


def test_merge_of_a_tested_pr_reuses_its_pass(repo, ci):
    tested, pushed = pr_and_merge(repo)
    git(repo, "checkout", "-q", tested)
    recorded, _ = ci("pull_request")
    assert set(recorded) == {"key"}  # a PR never skips
    git(repo, "checkout", "-q", pushed)
    outputs, text = ci("push", Forge(recorded["key"]))
    assert outputs == {"key": recorded["key"], "reused": "true"}
    assert "https://github.com/T/app/actions/runs/7" in text and "skipped" in text


def test_merge_after_dev_moved_is_tested(repo, ci):
    tested, pushed = pr_and_merge(repo, move_dev=True)
    git(repo, "checkout", "-q", tested)
    recorded, _ = ci("pull_request")
    git(repo, "checkout", "-q", pushed)
    outputs, text = ci("push", Forge(recorded["key"]))
    assert outputs["key"] != recorded["key"] and "reused" not in outputs
    assert "everything runs" in text


def test_release_merge_has_the_tree_of_dev(repo):
    """main is behind dev, so the release merge brings nothing that dev did not have."""
    pr_and_merge(repo)
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #3 from T/dev", "dev")
    assert gitutil.tree("main", cwd=repo) == gitutil.tree("dev", cwd=repo)


def test_errors_mean_that_the_tests_run(ci, monkeypatch):
    class Down:
        repo = REPO

        def artifacts(self, name):
            raise ForgeError("HTTP 403 Resource not accessible by integration")
    outputs, text = ci("push", Down())
    assert set(outputs) == {"key"} and "warning" in text and "actions: read" in text
    monkeypatch.setenv("CHECKS_INPUTS", "not json")
    outputs, text = ci("push", Down())
    assert outputs == {} and "everything runs" in text
