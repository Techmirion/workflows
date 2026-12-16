"""Format rules of git.md sections 4, 5, 6 and 14: branch names, commit subjects,
PR titles and PR bodies.

Standalone on purpose (no imports from the rest of tmflow): the git hooks copy
this file next to themselves.

Every check returns a list of problems (strings). An empty list means OK. The
callers decide what a problem means: CI turns them into warnings (git.md 14,
"a failed format check is a warning, never a blocker"), the commit-msg hook
refuses the commit.
"""
from __future__ import annotations

import re

#: Branch and commit types (git.md 4).
TYPES = ("feat", "fix", "chore", "docs", "refactor", "test", "hotfix")
#: PR titles may also use `release` (git.md 14), for release PRs only.
TITLE_TYPES = TYPES + ("release",)
#: Types that are "more than a chore" and so should start from an issue (git.md 3).
ISSUE_EXPECTED = ("feat", "fix", "refactor", "hotfix")
#: Branches the branch-name check never looks at (git.md 14).
EXEMPT_BRANCHES = ("dev", "main")
EXEMPT_BRANCH_PREFIXES = ("dependabot/",)

_TYPE_ALT = "|".join(TYPES)
_TITLE_TYPE_ALT = "|".join(TITLE_TYPES)

#: `type/N-topic` or `type/topic`. Topic: lowercase letters and digits, joined by
#: single `-`, `.` or `_`. No person names (cannot be checked), no uppercase.
BRANCH_RE = re.compile(
    rf"^(?P<type>{_TYPE_ALT})/"
    r"(?:(?P<issue>[0-9]+)-)?"
    r"(?P<topic>[a-z0-9]+(?:[-._][a-z0-9]+)*)$"
)

#: One issue reference: `#34` or `Owner/repo#34` (git.md 5).
REF = r"(?:#[0-9]+|[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+#[0-9]+)"
#: The optional trailing reference group: `(#34)`, `(#34, #40)`, `(Techmirion/other#7)`.
REFS_GROUP = rf"\((?P<refs>{REF}(?:, {REF})*)\)"
#: The place: lowercase, digits, `.`, `_`, `-`, `/`. Required (git.md 5: `type(place)`).
PLACE = r"[a-z0-9][a-z0-9._/-]*"

#: `type(place): message` with an optional ` (#N)` style reference at the end.
SUBJECT_RE = re.compile(
    rf"^(?P<type>{_TYPE_ALT})\((?P<place>{PLACE})\): "
    rf"(?P<msg>\S(?:.*?\S)??)(?: {REFS_GROUP})?$"
)
#: PR titles: the same, plus `release: vX.Y.Z <summary>` (git.md 9 and 14).
RELEASE_TITLE_RE = re.compile(
    r"^release: (?P<version>v[0-9]+\.[0-9]+\.[0-9]+)(?: (?P<summary>\S.*))?$"
)
#: A trailing parenthesis that looks like a reference but is not a valid one.
BAD_REF_TAIL_RE = re.compile(r"\([^()]*#[^()]*\)$")
#: Exemptions (git.md 14): git's and GitHub's own merge subjects, and reverts.
MERGE_SUBJECT_RE = re.compile(
    r"^Merge (?:pull request #[0-9]+ from |branch |branches |remote-tracking branch |tag |commit |[0-9a-f]{7,40} )"
)
REVERT_SUBJECT_RE = re.compile(r'^(?:Revert|Reapply) ".*"$')
#: Local-only helper commits that are squashed away before review (git.md 4).
AUTOSQUASH_RE = re.compile(r"^(?:fixup|squash|amend)! ")

#: PR body: `Fixes #N` / `Refs #N` on a line of its own (git.md 6).
BODY_REF_RE = re.compile(rf"^[ \t]*(?:[-*][ \t]+)?(?P<kw>Fixes|Refs)[ \t]+(?P<ref>{REF})\b", re.I | re.M)
#: The template's box, ticked: `- [x] No issue needed`.
NO_ISSUE_RE = re.compile(r"^[ \t]*[-*][ \t]+\[[xX]\][ \t]+No issue needed", re.I | re.M)
#: Every GitHub closing keyword, for the release body (people do write `Closes`).
CLOSING_RE = re.compile(
    rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)[ \t]*:?[ \t]+(?P<ref>{REF})\b", re.I
)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
#: A `Co-Authored-By:` trailer, in any case. Commits never carry one (git.md 5).
COAUTHOR_RE = re.compile(r"^[ \t]*co-authored-by[ \t]*:.*$", re.I | re.M)
#: Every AI agent is named in git no more than any other: outside assistants and our own
#: models alike (owner's decision of 16 Dec 2026, git.md 5, ai-guardrails.md 3). Our models
#: Omicron, Ypsilon and Omega used to be an exception; they are not any more. They are also
#: product names (the repos omicron-demos and omicron-evals, a branch feat/m22-training-omicron,
#: an `X-Omicron-Priority` header), so only an ATTRIBUTION is refused: a sign-off line, a
#: session link, a `…-by:` trailer or an author identity that names an agent. A mention is fine.
TEAM_AGENTS = ("Omicron", "Ypsilon", "Omega")
#: The agent names an attribution line is looked for with (lowercase regex pieces).
_AGENT_ALT = (
    r"claude(?:[ \t-]code)?|codex(?:[ \t-]cli)?|copilot|chatgpt|gpt-?[0-9][\w.-]*|openai|cursor|gemini"
    r"|aider|devin|windsurf|codeium|tabnine|pi|omicron|ypsilon|omega"
)
#: One agent as a sign-off writes it: `Claude`, `[Claude Code](https://…)`, `Claude Opus 4.5`, `Omicron v2`.
_AGENT_REF = (
    rf"\[?(?:{_AGENT_ALT})"
    r"(?:[ \t]+(?:code|cli|agent|opus|sonnet|haiku|pro|flash|ultra|mini|v?[0-9][\w.]*))*"
    r"\]?(?:\([^)\s]*\))?"
)
#: Several agents in one sign-off: `Claude/pi`, `Omicron and Claude`, `Codex + Copilot`.
_AGENT_LIST = rf"{_AGENT_REF}(?:[ \t]*(?:/|,|&|\+|and)[ \t]*{_AGENT_REF})*"
#: Session, thread and task links of the assistants and of our own harness.
_SESSION_URL = (
    r"https?://(?:claude\.ai/(?:code|chat|share)/\S*|chatgpt\.com/(?:codex|share|c)/\S*"
    r"|[\w.-]*techmirion\.com/harness/\S*|[\w.-]*forthought\.gr/harness/\S*)"
)
#: A line that attributes the work to an agent. Always a whole line, so a mention of a product
#: inside a sentence ("the X-Omicron-Priority header", "written with Omicron's tokenizer in mind")
#: is never one.
AGENT_LINE_RE = re.compile(
    r"^[ \t]*(?:"
    # sign-off: `🤖 Generated with [Claude Code](…)`, `Drafted by Omicron.`, `done with Claude/pi`
    r"(?:[-*+>][ \t]+)*(?:[*_]{1,2})?(?:🤖[ \t]*)?"
    r"(?:this (?:pr|pull request|change|commit|issue|comment|review|release) (?:was|is)[ \t]+)?"
    r"(?:generated|written|created|made|drafted|authored|produced|done|co-authored|assisted|prepared)"
    r"[ \t]+(?:with|by|using|via|through|with the help of|with help from)[ \t]+"
    rf"{_AGENT_LIST}[*_]*[ \t]*(?:[.!:;,(—–-].*)?"
    # a session trailer: `Claude-Session: …`, `Omicron-Thread: …`, `Agent session: …`
    rf"|(?:{_AGENT_ALT}|agent|ai)[ \t-](?:session|thread|task|run|conversation)(?:[ \t-]?(?:id|url|link))?[ \t]*:.*"
    # a session link alone on its line, bare, labelled or as a markdown link
    rf"|(?:[\w -]{{0,24}}:[ \t]*)?(?:\[[^\]]*\]\()?<?{_SESSION_URL}>?\)?[ \t]*"
    # an AI line: `AI: Omicron drafted it`, `Assistant: Claude Code`
    rf"|(?:[-*+][ \t]+)?(?:ai|agent|assistant|ai assistant|ai-assisted|ai assistance)[ \t]*:[ \t]*{_AGENT_REF}\b.*"
    # the old PR checklist box, ticked
    r"|[-*][ \t]+\[[xX]\][ \t]+an ai assistant did part of this work\b.*"
    r")$",
    re.I | re.M,
)
#: A `…-by:` trailer (`Co-Authored-By:`, `Signed-off-by:`, `Assisted-by:`, `Reviewed-by:` …).
#: It is an agent line when the identity it names is an agent's (`check_author`).
BY_TRAILER_RE = re.compile(r"^[ \t]*(?P<key>[A-Za-z][\w-]*-by)[ \t]*:[ \t]*(?P<value>.*?)[ \t]*$", re.I)

#: Identities that may author, commit or tag: the ordinary bots (no AI behind them).
ALLOWED_IDENTITIES = ("dependabot[bot]", "github-actions[bot]", "techmirion-automation[bot]",
                      "Techmirion release", "Launchpad Acceptance")
#: Words that make a name or an email an agent's or an operator session's. Not `pi`, `ai` or
#: `devin` as words (people are called that): those count only as the whole name, or in a bot.
AGENT_WORDS = frozenset({
    "claude", "anthropic", "codex", "copilot", "chatgpt", "gpt", "openai", "cursor", "gemini", "aider",
    "windsurf", "codeium", "tabnine", "omicron", "ypsilon", "omega", "operator",
})
AGENT_WHOLE_NAMES = frozenset({
    "pi", "ai", "agent", "assistant", "bot", "llm", "ai agent", "ai assistant", "claude code", "fable",
})
#: Extra words that make a `…[bot]` an AI one (`devin-ai-integration[bot]`, `copilot-swe-agent[bot]`).
AI_BOT_WORDS = frozenset({"ai", "agent", "llm", "devin", "swe", "pi"})
#: An operator session's number: `Claude (S3576)`, `operator S2946`, `fable-s767`.
SESSION_WORD_RE = re.compile(r"^s[0-9]{3,5}$")
AGENT_EMAIL_DOMAIN_RE = re.compile(
    r"@(?:[\w-]+\.)*(?:anthropic\.com|claude\.ai|openai\.com|chatgpt\.com|cursor\.(?:com|sh)|githubcopilot\.com"
    r"|codeium\.com|windsurf\.com|devin\.ai|cognition\.ai)$",
    re.I,
)
IDENT_RE = re.compile(r"^(?P<name>.*?)[ \t]*<(?P<email>[^<>]*)>[ \t]*$")
#: Branch prefixes that name an agent or a session (`claude/…`, `codex/…`, `s2528/…`).
AGENT_BRANCH_RE = re.compile(
    r"^(?P<prefix>claude|codex|copilot|cursor|devin|gemini|aider|chatgpt|openai|windsurf|codeium"
    r"|omicron|ypsilon|omega|pi|operator|agent|ai|bot|s[0-9]{3,5})/",
    re.I,
)

VERSION_RE = re.compile(r"^v?(?P<major>0|[1-9][0-9]*)\.(?P<minor>0|[1-9][0-9]*)\.(?P<patch>0|[1-9][0-9]*)$")
#: Release tags. Exactly `vMAJOR.MINOR.PATCH`; the moving `v1` of the workflows repo is not one.
TAG_RE = re.compile(r"^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)$")
#: The `Version:` line of a release PR body (git.md 9).
VERSION_LINE_RE = re.compile(r"^Version:[ \t]*(?P<version>v[0-9]+\.[0-9]+\.[0-9]+)[ \t]*$", re.M)


# --- branches -------------------------------------------------------------

def branch_exempt(name: str) -> bool:
    return name in EXEMPT_BRANCHES or name.startswith(EXEMPT_BRANCH_PREFIXES)


def parse_branch(name: str):
    """Return (type, issue or None, topic) for a valid branch name, else None."""
    m = BRANCH_RE.match(name)
    if not m:
        return None
    topic = m.group("topic")
    if m.group("issue") is None and topic.isdigit():
        return None  # `fix/34`: the topic is missing
    issue = int(m.group("issue")) if m.group("issue") is not None else None
    if issue == 0:
        return None
    return m.group("type"), issue, topic


def issue_from_branch(name: str):
    """The issue number carried by a `type/N-topic` branch, or None."""
    parsed = parse_branch(name or "")
    return parsed[1] if parsed else None


def check_branch(name: str) -> list[str]:
    if branch_exempt(name):
        return []
    parsed = parse_branch(name)
    if parsed is None:
        return [
            f"branch `{name}` does not match `type/N-topic` or `type/topic` "
            f"(type one of {', '.join(TYPES)}; topic in lowercase letters, digits and dashes)"
        ]
    btype, issue, _ = parsed
    if issue is None and btype in ISSUE_EXPECTED:
        return [f"branch `{name}`: a `{btype}` change starts from an issue, name it `{btype}/N-topic`"]
    return []


# --- subjects and titles --------------------------------------------------

def subject_exempt(subject: str) -> bool:
    return bool(MERGE_SUBJECT_RE.match(subject) or REVERT_SUBJECT_RE.match(subject))


def parse_subject(subject: str):
    m = SUBJECT_RE.match(subject)
    return m.groupdict() if m else None


def split_refs(refs: str | None) -> list[str]:
    return [r.strip() for r in refs.split(",")] if refs else []


def check_subject(subject: str, *, allow_autosquash: bool = False) -> list[str]:
    """Check one commit subject (the first line of the message)."""
    if subject_exempt(subject):
        return []
    if AUTOSQUASH_RE.match(subject):
        return [] if allow_autosquash else [f"`{subject}`: squash fixup!/squash! commits before review"]
    if subject.startswith("release"):
        return [f"`{subject}`: `release` is a type for release PR titles, not for commits"]
    parsed = parse_subject(subject)
    if parsed:
        if parsed["refs"] is None and BAD_REF_TAIL_RE.search(subject):
            return [f"`{subject}`: the reference at the end is malformed; use (#N), (#N, #M) or (Owner/repo#N)"]
        return []
    return [
        f"`{subject}` does not match `type(place): message (#N)` "
        f"(type one of {', '.join(TYPES)}; place in lowercase; reference optional)"
    ]


def check_title(title: str) -> list[str]:
    """Check a PR title: the commit format, or `release: vX.Y.Z <summary>`."""
    if RELEASE_TITLE_RE.match(title):
        return []
    if subject_exempt(title):
        return []
    parsed = parse_subject(title)
    if parsed:
        if parsed["refs"] is None and BAD_REF_TAIL_RE.search(title):
            return [f"PR title `{title}`: the reference at the end is malformed; use (#N), (#N, #M) or (Owner/repo#N)"]
        return []
    return [
        f"PR title `{title}` does not match `type(place): message (#N)` "
        f"(or `release: vX.Y.Z <summary>` for a release PR)"
    ]


def add_issue_ref(subject: str, issue: int) -> str:
    """Append `(#N)` to a subject, or add `#N` to its trailing reference group.

    Idempotent: a subject that already references `#N` is returned unchanged.
    Exempt subjects (merge, revert, fixup!) are returned unchanged.
    """
    subject = subject.rstrip()
    if not subject or subject_exempt(subject) or AUTOSQUASH_RE.match(subject):
        return subject
    ref = f"#{issue}"
    m = re.search(rf" {REFS_GROUP}$", subject)
    if m:
        refs = split_refs(m.group("refs"))
        if ref in refs:
            return subject
        return subject[: m.start()] + " (" + ", ".join([ref] + refs) + ")"
    if re.search(rf"(?<![\w/]){re.escape(ref)}\b", subject):
        return subject
    return f"{subject} ({ref})"


# --- message files (hooks) ------------------------------------------------

SCISSORS = "# ------------------------ >8 ------------------------"


def message_lines(text: str, comment_char: str = "#") -> list[str]:
    """The lines of a commit message as git will keep them (comments and scissors cut)."""
    out = []
    for line in text.splitlines():
        if line.startswith(SCISSORS) or line == SCISSORS:
            break
        if comment_char and line.startswith(comment_char):
            continue
        out.append(line)
    return out


def subject_of(text: str, comment_char: str = "#") -> str:
    for line in message_lines(text, comment_char):
        if line.strip():
            return line.strip()
    return ""


def add_ref_to_message(text: str, issue: int, comment_char: str = "#") -> str:
    """Add `(#N)` to the subject line of a whole message file. Keeps everything else."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(SCISSORS):
            break
        if comment_char and line.startswith(comment_char):
            continue
        if line.strip():
            lines[i] = add_issue_ref(line, issue)
            return "\n".join(lines)
    return text


def coauthor_lines(text: str) -> list[str]:
    """Every `Co-Authored-By:` line of a commit message, stripped, in order."""
    return [m.group(0).strip() for m in COAUTHOR_RE.finditer(text or "")]


def check_no_coauthor(text: str) -> list[str]:
    """Refuse a `Co-Authored-By:` trailer (git.md 5). No exemption: merges, reverts and bots too."""
    if not coauthor_lines(text):
        return []
    return ["the message has a `Co-Authored-By:` trailer: commits never carry one (git.md 5), remove the line"]


def parse_ident(text: str) -> tuple[str, str]:
    """`Name <email>` as (name, email); a bare name as (name, "")."""
    m = IDENT_RE.match(text or "")
    return (m.group("name").strip(), m.group("email").strip()) if m else ((text or "").strip(), "")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def agent_identity(name: str, email: str = "") -> str | None:
    """Why `name <email>` is an agent's or an operator session's identity, or None.

    The ordinary bots of `ALLOWED_IDENTITIES` pass; so does any other `…[bot]` without an AI word
    in it. Refused: an agent's name or word in the name (`Claude`, `Claude (S3576)`, `Techmirion
    operator (Claude, via Marios)`, `Giannis / Ypsilon`, `Marios (operator)`), an operator session
    number (`fable-s767`), an agent word in the email's local part (`claude@…`, `omicron@…`), and
    an assistant vendor's domain (`@anthropic.com` …)."""
    name, email = (name or "").strip(), (email or "").strip()
    if not name and not email:
        return None
    if email and AGENT_EMAIL_DOMAIN_RE.search(email):
        return f"the email `{email}` belongs to an AI assistant's vendor"
    if name.lower() in {a.lower() for a in ALLOWED_IDENTITIES}:
        return None
    low = re.sub(r"\s+", " ", name.lower())
    words = _words(name)
    if low in AGENT_WHOLE_NAMES:
        return f"`{name}` is an agent's name"
    hit = next((w for w in words if w in AGENT_WORDS), None)
    if hit:
        return f"the name `{name}` names an agent or an operator (`{hit}`)"
    sess = next((w for w in words if SESSION_WORD_RE.match(w)), None)
    if sess:
        return f"the name `{name}` carries an operator session number (`{sess}`)"
    if low.endswith("[bot]") and any(w in AI_BOT_WORDS for w in words):
        return f"`{name}` is an AI agent's bot account"
    local = email.split("@", 1)[0].lower() if email else ""
    if "+" in local and "noreply.github.com" in email.lower():
        local = local.split("+", 1)[1]
    lwords = _words(local)
    hit = next((w for w in lwords if w in AGENT_WORDS or SESSION_WORD_RE.match(w)), None)
    if hit or (lwords and " ".join(lwords) in AGENT_WHOLE_NAMES - {"pi"}):
        return f"the email `{email}` names an agent or an operator"
    return None


def check_author(name: str, email: str = "", *, what: str = "the author") -> list[str]:
    """Refuse an agent or operator identity as author, committer or tagger (git.md 5,
    ai-guardrails.md 3): the responsible person commits under their own name and email."""
    why = agent_identity(name, email)
    if not why:
        return []
    shown = f"{name} <{email}>" if email else name
    return [f"{what} is `{shown}`: {why}. Agents work in the person's name: commits, merges and tags "
            "are authored and committed by the responsible person, under their own name and email (git.md 5)"]


def check_branch_agent(name: str) -> list[str]:
    """Refuse a branch named for an agent or a session (`claude/…`, `codex/…`, `s2528/…`)."""
    m = AGENT_BRANCH_RE.match(name or "")
    if not m or branch_exempt(name):
        return []
    return [f"branch `{name}` starts with `{m.group('prefix')}/`, an agent's or a session's name: a branch is "
            "named for the change, `type/N-topic`, never for who made it (git.md 4, 5)"]


def is_agent_line(line: str) -> bool:
    """One line that attributes the work to an agent: a sign-off, a session link or trailer, a
    ticked AI box, or a `…-by:` trailer whose identity is an agent's. A mention is not one."""
    if not line or not line.strip():
        return False
    if AGENT_LINE_RE.fullmatch(line.strip()):
        return True
    m = BY_TRAILER_RE.match(line)
    if m and m.group("value"):
        return agent_identity(*parse_ident(m.group("value"))) is not None
    return False


def agent_lines(text: str) -> list[str]:
    """Every line that attributes the work to an agent (`is_agent_line`), stripped, in order.
    HTML comments are left out. There is no exemption for any agent, ours included."""
    return [line.strip() for line in strip_comments(text).splitlines() if is_agent_line(line)]


def check_no_agent(text: str, *, what: str = "the message") -> list[str]:
    """Refuse a line that attributes the work to an agent (git.md 5): commits, merges, tags, PR
    titles and bodies, comments, issues and release notes alike. No agent is exempt."""
    lines = agent_lines(text)
    if not lines:
        return []
    return [f"{what} names the agent that did the work (`{lines[0][:60]}`): nothing in git names one (git.md 5), remove the line"]


def strip_attribution(text: str) -> tuple[str, list[str]]:
    """`text` without its agent lines (`is_agent_line`), and the lines removed.

    For text that is already posted (PR and issue bodies, comments, reviews, release notes).
    Lines inside HTML comments are kept. Idempotent: stripping the result removes nothing, so an
    edit made from it never calls for another. Unchanged text comes back as the same string."""
    if not text:
        return text, []
    spans = [(m.start(), m.end()) for m in HTML_COMMENT_RE.finditer(text)]
    kept, removed, pos = [], [], 0
    for line in text.splitlines(keepends=True):
        start, pos = pos, pos + len(line)
        in_comment = any(a < pos and start < b for a, b in spans)
        if not in_comment and is_agent_line(line.rstrip("\r\n")):
            removed.append(line.strip())
            continue
        kept.append(line)
    if not removed:
        return text, []
    new = "".join(kept)
    new = re.sub(r"(\r?\n)(?:[ \t]*\r?\n){2,}", r"\1\1", new)  # no gap of more than one blank line
    new = new.rstrip()
    # a separator left dangling at the end, as in `---` above a sign-off
    while new.endswith(("\n---", "\n***", "\n___")) or new in ("---", "***", "___"):
        new = new[:-3].rstrip()
    if text.endswith("\n") and new:
        new += "\n"
    return new, removed


def body_lines(text: str, comment_char: str = "#") -> list[str]:
    """The non-empty lines after the subject, as git keeps them (comments and scissors cut)."""
    return [line for line in message_lines(text, comment_char) if line.strip()][1:]


def check_one_line(text: str, comment_char: str = "#") -> list[str]:
    """A commit message is one line, no body (git.md 5): the why goes in the PR. Lines that
    other checks report on their own (Co-Authored-By, agent lines, closing keywords) are left
    to them. The caller exempts merges, reverts, fixup!/squash! and bots."""
    rest = [line for line in body_lines(text, comment_char)
            if not COAUTHOR_RE.fullmatch(line) and not agent_lines(line) and not closing_refs(line)]
    if not rest:
        return []
    n = len(rest)
    return [f"the message has a body ({n} line{'s' if n > 1 else ''}): a commit is one line (git.md 5), "
            "the why goes in the PR"]


def check_merge_subject(subject: str) -> list[str]:
    """A merge commit keeps git's or GitHub's own subject (`Merge branch …`, `Merge pull request
    #N from …`), or is written as `type(place): message` like any commit (git.md 5)."""
    if not subject or subject_exempt(subject):
        return []
    return check_subject(subject)

# --- PR bodies --------------------------------------------------------------

def strip_comments(body: str) -> str:
    return HTML_COMMENT_RE.sub("", body or "")


def body_refs(body: str) -> list[tuple[str, str]]:
    """(keyword, ref) pairs from `Fixes #N` / `Refs #N` lines, comments removed."""
    return [(m.group("kw").capitalize(), m.group("ref")) for m in BODY_REF_RE.finditer(strip_comments(body))]


def no_issue_ticked(body: str) -> bool:
    return bool(NO_ISSUE_RE.search(strip_comments(body)))


def check_body(body: str, *, branch_issue: int | None = None) -> list[str]:
    refs = body_refs(body)
    if not refs and not no_issue_ticked(body):
        return ["PR body has no `Fixes #N` or `Refs #N` line, and \"No issue needed\" is not ticked"]
    problems = []
    if branch_issue is not None and refs and f"#{branch_issue}" not in {r for _, r in refs}:
        problems.append(f"the branch names issue #{branch_issue}, but the body has no `Fixes #{branch_issue}` or `Refs #{branch_issue}`")
    return problems


def closing_refs(body: str) -> list[str]:
    """Every issue a body closes, in GitHub's sense (any closing keyword), in order, unique."""
    seen, out = set(), []
    for m in CLOSING_RE.finditer(strip_comments(body)):
        ref = m.group("ref")
        if ref not in seen:
            seen.add(ref)
            out.append(ref)
    return out


# --- versions ---------------------------------------------------------------

def parse_version(text: str):
    m = VERSION_RE.match((text or "").strip())
    if not m:
        return None
    return int(m.group("major")), int(m.group("minor")), int(m.group("patch"))


def format_version(v) -> str:
    return "v%d.%d.%d" % tuple(v)


def release_tags(tags) -> list[tuple[int, int, int]]:
    """The release versions among tag names, sorted ascending. `v1` and others are ignored."""
    return sorted(parse_version(t) for t in tags if TAG_RE.match(t))


def next_patch(tags):
    vs = release_tags(tags)
    major, minor, patch = vs[-1] if vs else (0, 0, 0)
    return (major, minor, patch + 1)


def version_from_body(body: str):
    m = VERSION_LINE_RE.search(strip_comments(body or ""))
    return parse_version(m.group("version")) if m else None
