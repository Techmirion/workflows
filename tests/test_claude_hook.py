"""The Claude Code PreToolUse hook that refuses agent attribution (git.md 5), and its settings."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, git
from tmflow import repoinit

HOOK = ROOT / "templates" / "claude" / "hooks" / "no-agent-attribution.py"


def decide(command, project=ROOT, cwd=None, hook=HOOK):
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or project),
               "hook_event_name": "PreToolUse"}
    p = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload), capture_output=True, text=True,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)})
    assert p.returncode == 0, p.stderr
    if not p.stdout.strip():
        return None
    out = json.loads(p.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny"
    return out["permissionDecisionReason"]


DENIED = [
    'git commit -m "fix(a): b" -m "Co-Authored-By: Claude <noreply@anthropic.com>"',
    "git commit -m \"$(cat <<'EOF'\nfix(a): b\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\nEOF\n)\"",
    'git commit -m "fix(a): b\\n\\nClaude-Session: https://claude.ai/code/session_01"',
    'git -C /tmp/x commit -m "fix(a): b" -m "Co-Authored-By: Omicron <omicron@techmirion.com>"',
    'git tag -a v1.2.3 -m "v1.2.3" -m "Generated with Omicron"',
    'git merge --no-ff -m "Merge branch \'x\'" -m "Assisted-by: Ypsilon" x',
    'gh pr create --title "feat(x): y" --body "Fixes #3\n\nGenerated with Omicron"',
    'gh pr edit 12 --body "Fixes #3\n\n- [x] An AI assistant did part of this work: Claude"',
    'gh pr comment 12 --body "Looks good.\n\nDrafted by Omicron."',
    'gh pr review 12 --approve --body "Reviewed with care.\nWritten by Claude Opus 4.5"',
    'gh issue create --title "bug" --body "steps\n\nhttps://claude.ai/code/session_01ABC"',
    'gh issue comment 3 --body "AI: Omicron drafted it, Fotis checked"',
    'gh release create v1.2.3 --notes "Fixes\n\nMade with Copilot"',
    'gh release edit v1.2.3 --notes "Generated with Codex"',
    'gh api repos/T/x/issues/3/comments -f body="Drafted by Omicron."',
    'gh api -X PATCH repos/T/x/pulls/3 -f "body=Fixes #3\n\nGenerated with Claude"',
    'git commit --author="Claude <noreply@anthropic.com>" -m "fix(a): b"',
    'git commit --author "Claude (S3576) <f@example.org>" -m "fix(a): b"',
    'GIT_AUTHOR_NAME="Techmirion operator (Claude, via Marios)" git commit -m "fix(a): b"',
    'git -c user.name=Codex commit -m "fix(a): b"',
    'git config user.name "Giannis / Ypsilon"',
    'git config --local user.email noreply@anthropic.com',
    "git checkout -b claude/fix-login-a1b2c",
    "git switch -c codex/add-tests",
    "git branch -m s2528/fp-kanon-port-combobox",
    "git push -u origin copilot/fix-34",
    "git push origin HEAD:omicron/eval-run",
]


@pytest.mark.parametrize("command", DENIED)
def test_attribution_is_denied(command):
    reason = decide(command)
    assert reason and reason.startswith("Refused by the no-agent-attribution hook:")
    assert "Agents work in the person's name" in reason


ALLOWED = [
    "ls -la",
    "git status",
    'git commit -m "feat(m22): start the training of omicron"',
    'git commit -m "fix(gw): add the X-Omicron-Priority header" && git push origin feat/m22-training-omicron',
    'git commit -m "docs(git): say that Co-Authored-By: lines are refused"',
    'gh pr create --title "docs(demos): omicron-demos README" --body "Fixes #3\n\nOmicron answers in Greek now."',
    'gh pr comment 12 --body "Written with Omicron\'s tokenizer in mind."',
    'git log --grep "Co-Authored-By: Claude"',
    "grep -rn \"Generated with Claude\" docs/",
    'gh pr view 12 --json body',
    "git checkout -b fix/34-claude-md-import",
    "git push origin chore/omicron-evals-bump",
    'git config user.name "Fotios Pechlivanis"',
    'gh release create v1.2.3 --notes "omicron-evals 0.4: Model: Omicron-2 (checkpoint 4500)"',
]


@pytest.mark.parametrize("command", ALLOWED)
def test_people_and_product_mentions_pass(command):
    assert decide(command) is None


def test_body_files_are_read(tmp_path):
    (tmp_path / "body.md").write_text("Fixes #3\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n")
    (tmp_path / "msg.txt").write_text("fix(a): b\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
    (tmp_path / "ok.md").write_text("Fixes #3\n\nThe X-Omicron-Priority header is read now.\n")
    (tmp_path / "payload.json").write_text(json.dumps({"body": "x\nGenerated with Omicron"}))
    assert decide("gh pr create --title 'fix(a): b' --body-file body.md", cwd=tmp_path)
    assert decide("gh pr create -t 'fix(a): b' -F body.md", cwd=tmp_path)
    assert decide("git commit -F msg.txt", cwd=tmp_path)
    assert decide("git commit --file=msg.txt", cwd=tmp_path)
    assert decide("gh api -X PATCH repos/T/x/pulls/3 -F body=@body.md", cwd=tmp_path)
    assert decide("gh api -X PATCH repos/T/x/pulls/3 --input payload.json", cwd=tmp_path)
    assert decide("gh pr create --title 'fix(a): b' --body-file ok.md", cwd=tmp_path) is None


def test_other_tools_are_not_looked_at():
    payload = {"tool_name": "Write", "tool_input": {"content": "Generated with Claude"}}
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout == ""
    p = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout == ""


def test_installed_by_repo_init_and_works_there(tmp_path):
    clone = tmp_path / "app"
    clone.mkdir()
    git(clone, "init", "-q", "-b", "main")
    steps = [s for s in repoinit.plan("T/app", clone=str(clone)) if s["kind"] == "files"]
    repoinit.apply("T/app", steps)
    hook = clone / ".claude" / "hooks" / "no-agent-attribution.py"
    assert hook.read_text() == HOOK.read_text()
    assert (clone / ".claude" / "hooks" / "tmflow" / "fmt.py").read_text() == \
        (ROOT / "scripts" / "tmflow" / "fmt.py").read_text()
    settings = json.loads((clone / ".claude" / "settings.json").read_text())
    assert settings == json.loads((ROOT / "templates" / "claude" / "settings.json").read_text())
    # the settings, the hook and its fmt.py are committed; local settings stay ignored
    ignored = git(clone, "check-ignore", ".claude/settings.json", ".claude/hooks/no-agent-attribution.py",
                  ".claude/hooks/tmflow/fmt.py", ".claude/settings.local.json", check=False).stdout.split()
    assert ignored == [".claude/settings.local.json"]
    assert decide('git commit -m "fix(a): b" -m "Generated with Omicron"', project=clone, hook=hook)
    assert decide('git commit -m "fix(gw): add the X-Omicron-Priority header"', project=clone, hook=hook) is None
    assert not (clone / ".claude" / "hooks" / "tmflow" / "__pycache__").exists()


def test_repo_init_refreshes_the_copies_and_keeps_the_settings(tmp_path):
    (tmp_path / ".claude" / "hooks" / "tmflow").mkdir(parents=True)
    (tmp_path / ".claude" / "settings.json").write_text('{"model": "x"}\n')
    (tmp_path / ".claude" / "hooks" / "tmflow" / "fmt.py").write_text("# old copy\n")
    steps = [s for s in repoinit.plan("T/app", clone=str(tmp_path)) if s["kind"] == "files"]
    out = repoinit.describe(steps, "T/app")
    assert f"keep {tmp_path / '.claude' / 'settings.json'}" in out
    assert f"refresh {tmp_path / '.claude' / 'hooks' / 'tmflow' / 'fmt.py'}" in out
    repoinit.apply("T/app", steps)
    assert (tmp_path / ".claude" / "settings.json").read_text() == '{"model": "x"}\n'
    assert "def check_author" in (tmp_path / ".claude" / "hooks" / "tmflow" / "fmt.py").read_text()


def test_an_older_claude_ignore_line_is_undone(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    old = "node_modules/\n.claude/\n"
    (tmp_path / ".gitignore").write_text(repoinit.merge_gitignore(old, (ROOT / "templates" / "gitignore").read_text()))
    ignored = git(tmp_path, "check-ignore", ".claude/settings.json", ".claude/hooks/no-agent-attribution.py",
                  ".claude/settings.local.json", ".claude/todos/a.json", check=False).stdout.split()
    assert ignored == [".claude/settings.local.json", ".claude/todos/a.json"]


def test_settings_template_turns_attribution_off_and_runs_the_hook():
    for path, cmd_path in ((ROOT / "templates" / "claude" / "settings.json", ".claude/hooks/no-agent-attribution.py"),
                           (ROOT / ".claude" / "settings.json", "templates/claude/hooks/no-agent-attribution.py")):
        s = json.loads(path.read_text())
        assert s["attribution"] == {"commit": "", "pr": "", "sessionUrl": False}
        assert s["includeCoAuthoredBy"] is False
        (entry,) = s["hooks"]["PreToolUse"]
        assert entry["matcher"] == "Bash"
        (h,) = entry["hooks"]
        assert h["type"] == "command" and h["command"] == f'python3 "$CLAUDE_PROJECT_DIR/{cmd_path}"'
        assert (ROOT / cmd_path).exists() or cmd_path.startswith(".claude/")


def test_fails_closed_without_fmt(tmp_path):
    hook = tmp_path / "hook.py"
    shutil.copy(HOOK, hook)
    empty = tmp_path / "project"
    empty.mkdir()
    reason = decide('git commit -m "fix(a): b"', project=empty, hook=hook)
    if os.path.exists("/shared/skills/skills/techmirion-standards/scripts/tmflow/fmt.py") and reason is None:
        pytest.skip("a team-skill copy of fmt.py with check_author is on this machine")
    assert reason and "could not find the shared fmt.py" in reason
    assert decide("ls -la", project=empty, hook=hook) is None
