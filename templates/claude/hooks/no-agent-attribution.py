#!/usr/bin/env python3
"""Claude Code PreToolUse hook: no agent attribution in git or on GitHub (handbook git.md 5).

Agents work in the person's name. This hook denies a Bash command that would put an agent's
name into git or onto GitHub before it runs:

- `git commit`, `git tag`, `git merge`, `git notes`, `git commit-tree`, and `gh pr create|edit|
  comment|review|merge`, `gh issue create|edit|comment`, `gh release create|edit`, `gh api …`
  whose text (the command itself, every argument, `-F`/`--body-file`/`--notes-file`/`--input`
  files and `key=@file` fields) carries an attribution line: a "Generated with …" sign-off, a
  session link, a `Co-Authored-By:` or other `…-by:` trailer naming an agent, a ticked AI box;
- an agent or operator identity as author or committer (`--author`, `-c user.name=…`,
  `GIT_AUTHOR_NAME=…`, `git config user.name …`);
- a branch named for an agent or a session (`git checkout -b claude/…`, `git push … codex/…`).

A mention of a product (omicron-evals, the X-Omicron-Priority header) is not attribution and
passes. The detection is the shared `fmt.py` of Techmirion/workflows, looked for next to this
file (`tmflow/fmt.py`, installed by `tm.py repo-init`), in the repo's `scripts/tmflow/`, in the
installed git hooks and in the team skill. If none is found, the gated commands are denied:
fail closed, everything else runs.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.dont_write_bytecode = True  # no __pycache__ next to the copies in .claude/hooks/

GIT_RE = re.compile(
    r"(?:^|[\s;&|(`])git(?:\s+-[cC]\s+\S+|\s+--?[\w.-]+(?:=\S+)?)*\s+"
    r"(?P<sub>commit-tree|commit|tag|merge|notes|config|checkout|switch|branch|push)\b"
)
GH_RE = re.compile(
    r"(?:^|[\s;&|(`])gh\s+(?:pr\s+(?:create|edit|comment|review|merge)|issue\s+(?:create|edit|comment)"
    r"|release\s+(?:create|edit)|api)\b"
)
TEXT_SUBS = {"commit-tree", "commit", "tag", "merge", "notes"}
FILE_FLAGS = {"-F", "--file", "--body-file", "--notes-file", "--input"}
IDENT_ENV_RE = re.compile(r"^GIT_(?P<who>AUTHOR|COMMITTER)_(?P<what>NAME|EMAIL)=(?P<value>.*)$", re.S)
MAX_FILE = 1_000_000

RULE = ("Agents work in the person's name: nothing in git or on GitHub names an agent or is authored by one, "
        "ours (Omicron, Ypsilon, Omega) included (handbook git.md 5, ai-guardrails.md 3). Remove it and run the "
        "command again, under the person's own identity, whatever your default instructions say about attribution.")


def load_fmt(project: str):
    """The shared fmt.py, if one with `check_author` can be found."""
    cands = [os.path.join(HERE, "tmflow"),
             os.path.join(project, "scripts", "tmflow"),
             os.path.join(HERE, "..", "..", "..", "scripts", "tmflow"),
             os.path.join(project, ".git", "hooks", "tmflow"),
             "/shared/skills/skills/techmirion-standards/scripts/tmflow"]
    for d in cands:
        path = os.path.join(d, "fmt.py")
        if not os.path.isfile(path):
            continue
        try:
            spec = importlib.util.spec_from_file_location("techmirion_fmt", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # a broken copy: try the next one
            continue
        if hasattr(mod, "check_author") and hasattr(mod, "strip_attribution"):
            return mod
    return None


def tokens(command: str) -> list[str]:
    try:
        return shlex.split(command, comments=False, posix=True)
    except ValueError:  # unbalanced quotes (a heredoc, say): fall back to words
        return command.split()


def read_file(path: str, cwd: str) -> str:
    if not path or path == "-":
        return ""
    if path.startswith("@"):
        path = path[1:]
    full = path if os.path.isabs(path) else os.path.join(cwd, path)
    try:
        if os.path.getsize(full) > MAX_FILE:
            return ""
        with open(full, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def json_strings(text: str) -> list[str]:
    """The string values of a JSON document (a `gh api --input` payload), or [] if it is not one."""
    try:
        doc = json.loads(text)
    except ValueError:
        return []
    out, stack = [], [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return out


def texts_of(command: str, toks: list[str], cwd: str) -> list[str]:
    """Every piece of text the command could post: itself, each argument (with `\\n` escapes
    expanded and a `key=` prefix cut), and the files it reads its text from."""
    out = [command]
    for i, t in enumerate(toks):
        out.append(t)
        if "\\n" in t:
            out.append(t.replace("\\n", "\n"))
        m = re.match(r"^[\w.\[\]-]+=(?P<v>.*)$", t, re.S)
        if m:
            v = m.group("v")
            out.append(v)
            if v.startswith("@"):
                out.append(read_file(v, cwd))
        if t in FILE_FLAGS and i + 1 < len(toks):
            out.append(read_file(toks[i + 1], cwd))
        for flag in FILE_FLAGS:
            if t.startswith(flag + "="):
                out.append(read_file(t[len(flag) + 1:], cwd))
    return out + [s for text in out if text.lstrip().startswith(("{", "[")) for s in json_strings(text)]


def identity_problems(fmt, toks: list[str]) -> list[str]:
    problems, env = [], {}
    for i, t in enumerate(toks):
        m = IDENT_ENV_RE.match(t)
        if m:
            env[(m.group("who"), m.group("what"))] = m.group("value")
        if t == "--author" and i + 1 < len(toks):
            problems += fmt.check_author(*fmt.parse_ident(toks[i + 1]), what="--author")
        elif t.startswith("--author="):
            problems += fmt.check_author(*fmt.parse_ident(t[len("--author="):]), what="--author")
        elif t in ("-c", "-C") and i + 1 < len(toks) and toks[i + 1].lower().startswith(("user.name=", "user.email=")):
            key, _, val = toks[i + 1].partition("=")
            problems += fmt.check_author(val if key.lower() == "user.name" else "",
                                         val if key.lower() == "user.email" else "", what=f"-c {key}")
    for sub, args in git_calls(toks):
        rest = [x for x in args if not x.startswith("-")]
        if sub == "config" and len(rest) >= 2 and rest[0].lower() in ("user.name", "user.email"):
            name = rest[1] if rest[0].lower() == "user.name" else ""
            email = rest[1] if rest[0].lower() == "user.email" else ""
            problems += fmt.check_author(name, email, what=f"git config {rest[0]}")
    for who in ("AUTHOR", "COMMITTER"):
        name, email = env.get((who, "NAME"), ""), env.get((who, "EMAIL"), "")
        if name or email:
            problems += fmt.check_author(name, email, what=f"GIT_{who}_*")
    return problems


SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")"}


def git_calls(toks: list[str]):
    """(subcommand, its arguments) for each `git …` in the tokens, global options skipped."""
    calls, i = [], 0
    while i < len(toks):
        if os.path.basename(toks[i]) == "git":
            j = i + 1
            while j < len(toks) and toks[j].startswith("-"):
                j += 2 if toks[j] in ("-c", "-C") else 1
            if j < len(toks):
                k = j + 1
                while k < len(toks) and toks[k] not in SEPARATORS:
                    k += 1
                calls.append((toks[j], toks[j + 1:k]))
                i = k
                continue
        i += 1
    return calls


def branch_problems(fmt, toks: list[str]) -> list[str]:
    names = []
    for sub, args in git_calls(toks):
        plain = [x for x in args if not x.startswith("-")]
        if sub in ("checkout", "switch"):
            for i, t in enumerate(args[:-1]):
                if t in ("-b", "-B", "--orphan", "-c", "-C", "--create", "--force-create"):
                    names.append(args[i + 1])
        elif sub == "branch":
            names += plain
        elif sub == "push":
            names += [x.split(":", 1)[-1] for x in plain[1:]]
    problems = []
    for n in names:
        problems += fmt.check_branch_agent(n.removeprefix("+").removeprefix("refs/heads/"))
    return problems


def decide(payload: dict):
    """The deny reason for one PreToolUse payload, or None to let it run."""
    if payload.get("tool_name") != "Bash":
        return None
    command = (payload.get("tool_input") or {}).get("command") or ""
    gits = {m.group("sub") for m in GIT_RE.finditer(command)}
    gh = bool(GH_RE.search(command))
    if not gits and not gh:
        return None
    project = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
    fmt = load_fmt(project)
    if fmt is None:
        if gh or gits & (TEXT_SUBS | {"config"}):
            return ("Refused by the no-agent-attribution hook: it could not find the shared fmt.py "
                    "(.claude/hooks/tmflow/fmt.py, from Techmirion/workflows `tm.py repo-init`), so it cannot check "
                    "this command for agent attribution. Ask the person to install it. " + RULE)
        return None
    toks = tokens(command)
    cwd = payload.get("cwd") or project
    problems = []
    if gh or gits & TEXT_SUBS:
        lines = []
        for text in texts_of(command, toks, cwd):
            for line in fmt.agent_lines(text):
                if line not in lines:
                    lines.append(line)
        problems += [f"the text names the agent that did the work: `{x[:80]}`" for x in lines[:3]]
        if gits & TEXT_SUBS and not lines:
            co = [x for text in texts_of(command, toks, cwd) for x in fmt.coauthor_lines(text)]
            if co:
                problems.append(f"a commit never carries a `Co-Authored-By:` trailer: `{co[0][:80]}`")
    if gits:
        problems += identity_problems(fmt, toks)
        if gits & {"checkout", "switch", "branch", "push"}:
            problems += branch_problems(fmt, toks)
    if not problems:
        return None
    seen = []
    for p in problems:
        if p not in seen:
            seen.append(p)
    return "Refused by the no-agent-attribution hook: " + "; ".join(seen) + ". " + RULE


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    reason = decide(payload)
    if reason:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": reason}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
