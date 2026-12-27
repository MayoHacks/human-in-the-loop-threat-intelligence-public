# Which checks run when (GitHub Actions)

GitHub Actions minutes are limited, so each workflow does its slow work only where it can tell us something. Nothing here
removes a check: what a pull request changes decides which ones do the work.

`main` requires the checks `lint-typecheck-test` (`backend-ci`) and `frontend` (`frontend-ci`). A required check that never
starts leaves a pull request blocked for good, so **both workflows start on every pull request**. Their first step looks at
the changed files and skips the rest when none of them matter; the check then passes after a few seconds (GitHub bills at
least one minute for it).

| A pull request that changes | Does the work | Roughly |
|---|---|---|
| backend code, tests, scripts, or workflow or config files | `backend-ci` (ruff, mypy, the whole pytest suite) | 10 to 13 minutes |
| `frontend/**` | `frontend-ci` (lint, type-check, tests, build, `npm audit`) and `repo-guards` | 2 to 3 minutes each |
| only `docs/**` or Markdown | `repo-guards` | 2 to 3 minutes |
| both backend and frontend | all of the above | |

- **`repo-guards`** is the small set of backend tests that read documentation, the README or frontend files: everything in
  `backend/tests/security` (the real-data scan, the data-notice text, theming boundaries, the evaluation-artifact rule), the
  data-notice copy check, and the real-evaluation disclosure check. It is what keeps a docs-only or frontend-only pull request
  from slipping a real-looking address or a changed notice past CI.
- **A newer push to the same pull request cancels the older run.**
- **Nothing runs again on a merge to `main`.** The pull request already ran on the same code, so before merging, run the local
  checks if the branch is behind `main`. `workflow_dispatch` (the "Run workflow" button) runs `backend-ci`, `frontend-ci` or
  `repo-guards` on demand.
- **`frontend-ci` also runs once a week** (Monday), so the dependency audit notices a new advisory even when nobody touches the
  frontend.
- **Reading a pull request's checks:** `lint-typecheck-test` and `frontend` always appear. A quick pass with its steps marked
  skipped means nothing it watches changed. Do not add `paths` or `paths-ignore` to either workflow: that brings back the
  blocked pull requests. A run started by hand with "Run workflow" does not count toward a pull request.
  `repo-guards` is not required, and shows only when it runs.
- **Dependency updates** (`.github/dependabot.yml`) arrive weekly, grouped, and limited to two open pull requests per ecosystem,
  so a flood of one-package pull requests no longer spends minutes. Each one is still read and merged by a person.
