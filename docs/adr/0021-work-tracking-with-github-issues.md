# ADR-0021: Work Tracking with GitHub Issues and Projects

- **Status:** Accepted
- **Date:** 2026-11-26

## Context

EvidenceRAG needs one place to plan and track work: the eight roadmap phases (PRD section 13), the requirements in each phase, and the pull requests that deliver them.

The project is built by one developer and is public, so the plan and its progress should be visible to anyone who reads the repository. No issues existed yet when this decision was made, so neither option involves moving tickets.

## Options considered

- **Jira (personal free site):** Mature epics, roadmaps and reports, and experience with a tool many employers use. However, the board is private to the account, linking to code needs the GitHub for Jira app and issue keys in branch names, and sprints and estimates add ceremony that a team of one does not need.
- **GitHub Issues + GitHub Projects:** Issues, pull requests and code live in one place. A pull request that says `Closes #N` closes its issue and moves the card automatically. Sub-issues give an epic-style hierarchy, and a public Project board shows progress to anyone. Planning and reporting features are lighter than Jira's.
- **Both:** Rejected outright. Two trackers duplicate tickets, and one goes stale.

## Decision

Use GitHub Issues with a single public GitHub Project board.

- **Epics:** one parent issue per roadmap phase, labelled `epic`. Each one includes the phase's gate and its "Know" topics.
- **Work items:** issues created as sub-issues of their phase epic, with acceptance criteria. Requirement IDs from the PRD (for example `ING-3`) go in the title.
- **Board:** a Kanban board with the columns Todo, In Progress and Done. There are no sprints or estimates.
- **Linking:** every pull request references its issue with `Closes #N`, and branch names include the issue number, for example `feat/12-markdown-parser`.
- **Documentation:** the PRD, ADRs and experiment logs stay in the repository, not in the tracker, so they are versioned with the code.

## Consequences (trade-offs accepted)

- Planning and progress are public and sit next to the code that delivers them.
- No external tool, account or integration to maintain.
- Less reporting than Jira: there are no burndown or velocity charts. A solo project does not need them.
- This project gives no hands-on Jira experience.

## Revisit if

- Other contributors join and need sprint planning or workflow rules that GitHub Projects cannot express.
- A target employer specifically requires demonstrated Jira use.
