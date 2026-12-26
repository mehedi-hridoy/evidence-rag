# ADR-0022: Branching and Promotion with dev, qa and main

- **Status:** Accepted
- **Date:** 2026-12-02

## Context

Until now every pull request merged straight into `main`, and nothing protected `main`. The project now has an agent team that branches, commits and merges (see `.claude/agents/`), and v1 ends with a public deployment (PRD §13, phase 8). The project needs a defined path from a change to production, with a separate QA stage and a protected production branch.

ADR-0021 requires every pull request to say `Closes #N`. GitHub closes the issue only when the pull request merges into the default branch.

## Options considered

- **Trunk-based with environments:** one protected `main`, plus short-lived feature branches. A merge to `main` deploys to QA, and a version tag deploys to production. The fewest branches, no drift, and QA tests exactly what ships. However, the environments are invisible in the branch list, and the gates live in deploy configuration.
- **main + prod:** `main` is integration and QA, and a `prod` branch is promoted from `main`. A middle ground with one promotion step.
- **dev → qa → main (environment branches):** features merge into `dev`, `dev` is promoted to `qa`, and `qa` is promoted to `main`, which is production. Each environment is a visible branch with its own protection, and the release path is easy to see. It costs two promotions per release and needs discipline to keep the branches from drifting apart.

## Decision

Use **dev → qa → main**.

| Branch | Role | Accepts PRs from | Merge method |
|---|---|---|---|
| `dev` (default) | Integration. Every feature lands here first | `feat/*`, `fix/*`, `docs/*`, `chore/*`, `test/*`, `ci/*`, `refactor/*`; `main` (back-merge) | Squash for work branches; merge commit for back-merges |
| `qa` | Release candidate, verified by qa-engineer | `dev` only, or `main` for a back-merge | Merge commit |
| `main` | Production. Every commit is a release | `qa` only, or `hotfix/*` | Merge commit |

Rules:

1. All three branches are protected by rulesets: changes only through a pull request, CI (`checks`) must pass, and no force pushes or deletion.
2. A `promotion-guard` CI job fails any pull request into `qa` or `main` whose source branch is not allowed by the table.
3. **Promotions are never squashed.** A squash creates new commits, so `dev`, `qa` and `main` would stop sharing history and every later promotion would conflict.
4. `dev` is the default branch, so feature PRs target it and `Closes #N` still closes issues.
5. **Release:** PR `dev → qa`, qa-engineer verifies the phase's gate or test plan on `qa`, then PR `qa → main` and tag `vX.Y.Z` on `main`. Promotion to `main` needs the user's explicit go-ahead, and agents never promote on their own.
6. **Hotfix:** branch `hotfix/<issue>-<name>` from `main`, PR it into `main`, then back-merge `main → qa → dev` the same day.
7. Until deployment exists (phase 8), the `qa` and `main` stages are verified by CI and the qa-engineer gate check. From phase 8, `qa` deploys to a staging environment and `main` deploys to production, through GitHub Environments.

## Consequences (trade-offs accepted)

- Every environment is visible as a branch with its own protection, and production (`main`) can only change through a reviewed promotion or a hotfix.
- Each release takes two promotion PRs, which adds ceremony for a solo developer.
- Hotfixes need back-merges. A forgotten back-merge makes the branches drift, and the next promotion conflicts.
- Branch protection cannot require an approving review, because a solo author cannot approve their own PR. The quality gate is CI plus the tech-lead's `lead-approved` label.

## Revisit if

- Promotions regularly conflict or back-merges are forgotten: move to trunk-based with environments.
- Releases happen several times a day, so two promotion PRs per release become the bottleneck.
- Other contributors join and need required human reviews.
