import pytest

from tmflow import fmt


# --- branches (git.md 4, 14) ------------------------------------------------

@pytest.mark.parametrize("name,issue", [
    ("fix/34-login-redirect", 34),
    ("feat/7-greek-search", 7),
    ("hotfix/120-broken-sse", 120),
    ("fix/34-2fa-login", 34),
    ("docs/readme", None),
    ("chore/ci-pins", None),
    ("refactor/12-split.parts", 12),
    ("test/9-build_check", 9),
])
def test_valid_branches(name, issue):
    assert fmt.parse_branch(name) is not None
    assert fmt.issue_from_branch(name) == issue


@pytest.mark.parametrize("name", [
    "fix/34",                 # topic missing
    "fix/0-x",                # issue 0 does not exist
    "Fix/34-x",               # type in uppercase
    "fix/34-Login",           # uppercase topic
    "feature/34-x",           # not a type
    "fotis/34-x",             # person name instead of a type
    "fix-34-x",               # no slash
    "fix/34-x-",              # trailing dash
    "fix/34--x",              # double dash
    "fix/",                   # empty
    "wip/thing",
    "preview/demo",           # reserved for previews without a PR, not a PR branch
])
def test_invalid_branches(name):
    assert fmt.parse_branch(name) is None
    assert fmt.issue_from_branch(name) is None
    assert fmt.check_branch(name)


@pytest.mark.parametrize("name", ["dev", "main", "dependabot/github_actions/actions/checkout-7.0.1"])
def test_exempt_branches(name):
    assert fmt.check_branch(name) == []


def test_issue_expected_for_more_than_a_chore():
    assert fmt.check_branch("feat/search")          # a feature starts from an issue
    assert fmt.check_branch("hotfix/broken")
    assert fmt.check_branch("chore/ci") == []
    assert fmt.check_branch("docs/readme") == []


# --- subjects (git.md 5, 14) ------------------------------------------------

@pytest.mark.parametrize("s", [
    "fix(auth): redirect after login (#34)",
    "fix(auth): redirect after login",
    "feat(ui): two refs (#34, #40)",
    "fix(api): from another repo (Techmirion/other#7)",
    "fix(api): mixed (#34, Techmirion/other#7)",
    "chore(deps): bump actions/checkout from 6 to 7",
    "docs(readme): explain the loop",
    "refactor(build/py): split parts (#3)",
    "test(release.lib): ancestor check (#5)",
    "hotfix(sse): keep-alive pings (#120)",
    "fix(auth): handles (see docs)",
])
def test_valid_subjects(s):
    assert fmt.check_subject(s) == [], s


@pytest.mark.parametrize("s", [
    "fix: no place",
    "Fix(auth): capital type",
    "fix(Auth): capital place",
    "fix(auth):no space",
    "fix(auth):  two spaces",
    "fix(auth): ",
    "feature(ui): not a type",
    "style(css): not a type",
    "fix(auth)!: breaking marker is not part of our format",
    "brand: app name Novit (S2130)",
    "fix(auth): bad ref (#)",
    "fix(auth): bad ref (# 34)",
    "fix(auth): bad ref (#34,#40)",
    "release: v1.2.0 only for PR titles",
    "random text",
])
def test_invalid_subjects(s):
    assert fmt.check_subject(s), s


@pytest.mark.parametrize("s", [
    "Merge pull request #12 from Techmirion/fix/34-login-redirect",
    "Merge branch 'dev' into fix/34-login-redirect",
    "Merge remote-tracking branch 'origin/dev'",
    'Revert "fix(auth): redirect after login (#34)"',
    'Reapply "fix(auth): redirect after login (#34)"',
])
def test_exempt_subjects(s):
    assert fmt.subject_exempt(s)
    assert fmt.check_subject(s) == []


def test_autosquash_allowed_locally_but_warned_in_ci():
    s = "fixup! fix(auth): redirect after login (#34)"
    assert fmt.check_subject(s, allow_autosquash=True) == []
    assert fmt.check_subject(s)


def test_parse_subject_parts():
    p = fmt.parse_subject("fix(auth): redirect after login (#34, #40)")
    assert p["type"] == "fix" and p["place"] == "auth" and p["msg"] == "redirect after login"
    assert fmt.split_refs(p["refs"]) == ["#34", "#40"]


# --- PR titles ----------------------------------------------------------------

@pytest.mark.parametrize("t", [
    "release: v1.4.0 search and login",
    "release: v0.1.0",
    "fix(auth): redirect after login (#34)",
    "chore(release): sync main into dev",
])
def test_valid_titles(t):
    assert fmt.check_title(t) == []


@pytest.mark.parametrize("t", ["release: 1.4.0", "release v1.4.0", "release: v1.4", "Update README.md", "fix login"])
def test_invalid_titles(t):
    assert fmt.check_title(t)


# --- adding the reference (prepare-commit-msg) --------------------------------

@pytest.mark.parametrize("before,after", [
    ("fix(auth): redirect", "fix(auth): redirect (#34)"),
    ("fix(auth): redirect (#34)", "fix(auth): redirect (#34)"),
    ("fix(auth): redirect (#40)", "fix(auth): redirect (#34, #40)"),
    ("fix(auth): redirect (#40, #34)", "fix(auth): redirect (#40, #34)"),
    ("fix(auth): redirect (Techmirion/other#7)", "fix(auth): redirect (#34, Techmirion/other#7)"),
    ("fix(auth): handle #34 inline", "fix(auth): handle #34 inline"),
    ("fix(auth): not #345", "fix(auth): not #345 (#34)"),
    ("fix(auth): other repo Techmirion/x#34", "fix(auth): other repo Techmirion/x#34 (#34)"),
    ("Merge branch 'dev' into fix/34-x", "Merge branch 'dev' into fix/34-x"),
    ('Revert "fix(auth): x (#34)"', 'Revert "fix(auth): x (#34)"'),
    ("fixup! fix(auth): x", "fixup! fix(auth): x"),
    ("", ""),
    ("not even the format", "not even the format (#34)"),
])
def test_add_issue_ref(before, after):
    assert fmt.add_issue_ref(before, 34) == after
    assert fmt.add_issue_ref(fmt.add_issue_ref(before, 34), 34) == after  # idempotent


def test_add_ref_to_message_keeps_body_and_comments():
    text = "fix(auth): redirect\n\nWhy it was broken.\n# Please enter the commit message\n"
    assert fmt.add_ref_to_message(text, 34) == "fix(auth): redirect (#34)\n\nWhy it was broken.\n# Please enter the commit message\n"


def test_add_ref_to_message_editor_template_is_left_alone():
    text = "\n# Please enter the commit message for your changes.\n# On branch fix/34-x\n"
    assert fmt.add_ref_to_message(text, 34) == text
    assert fmt.subject_of(text) == ""


def test_message_lines_stop_at_scissors():
    text = "fix(a): b\n\nbody\n" + fmt.SCISSORS + "\ndiff --git a b\nFixes #3\n"
    assert fmt.message_lines(text) == ["fix(a): b", "", "body"]


def test_custom_comment_char():
    text = "; comment\nfix(a): b\n"
    assert fmt.subject_of(text, ";") == "fix(a): b"


# --- PR bodies (git.md 6) -------------------------------------------------------

TEMPLATE = """## Issue

<!-- One line: `Fixes #N` if this PR completes the issue, `Refs #N` if it is part of the work. -->
Fixes #

- [ ] No issue needed (a typo, a chore or a dependency bump)
"""


def test_untouched_template_warns():
    assert fmt.check_body(TEMPLATE)


def test_fixes_line_passes():
    assert fmt.check_body(TEMPLATE.replace("Fixes #\n", "Fixes #34\n")) == []
    assert fmt.check_body("Refs #34") == []
    assert fmt.check_body("- fixes #34") == []
    assert fmt.check_body("Fixes Techmirion/other#7") == []


def test_no_issue_box_ticked_passes():
    assert fmt.check_body(TEMPLATE.replace("- [ ] No issue needed", "- [x] No issue needed")) == []
    assert fmt.check_body(TEMPLATE.replace("- [ ] No issue needed", "- [X] No issue needed")) == []


def test_refs_inside_html_comment_do_not_count():
    assert fmt.check_body("<!-- Fixes #34 -->")


def test_fixes_mid_sentence_does_not_count():
    assert fmt.check_body("This PR fixes #34 I think")


def test_branch_issue_missing_from_body_warns():
    assert fmt.check_body("Fixes #40", branch_issue=34)
    assert fmt.check_body("Refs #34\nFixes #40", branch_issue=34) == []


def test_closing_refs():
    body = "Fixes #1\ncloses #2\nResolved: #3\nfixed #1\nRefs #9\n<!-- Fixes #8 -->\nprefix #7\nFix Techmirion/o#4"
    assert fmt.closing_refs(body) == ["#1", "#2", "#3", "Techmirion/o#4"]


# --- versions (git.md 12) ---------------------------------------------------------

def test_versions():
    assert fmt.parse_version("v1.2.3") == (1, 2, 3)
    assert fmt.parse_version("1.2.3") == (1, 2, 3)
    for bad in ("v1.2", "v01.2.3", "v1.2.3-rc1", "", "vx.y.z"):
        assert fmt.parse_version(bad) is None
    assert fmt.release_tags(["v1", "v0.9.0", "v0.10.0", "latest", "v1.0.0-rc1"]) == [(0, 9, 0), (0, 10, 0)]
    assert fmt.next_patch(["v0.9.0", "v0.10.0", "v1"]) == (0, 10, 1)
    assert fmt.next_patch([]) == (0, 0, 1)


def test_version_from_body():
    assert fmt.version_from_body("Version: v1.4.0\n\nstuff") == (1, 4, 0)
    assert fmt.version_from_body("intro\nVersion:   v2.0.0  \n") == (2, 0, 0)
    assert fmt.version_from_body("Version: 1.4.0") is None
    assert fmt.version_from_body("<!-- Version: v9.9.9 -->") is None
    assert fmt.version_from_body("") is None


# --- Co-Authored-By (git.md 5) ----------------------------------------------

@pytest.mark.parametrize("text", [
    "fix(a): b\n\nCo-Authored-By: Someone <s@example.invalid>",
    "fix(a): b\n\nco-authored-by: Someone <s@example.invalid>\n",
    "fix(a): b\n\n  CO-AUTHORED-BY : Someone",
    "fix(a): b\n\nSigned-off-by: Me <m@example.invalid>\nCo-authored-by:Someone",
    "Merge branch 'x' into dev\n\nCo-Authored-By: Someone",
])
def test_coauthor_trailer_found(text):
    assert len(fmt.coauthor_lines(text)) == 1
    problems = fmt.check_no_coauthor(text)
    assert len(problems) == 1 and "Co-Authored-By" in problems[0]


@pytest.mark.parametrize("text", [
    "fix(a): b",
    "fix(a): b\n\nWritten together, co-authored by the team.",
    "fix(a): b\n\nSigned-off-by: Me <m@example.invalid>",
    "docs(git): say that Co-Authored-By: lines are refused",  # not at the start of a line
    "",
])
def test_no_coauthor_trailer(text):
    assert fmt.coauthor_lines(text) == []
    assert fmt.check_no_coauthor(text) == []


# --- no agent named (git.md 5) ----------------------------------------------

@pytest.mark.parametrize("text", [
    "fix(a): b\n\nClaude-Session: https://claude.ai/code/session_x",
    "fix(a): b\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)",
    "## Checklist\n\n- [x] An AI assistant did part of this work: Claude (Cowork).",
    "body\n\n  generated by Claude",
    "body\n\nMade with Copilot",
    "body\n\nhttps://claude.ai/code/session_01ABC",
    # our own agents are not an exception any more (owner's decision, 16 Dec 2026)
    "body\n\nGenerated with Omicron",
    "- [x] An AI assistant did part of this work: Ypsilon",
    "- [x] An AI assistant did part of this work: Omega, checked by Fotis",
    "body\n\nDrafted by Omicron.",
    "body\n\nGenerated with Omicron and Claude",
    "body\n\n**Generated with Omicron**",
    "body\n\nThis PR was generated with Codex.",
    "body\n\nWritten by Claude Opus 4.5",
    "body\n\ndone with Claude/pi",
    "body\n\nAI: Omicron drafted it, Fotis checked",
    # session links and trailers, ours included
    "body\n\nOmicron-Session: 1234",
    "body\n\nSession: https://dev.techmirion.com/harness/fotis/t/12",
    "body\n\n[thread](https://dev.techmirion.com/harness/fotis/)",
    # `…-by:` trailers that name an agent
    "fix(a): b\n\nCo-Authored-By: Claude <noreply@anthropic.com>",
    "fix(a): b\n\nCo-Authored-By: Omicron <omicron@techmirion.com>",
    "fix(a): b\n\nSigned-off-by: Claude (S3576) <x@example.org>",
    "body\n\nAssisted-by: Ypsilon",
    "body\n\nReviewed-by: Giannis / Ypsilon",
])
def test_agent_line_found(text):
    assert len(fmt.agent_lines(text)) == 1
    problems = fmt.check_no_agent(text, what="the PR body")
    assert len(problems) == 1 and problems[0].startswith("the PR body names the agent")


@pytest.mark.parametrize("text", [
    "docs(agents): CLAUDE.md imports AGENTS.md",
    "fix(a): b\n\nthe file is generated with pip-compile",
    "- [ ] An AI assistant did part of this work: <!-- say which -->",
    "<!-- 🤖 Generated with [Claude Code](https://claude.com/claude-code) -->",
    "feat(doctor): the agent runs it before every push",
    "Reviewed-by: Fotis Pechlivanis <f@example.org>",
    "Co-authored-by: Giannis <g@example.org>",  # a person: not an agent line (check_no_coauthor refuses it in a commit)
    "Open https://dev.techmirion.com/harness/fotis/ to watch the thread",
])
def test_agent_line_not_found(text):
    assert fmt.agent_lines(text) == []
    assert fmt.check_no_agent(text) == []


#: Omicron, Ypsilon and Omega are product names too: a mention is never an attribution.
PRODUCT_MENTIONS = [
    "feat(m22): training omicron",
    "feat(m22): start the training of Omicron on the new corpus (#22)",
    "fix(gw): add the X-Omicron-Priority header",
    "chore(evals): bump omicron-evals to 0.4",
    "docs(demos): omicron-demos README",
    "Omicron answers in Greek now",
    "Ypsilon now runs on the box",
    "Written with Omicron's tokenizer in mind",
    "Made with Omicron evals",
    "Built with Omicron (the model is called at runtime)",
    "Tested with Omicron 2.1",
    "Model: Omicron-2 (checkpoint 4500)",
    "Omega: the third model, for long documents",
    "## Omicron\n\nThe decisions API of Omicron moves to /v2.",
]


@pytest.mark.parametrize("text", PRODUCT_MENTIONS)
def test_product_mentions_are_not_attribution(text):
    assert fmt.agent_lines(text) == []
    assert fmt.check_no_agent(text) == []
    assert fmt.strip_attribution(text) == (text, [])


def test_a_coauthor_trailer_is_refused_for_every_agent_and_every_person():
    assert fmt.check_no_coauthor("fix(a): b\n\nCo-Authored-By: Omicron <o@techmirion.com>")
    assert fmt.check_no_coauthor("fix(a): b\n\nCo-Authored-By: Giannis <g@example.org>")


def test_the_exception_is_gone():
    assert not hasattr(fmt, "OUR_AGENTS")
    assert {a.lower() for a in fmt.TEAM_AGENTS} <= fmt.AGENT_WORDS


# --- author, committer and tagger identities (git.md 5) -----------------------

@pytest.mark.parametrize("name,email", [
    ("Claude", ""),
    ("claude", "claude@forthought.gr"),
    ("Claude", "noreply@anthropic.com"),
    ("Claude (operator S2946)", "fotios@example.org"),
    ("Claude (S3576)", ""),
    ("Techmirion operator (Claude, via Marios)", "marios@example.org"),
    ("FORTHought operator", "ops@forthought.gr"),
    ("operator", ""),
    ("Marios (operator)", "marios@example.org"),
    ("fable-s767", ""),
    ("Codex", ""),
    ("Giannis / Ypsilon", "giannis@example.org"),
    ("Fotios Pechlivanis", "someone@anthropic.com"),
    ("Copilot", "198982749+Copilot@users.noreply.github.com"),
    ("copilot-swe-agent[bot]", ""),
    ("cursor[bot]", ""),
    ("devin-ai-integration[bot]", ""),
    ("Omicron", "omicron@techmirion.com"),
    ("Fotis", "operator@techmirion.com"),
    ("Ypsilon", ""),
    ("Omega", ""),
    ("Claude Code", ""),
    ("AI", ""),
])
def test_agent_identities_are_refused(name, email):
    problems = fmt.check_author(name, email, what="the committer")
    assert len(problems) == 1 and problems[0].startswith("the committer is `")
    assert fmt.agent_identity(name, email)


@pytest.mark.parametrize("name,email", [
    ("Fotios Pechlivanis", "fotios.pechlivanis@gmail.com"),
    ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com"),
    ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com"),
    ("techmirion-automation[bot]", "1+techmirion-automation[bot]@users.noreply.github.com"),
    ("Techmirion release", "releases@techmirion.com"),
    ("Launchpad Acceptance", "launchpad@techmirion.com"),
    ("renovate[bot]", ""),
    ("GitHub", "noreply@github.com"),
    ("Devin Smith", "devin@example.org"),
    ("Cody Lee", "cody@example.org"),
    ("Pi Wang", "pi@example.org"),
    ("Ai Nakamura", "ai.nakamura@example.org"),
    ("", ""),
])
def test_people_and_ordinary_bots_may_author(name, email):
    assert fmt.check_author(name, email) == []


def test_parse_ident():
    assert fmt.parse_ident("Claude <noreply@anthropic.com>") == ("Claude", "noreply@anthropic.com")
    assert fmt.parse_ident("Ypsilon") == ("Ypsilon", "")


# --- branch names that name an agent (git.md 4) -------------------------------

@pytest.mark.parametrize("name", [
    "claude/fix-login-a1b2c", "codex/add-tests", "copilot/fix-34", "cursor/x", "omicron/eval-run",
    "s2528/fp-kanon-port-combobox", "Claude/x", "operator/cleanup",
])
def test_agent_branch_prefixes_are_refused(name):
    assert len(fmt.check_branch_agent(name)) == 1


@pytest.mark.parametrize("name", [
    "feat/m22-training-omicron", "fix/34-claude-md-import", "chore/omicron-evals-bump", "dev", "main",
    "dependabot/github_actions/dev/x", "docs/codex-notes", "feat/pi-package",
])
def test_branches_that_only_mention_a_product_pass(name):
    assert fmt.check_branch_agent(name) == []


# --- strip_attribution (the sanitize workflow) -------------------------------

def test_strip_removes_signoff_session_link_and_dangling_separator():
    body = ("## What and why\n\nA fix.\n\n- [x] No issue needed\n\n---\n\n"
            "🤖 Generated with [Claude Code](https://claude.com/claude-code)\n\n"
            "https://claude.ai/code/session_01ABC\n")
    new, removed = fmt.strip_attribution(body)
    assert new == "## What and why\n\nA fix.\n\n- [x] No issue needed\n"
    assert len(removed) == 2
    assert fmt.strip_attribution(new) == (new, [])


def test_strip_keeps_comments_mentions_and_people():
    body = ("Fixes #3\n\n<!-- 🤖 Generated with [Claude Code](https://claude.com/claude-code) -->\n"
            "The X-Omicron-Priority header is read now.\n"
            "Co-authored-by: Giannis <g@example.org>\n"
            "Co-Authored-By: Omicron <omicron@techmirion.com>\n"
            "Generated with Omicron\n")
    new, removed = fmt.strip_attribution(body)
    assert removed == ["Co-Authored-By: Omicron <omicron@techmirion.com>", "Generated with Omicron"]
    assert new == ("Fixes #3\n\n<!-- 🤖 Generated with [Claude Code](https://claude.com/claude-code) -->\n"
                   "The X-Omicron-Priority header is read now.\n"
                   "Co-authored-by: Giannis <g@example.org>\n")


@pytest.mark.parametrize("body", [None, "", "plain text", "line\r\nGenerated with Claude\r\nmore\r\n",
                                  "Generated with Claude", "a\n\n\n\nb\nMade with Copilot\n"])
def test_strip_is_idempotent(body):
    once, _ = fmt.strip_attribution(body)
    assert fmt.strip_attribution(once) == (once, [])


def test_strip_returns_the_same_string_when_nothing_changes():
    body = "a\n\n\n\nb\n"  # extra blank lines are left alone when nothing is removed
    new, removed = fmt.strip_attribution(body)
    assert new is body and removed == []


# --- one line and merge subjects (git.md 5, #25) -----------------------------

@pytest.mark.parametrize("text", [
    "fix(a): b",
    "fix(a): b\n",
    "fix(a): b\n\n# a comment git drops\n",
    "fix(a): b\n\nCo-Authored-By: X <x@example.org>",  # reported by check_no_coauthor
    "fix(a): b\n\nFixes #34",  # reported as a closing keyword
    "fix(a): b\n# ------------------------ >8 ------------------------\nthe diff\n",
])
def test_one_line_passes(text):
    assert fmt.check_one_line(text) == []


def test_body_is_reported():
    problems = fmt.check_one_line("fix(a): b\n\nwhy it was done\nand how\n")
    assert len(problems) == 1 and "body (2 lines)" in problems[0]


@pytest.mark.parametrize("s", [
    "Merge branch 'dev' into fix/34-x",
    "Merge pull request #12 from Techmirion/fix/34-x",
    "Merge remote-tracking branch 'origin/dev'",
    "chore(dev): merge feat/shell into dev",
])
def test_merge_subjects_that_pass(s):
    assert fmt.check_merge_subject(s) == []


@pytest.mark.parametrize("s", [
    "Merge #35 (s2528/fp-kanon-port-combobox)",
    "merge dev into chore/playwright-1-64",
    "merge(next): tasks",
    "Merge main into dev",
])
def test_hand_written_merge_subjects_fail(s):
    assert fmt.check_merge_subject(s)
