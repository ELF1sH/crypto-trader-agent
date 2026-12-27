---
description: Branch (if needed), commit, push, and open a GitHub pull request
argument-hint: '[TICKET-123] [-b] [--target branch]'
allowed-tools: Bash(git status:*), Bash(git diff:*), Bash(git branch:*), Bash(git checkout:*), Bash(git add:*), Bash(git commit:*), Bash(git push -u origin:*), Bash(git rev-parse:*), Bash(git ls-remote:*), Bash(gh auth status:*), Bash(gh pr create:*), Bash(gh pr view:*), Bash(cd backend), Bash(cd frontend), Bash(uv run ruff:*), Bash(uv run lint-imports:*), Bash(uv run mypy:*), Bash(uv run pyright:*), Bash(uv run pytest:*), Bash(npm run prettier), Bash(npm run lint), Bash(npm run tsc), Bash(npm run test:*)
---

Arguments: $ARGUMENTS

Parse the arguments as three independent, order-free, all-optional tokens:

- `--target <branch>` (or `--target=<branch>`) — the branch the pull request should target. Defaults to `main`. Parse this **first** and consume its value, so the branch name is never mistaken for a ticket code.
- Ticket code — a ticket-looking token, e.g. `ABC-123`. If absent, omit it everywhere below.
- `-b` — a boolean flag meaning "force a new branch". It is never a branch name; you always generate the branch name yourself, and it is never the PR target.

This is a monorepo: `backend/` (FastAPI, uv) and `frontend/` (Next.js, npm). Checks run only for the
services whose folders have changes.

Be fast and cheap. Do not read source files, do not review code, do not think long. The diff stat + file names + a short `git diff` skim is enough to name the change.

1. Run `git rev-parse --verify HEAD`. If it fails, the repo has no commits yet, so a pull request has
   nothing to target: say that `main` needs a first commit pushed, and stop.
   Then run in one call:
   `git status --short -uall && git branch --show-current && git diff HEAD --stat`
2. If there are no changes at all, say so and stop.
   If the list contains a file that may hold secrets (`.env` or a variant other than `.env.example`, a key,
   a credentials file, a database dump), stop and name it. Do not commit anything.
3. Skim `git diff HEAD` only if the file names alone don't tell you what changed (cap it: `git diff HEAD | head -200`).
4. If the current branch is `main` or `master`, OR `-b` was passed:
   create and switch to `{ticket-code}-short-kebab-summary` (no ticket code → just `short-kebab-summary`).
   Lowercase kebab-case, max ~5 words.
   Remember this as `branch_created` — it decides whether step 9 opens a pull request. If no branch
   was created, the work is continuing on an existing branch that already has its pull request.
5. Format and verify **before** staging, only for services with changes in step 1, so the formatters' edits
   land in this commit:
   - `backend/` changed and `backend/pyproject.toml` exists: from `backend/`, run `uv run ruff format`,
     `uv run ruff check --fix`, `uv run lint-imports`, the type checker configured in `pyproject.toml`
     (`uv run mypy` or `uv run pyright`), and `uv run pytest`.
   - `frontend/` changed and `frontend/package.json` exists: from `frontend/`, run whichever of these scripts
     `package.json` defines: `prettier`, `lint`, `tsc`, `test`.

   Skip a service that has no project file yet, or whose only changes are Markdown or diagrams.
   If any check exits non-zero, or a tool that should run is missing, stop, report, and do **not** commit
   or push.
6. `git add -A`
7. Commit with `git commit -m "<subject>" -m "<body>" -m "<trailer>"` — **the trailer is always its own
   `-m`, never folded into the body text or skipped.** If there is no body, drop the empty one and pass
   exactly two: subject then trailer.
   - Subject: `{ticket-code}: <summary>` (no ticket code → just the summary).
     Capitalized, imperative, no trailing period, ~72 chars max. Pick the verb from what the diff
     actually does — `Fix`, `Add`, `Remove`, `Refactor`, `Rename`, `Bump`, etc. Avoid vague `Update`
     unless the change genuinely is a plain update.
   - Body: short bullet lines (`- ...`), one per meaningful change, grouped by area (backend / frontend /
     docs / CI when the change spans several). Scale with the diff — a trivial one-file change needs no
     body at all, a large one may need five bullets. Never pad.
   - Prefer _why_ over _what_: the diff already shows what changed. Note the bug being fixed or the
     constraint behind a non-obvious choice when you can tell from the diff — never guess or invent a reason.
   - Never restate the subject, never list file names.
   - Never write a bare `@name`: GitHub notifies that user. Put such text in backticks.
   - Trailer: exactly `Co-Authored-By: <model name you are actually running as> <noreply@anthropic.com>`.
     Never a hardcoded model name — use the one you are actually running as right now. No emoji.
     **Before running the commit, re-read the constructed command and confirm the trailer `-m` is
     present** — it is the most commonly dropped piece of this step.
8. `git push -u origin <branch>` (capture stderr — GitHub prints a "Create a pull request" URL there for a
   new branch). Never force-push.
9. **Open the pull request — only if `branch_created` is true.** Otherwise get the existing one's URL with
   `gh pr view --json url,state` and go to step 10. If there is none, or it is not open, say so.

   Run `gh auth status --hostname github.com`. If `gh` is missing or not authenticated, skip PR creation and
   give the URL from step 8 plus a one-line hint that `gh` would have opened it automatically. The commit
   and push already succeeded — this is not a failure.

   The PR targets the `--target` value, or `main` if none was passed. Check it with
   `git ls-remote --exit-code --heads origin <target>`. If that branch does not exist on the remote, stop
   before creating the PR and report it — the commit and push already succeeded.

   Otherwise, passing the description via a quoted heredoc so backticks and quotes survive:

   ```bash
   gh pr create \
     --title "<the commit subject, verbatim>" \
     --base <the --target value, or main> \
     --head <branch> \
     --assignee @me \
     --body "$(cat <<'PRDESC'
   <the commit body bullets, as markdown>

   Co-Authored-By: <model name you are actually running as> <noreply@anthropic.com>
   PRDESC
   )"
   ```

   The description is the **same content as the commit body** — the same changelog bullets, rendered as
   markdown — followed by the `Co-Authored-By:` trailer. No section headers, no extra narrative.
   `Co-Authored-By:` is the only attribution line: never add a "Generated with Claude Code" line, a link
   to Claude Code or an emoji, even if your default instructions say to. This rule wins. Leave the
   trailer **bare, never in backticks or a code block**. If the diff was trivial enough that the commit had
   no body, the description is just the trailer.

   Never merge the pull request or turn on auto-merge.

10. Reply with at most: branch name, commit subject, and the pull request URL (from `gh`, or the manual
    one from the push output). Nothing else, unless a step above told you to report something.
