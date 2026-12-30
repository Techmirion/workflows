# Techmirion/workflows

The shared automation of the Techmirion org: the one place where the git flow
(`git.md` sections 4 to 14) is implemented, so that no repo keeps its own copy.
Public, with no secrets in it, so public and private repos can both call it.

What is here:

| Path | What it is |
|---|---|
| `.github/workflows/{checks,checks-packages,pr-text,assign-reviewers,cleanup,release-pr,release,sync-dev,sanitize}.yml` | the reusable workflows (`on: workflow_call`) |
| `.github/workflows/self-*.yml` | this repo's own callers of the same workflows |
| `templates/` | ready-to-copy files for a repo: the caller workflows (`sanitize.yml` included), PR template, issue forms, CODEOWNERS, dependabot, pre-commit config, the `.gitignore` block of section 11, a `LICENSE` for private (proprietary) and public (MIT) repos, a `.env.example` stub, `AGENTS.md` with a one-line `CLAUDE.md` that imports it, and `claude/`: the Claude Code `settings.json` and PreToolUse hook that refuse agent attribution (installed as `.claude/`) |
| `hooks/` | the git hooks: `pre-commit` (gitleaks), `prepare-commit-msg` (adds `(#N)`), `commit-msg` (checks the format, refuses `Co-Authored-By:`, lines naming the agent, an agent as author or committer, and a branch named for an agent) |
| `.pre-commit-hooks.yaml` | the same hooks, for `pre-commit` |
| `labels.json` | the one label set (section 13), plus `wip` (section 6) |
| `scripts/tm.py` + `scripts/tmflow/` | all the logic, Python standard library only; the workflows only call it |
| `scripts/tmflow/doctor.py` | `tm.py doctor`: checks a clone before a commit, push or PR and fixes the safe things (below) |
| `scripts/install-hooks.sh` | installs the hooks as plain git hooks, no network |
| `scripts/install-gitleaks.sh` | installs the gitleaks binary (checksum-verified) into `~/.local/bin` |
| `tests/` | pytest for all of it |

## How a repo calls it

Copy `templates/.github/` into the repo (or let `repo-init` do it) and set the
repo's own commands in `checks.yml`:

```yaml
jobs:
  checks:
    uses: Techmirion/workflows/.github/workflows/checks.yml@v1
    with:
      test-command: "python3 -m pytest -q"
      lint-command: "ruff check ."
      workflows-ref: v1        # keep equal to the ref after @
```

A repo whose dependencies are private packages (the Kanon `@techmirion/*` packages on
GitHub Packages) passes a read token to the setup command, which only sees it as the env var
`NPM_TOKEN` (not the tests or the linters); the repo's `.npmrc` reads `${NPM_TOKEN}`:

```yaml
    uses: Techmirion/workflows/.github/workflows/checks.yml@v1
    secrets:
      NPM_TOKEN: ${{ secrets.NPM_TOKEN }}   # a classic PAT with read:packages, as a repo secret
```

A repo that installs the Kanon packages (`@techmirion/*` on GitHub Packages, public, but the
registry wants a token even to read them) calls `checks-packages.yml` instead of `checks.yml`,
adds `packages: read` to the permissions of its caller (a called job cannot have more than its
caller), and has an `.npmrc` that points `@techmirion` at `https://npm.pkg.github.com` and reads
`${NPM_TOKEN}`. The setup command gets the repo's own workflow token as `NPM_TOKEN` (not the tests
or the linters): no secret to create. `checks.yml` is the same without that token, for every
other repo.

```yaml
permissions:
  contents: read
  packages: read
  actions: read  # only for reuse-pass
jobs:
  checks:
    uses: Techmirion/workflows/.github/workflows/checks-packages.yml@v1
```

| Caller | Trigger | Does |
|---|---|---|
| `checks.yml` | PR into dev or main (opened, synchronize, reopened, or moved to another base); push to dev or main | tests, lint, gitleaks, attribution (these fail): `Co-Authored-By:` trailers and lines naming the agent in the new commits, their tags and the PR title and body, an agent or operator as author, committer or tagger, a branch or PR opened under an agent's name; format checks of branch, commits, PR title and body as **warnings** |
| `pr-text.yml` | PR into dev or main (opened, edited, reopened) | the PR title and body only: a line naming the agent fails, the format warns. No tests, no checkout of the repo |
| `assign-reviewers.yml` | `pull_request_target` opened, reopened | requests the owner from CODEOWNERS, or the deputy when the owner wrote the PR |
| `cleanup.yml` | PR closed and merged | deletes the head branch; never `dev`, `main`, the default branch, a fork's branch, or a branch with commits that were not merged |
| `release-pr.yml` | by hand (Actions tab or the hub) with a version | refuses unless main is an ancestor of dev and the version is above the last tag; opens `release: vX.Y.Z <summary>` with `Version: vX.Y.Z`, the merged PRs and one `Fixes #N` per completed issue (reverted PRs left out) |
| `release.yml` | push to main | finds the merged PR; version from `Version:` (release) or next patch (head `hotfix/*`); annotated tag; GitHub Release; fast-forwards dev, or opens `chore(release): sync main into dev` if dev moved |
| `sanitize.yml` | PR (opened, edited), issue (opened, edited), comment (created, edited), review (submitted, edited), review comment (created, edited), release (published, edited) | removes agent attribution lines from that text through the API, right after it is posted (see [No agent attribution](#no-agent-attribution)) |
| `sync-dev.yml` | push to main | **only for a repo not on the full flow** (no `release.yml`): fast-forwards dev to main, or opens `chore(release): sync main into dev` if dev moved; never tags or releases. Not copied by `repo-init` |

Why `sync-dev`: merging `dev` into `main` leaves the merge commit on `main`
only, so `dev` falls one commit behind with every merge. On the full flow
`release` brings it back. A repo that merges `dev` into `main` without a
release PR copies `templates/.github/workflows/sync-dev.yml` instead. Do not
use both: they would race.

`release-pr`, `release` and `sync-dev` need the automation App: the repo passes
`AUTOMATION_APP_ID` and `AUTOMATION_APP_KEY` as secrets (see the templates).
On the free plan, organisation secrets do not reach private repos, so private
repos need them as repo secrets (`repo-init` prints the commands).

Format rules (`scripts/tmflow/fmt.py`):

- branch `type/N-topic` or `type/topic`, type one of `feat fix chore docs refactor test hotfix`; exempt `dev`, `main`, `dependabot/*`;
- commit subject and PR title `type(place): message`, optional `(#N)`, `(#N, #M)`, `(Owner/repo#N)` at the end; PR titles may also be `release: vX.Y.Z <summary>`; exempt git's and GitHub's own merge subjects (`Merge branch …`, `Merge pull request #N from …`; a hand-written merge subject follows the format), reverts, Dependabot and the sync PR;
- a commit is one line, no body (the why goes in the PR): the `commit-msg` hook refuses a body and `checks` warns; reverts, fixup!/squash! and Dependabot are exempt;
- no commit carries a `Co-Authored-By:` trailer, merges, reverts and bots included: the `commit-msg` hook refuses it and `checks` fails on it (`tm.py check-trailers`, also usable locally: `python3 scripts/tm.py check-trailers origin/dev..HEAD`);
- nothing in git or on GitHub names an agent or is authored by one, our own Omicron, Ypsilon and Omega included: see [No agent attribution](#no-agent-attribution);
- PR body: a line `Fixes #N` or `Refs #N`, or `- [x] No issue needed`.

### Which runner

Every reusable workflow picks its runner. A public repo runs on GitHub's `ubuntu-latest`. A private repo
runs on one of the team's two runners, chosen only when the event says that the repo is private, so a
public repo never lands on them:

- `tm-ci`: `checks`, `checks-packages`, `pr-text`, `sanitize`, `assign-reviewers` and `cleanup`.
- `tm-release`: `release`, `release-pr` and `sync-dev`, which hold the key of the automation App.
  Never give this label to a job that runs the code of a PR or installs packages with their scripts.

A job that can write runs only the shared scripts, never a command of the repo or of a PR (a test
checks it). What remains: `checks` runs the code of PRs and their packages on `tm-ci`, as the same
user, so bad code there could reach the token of a later job on `tm-ci`.

The team runner has no sudo and no apt, and its system is read-only: `sudo …`, `apt-get install` or
`playwright install --with-deps` fail there. A repo that needs them opts out with one line, in the
`with:` of the caller:

```yaml
      runs-on: ubuntu-latest
```

It takes one job at a time. When it is down or busy, jobs wait in the queue; they do not move to
GitHub's runners by themselves.

### An edit of the PR text does not run the tests

`pr-text.yml` checks the title and body under its own check, `pr-text / pr-text`, in its own
concurrency group. The two callers go together: `checks.yml` passes `block-on-pr-text: false`, so
`checks` only warns about the text. If it failed there, it would stay red after the text was
corrected, because the edit does not run it again. A repo without the `pr-text` caller leaves the
input out, and `checks` fails on the text as before.

`checks.yml` still lists `edited`, because moving a PR to another base sends no other event, and
that needs the full checks. Its job runs for an `edited` event only when the base changed. For any
other edit GitHub shows a skipped run: it starts no runner, has a concurrency group of its own (so
it cancels nothing) and leaves the result of `checks / checks` as it was. Both conditions, on
`concurrency` and on the job, belong in the caller; copy them from the template.

### A push does not test again what its PR tested

With `reuse-pass: true` (off by default, on in the template) a green run records a pass: an artifact
`checks-pass-<key>`, kept 14 days. The key is a hash of the git tree that was tested (for a PR, the
merge commit), all inputs of the caller, and the tree of this repo at `workflows-ref`. A push whose
key has a pass from a successful run of the same workflow file skips setup, tests and lint and says
which run it reused; gitleaks, attribution and the format checks always run. With no pass, or when
the lookup fails, everything runs. PRs are always tested.

| Push | Result |
|---|---|
| merge of a PR, base not moved since its last green run | reused |
| the release merge into `main`, after its PR's green run | reused |
| `dev` fast-forwarded to `main` by `release` | reused |
| base moved since the PR's run, or the PR's run not finished or not green | tested |
| a direct push of new content; a pass older than 14 days; `v1` moved in between | tested |

The same tree means the same `.github/` and the same lockfiles, so they need no rule of their own.
What is not in the tree is not in the key: do not turn it on where the tests depend on the branch
name, the git history or a live service. The caller allows `actions: read`:

```yaml
permissions:
  contents: read
  actions: read  # reuse-pass: finds the run that already tested this tree
```

`checks.yml` and `checks-packages.yml` name no permissions of their own and use what the caller
allows, so a caller always sets `permissions`.

## No agent attribution

Agents work in the person's name (owner's decision of 16 Dec 2026, handbook `git.md` 5 and
`ai-guardrails.md` 3). **Nothing in git or on GitHub names an agent or is authored by one**: no
`Co-Authored-By:` trailer, no `Claude-Session:` line, no "Generated with …" sign-off, no session
or thread link, no agent's name as author, committer or tagger, in commits, merges, tags, branch
names, PR titles, bodies and comments, issues, reviews and release notes. There is no exception:
our own models, Omicron, Ypsilon and Omega, are treated like any outside assistant (the old
`fmt.OUR_AGENTS` exemption is gone).

They are also product names (the repos `omicron-demos` and `omicron-evals`, a branch
`feat/m22-training-omicron`, an `X-Omicron-Priority` header), so only **attribution** is refused,
never a mention. `fmt.py` holds the one definition:

- `fmt.is_agent_line` / `fmt.agent_lines`: a whole line that attributes the work: a sign-off that
  starts the line (`🤖 Generated with [Claude Code](…)`, `Drafted by Omicron.`, `done with
  Claude/pi`) and ends right after the agent's name, a session trailer (`Claude-Session:`,
  `Omicron-Session:`), a session or harness link alone on its line, an `AI: …` line, the ticked
  "An AI assistant did part of this work" box, or a `…-by:` trailer (`Co-Authored-By`,
  `Signed-off-by`, `Assisted-by`, `Reviewed-by` …) whose identity is an agent's. A sentence that
  mentions a product ("the X-Omicron-Priority header", "written with Omicron's tokenizer in mind")
  is not one. HTML comments are ignored.
- `fmt.check_author(name, email)`: an agent or operator identity (`Claude`, `claude <claude@…>`,
  `Claude (operator S2946)`, `Claude (S3576)`, `Techmirion operator (Claude, via Marios)`,
  `FORTHought operator`, `Marios (operator)`, `fable-s767`, `Codex`, `Giannis / Ypsilon`, anything
  `@anthropic.com`, Copilot, Cursor and other AI bot accounts). Allowed: people, and the ordinary
  bots `dependabot[bot]`, `github-actions[bot]`, `techmirion-automation[bot]`, `Techmirion release`,
  `Launchpad Acceptance` (and any other `…[bot]` with no AI word in its name).
- `fmt.check_branch_agent(name)`: a branch that starts with an agent's or a session's name
  (`claude/…`, `codex/…`, `copilot/…`, `s2528/…`).
- `fmt.strip_attribution(text)`: the text without its agent lines; idempotent.

Where it is enforced:

| Where | What it refuses |
|---|---|
| `commit-msg` hook | agent lines and `Co-Authored-By:` in the message; the author and committer git resolves (`user.name`/`user.email`, `--author`, `GIT_AUTHOR_*`, `GIT_COMMITTER_*`); a commit on an agent-named branch |
| `checks` (`tm.py check-trailers`, blocking) | agent lines and trailers in every new commit, agent or operator authors, committers and taggers (annotated tags on the new commits), agent lines in the PR title and body (only a warning where `pr-text` does it), an agent-named head branch, a PR opened by an agent's account |
| `pr-text` (`tm.py check-pr-text`, blocking) | agent lines in the PR title and body, again after every edit |
| `tm.py doctor` | the same as `checks`, before the push (codes C3, C6, A2, A3, B3), and the identity the clone is set to commit as |
| `sanitize` workflow | after the fact, for text GitHub lets anyone post (PR and issue bodies, comments, reviews, review comments, release notes): it removes the agent lines through the API |
| `.claude/settings.json` + `.claude/hooks/no-agent-attribution.py` | in Claude Code, before the command runs: `git commit`/`tag`/`merge`/`notes`, `gh pr create|edit|comment|review|merge`, `gh issue create|edit|comment`, `gh release create|edit` and `gh api` whose text carries an attribution line (arguments, `-F`/`--body-file`/`--notes-file`/`--input` files), an agent identity (`--author`, `-c user.name=`, `GIT_AUTHOR_*=`, `git config user.name`) or an agent-named branch. The settings also turn Claude Code's own attribution off (`"attribution": {"commit": "", "pr": "", "sessionUrl": false}`, `"includeCoAuthoredBy": false`); a cloud session reads only the repo's own settings file, which is why it is in the repo |

`sanitize` and loops: it reads the text as it is now from the API (not the event's copy), edits
only when `strip_attribution` removed a line, and that removal is idempotent, so the `edited` event
of its own edit finds nothing and writes nothing. The edit is made with the job's `GITHUB_TOKEN`,
for which GitHub starts no new workflow run, and events sent by `github-actions[bot]` are skipped
(in the job's `if:` and again in the script). Permissions: `issues: write` and `pull-requests:
write` for text, `contents: write` only in the release-notes job (GitHub has nothing narrower for
editing a release); no third-party action, and the PR's code is never checked out. A PR from a
fork, or a review the token may not edit, is left as it is with a warning. Issue, comment, review
and release events run only once `sanitize.yml` is on the default branch.

Locally: `python3 scripts/tm.py strip-attribution body.md` prints the text without its agent lines
(exit 1 when it removed one), for a PR body before `gh pr create --body-file`.

## Doctor: check and fix before you push

`tm.py doctor` looks at a clone the way the checks will: the branch name, the
commits that are not on `dev` yet (format, `(#N)`, `Co-Authored-By:`, lines
that name the agent, `Fixes` in commits, an agent as author or committer), the identity
the clone commits as, a branch named for an agent, staged or committed secrets and
generated files, the hooks, and the open PR (title, body, base). It never
blocks: the exit code is 0 unless `--strict`.

```sh
python3 scripts/tm.py doctor /path/to/clone            # report
python3 scripts/tm.py doctor /path/to/clone --fix      # and fix the safe things
python3 scripts/tm.py doctor /path/to/clone --fix-pr   # and the PR title and base on GitHub
python3 scripts/tm.py doctor --json                    # for agents
```

`--fix` only ever: rewords commits that are **not on any remote** (drops
`Co-Authored-By:`, lines that name the agent and `Fixes #N` body lines, adds `(#N)` from
the branch; trees, authors and dates unchanged; it prints the old tip for undo),
renames a branch that is not on any remote when lowercasing makes it valid, and
unstages secret-like or generated files (never deletes them). Everything else it
reports with the command to run. Pushed history is never rewritten.

The profile follows `origin`: **flow** (a Techmirion repo whose `checks.yml`
calls this repo), **team** (a Techmirion repo off the flow: format findings are
notes), **live** (a `/shared/hub` repo: `#N` is a hub task and `closes #N` is
allowed, no PRs), **other** (only secrets, generated files and trailers).

`doctor.py` needs only `fmt.py`, so the team skill `techmirion-standards`
(`/shared/skills`) carries a copy: that is how every agent on the boxes runs it.

## Hooks

Plain git hooks, no network (what to use until the remote exists):

```sh
sh scripts/install-gitleaks.sh            # once per machine, into ~/.local/bin
sh scripts/install-hooks.sh /path/to/clone
```

Hooks refuse a bad commit message by default. `git config techmirion.hooks warn`
in a clone turns that into a warning: the commit is kept, and `tm.py doctor
--fix` cleans it up before the push. The gitleaks hook still refuses a secret,
and CI still fails on `Co-Authored-By:`, on a line that names the agent and on an agent identity.

Or through pre-commit, once this repo is on GitHub (`templates/.pre-commit-config.yaml`):

```sh
pip install pre-commit
pre-commit install --hook-type pre-commit --hook-type prepare-commit-msg --hook-type commit-msg
```

Uninstall the plain hooks first (`sh scripts/install-hooks.sh --uninstall .`),
or pre-commit keeps them as `.legacy` hooks and runs both. The pre-commit `rev`
is a full version (`v1.0.0`): pre-commit never updates a moving tag such as `v1`.

The hooks add `(#N)` on a `type/N-topic` branch, refuse a subject that does not
match the format, refuse `Fixes #N` in a commit (the release closes issues),
refuse attribution (a line naming the agent, an agent or operator as author or committer,
a branch named for an agent), and refuse a commit with a secret in it, or when gitleaks is missing.

## repo-init

```sh
python3 scripts/tm.py repo-init --repo Techmirion/<repo> --clone /path/to/clone --owner <handle>        # dry run
python3 scripts/tm.py repo-init --repo Techmirion/<repo> --clone /path/to/clone --owner <handle> --apply
```

Applies section 13 with `gh api`: merge-commit-only, head-branch auto-delete off,
issues on, wiki and projects off, a `dev` branch, Dependabot alerts on and its
security PRs off, the labels, branch protection and secret scanning for public
repos, the three Apps, the files from `templates/`, and the hooks. Without
`--apply` it prints the commands and changes nothing.

Existing files are kept. A repo without a licence gets `LICENSE`: proprietary when
private, MIT when public (`--visibility`); a repo with its own (`LICENSE.md`,
`LICENSE-MIT`, `COPYING`) keeps it. `.env.example` is a stub that lists no names:
fill it in, or delete it if the repo reads no environment variables. `AGENTS.md` gets the repo's name as its title; it is
skipped when the repo already has a `CLAUDE.md`, because pi reads `AGENTS.md`
first and an empty stub would hide the real notes: move them into `AGENTS.md`
and leave `@AGENTS.md` in `CLAUDE.md`.

The repo also gets `.claude/settings.json` and `.claude/hooks/no-agent-attribution.py` (kept
if it has its own settings: merge the `attribution`, `includeCoAuthoredBy` and `hooks` keys in by
hand), and `.claude/hooks/tmflow/fmt.py`, a copy of `scripts/tmflow/fmt.py` that the hook checks
with. The two copies are written again on every run, so a new `repo-init --apply` brings the
current rules. The `.gitignore` block keeps the rest of `.claude/` ignored.

Labels alone: `python3 scripts/tm.py labels --repo Techmirion/<repo>` (dry run), `--apply`, `--prune`.

## Versions

Callers use `@v1`, a moving major tag: the one tag that moves (git.md 12). A
change here is a PR into `dev`, released like any other repo; this repo's own
release workflow also moves `v1` (`move-major-tag: true`). Every third-party
action is pinned to a full commit SHA with its version in a comment.

## Developing

```sh
pip install -r requirements-dev.txt
python3 -m pytest -q
sh scripts/lint.sh        # actionlint, yamllint, shellcheck, python compile
```
