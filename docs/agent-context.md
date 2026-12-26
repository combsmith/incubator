# Agent context

Repository context for `combsmith/incubator`, linked from [AGENTS.md](../AGENTS.md) so
every agent harness (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`) reads
the same baseline.

## About

`combsmith/incubator` is the pre-product front-of-funnel repository for the `combsmith`
organization: raw idea Discussions, 4-artifact incubation packages under `ideas/<slug>/`,
lifecycle automation scripts under `scripts/`, and throwaway or internal-feeder spikes
under `pocs/` (currently `pocs/demand-radar/`). Proven products graduate to their own
repositories via `scripts/graduate-idea.sh` rather than growing up here.

## Tech Stack

- **Python (`pocs/demand-radar/`):** stdlib-first Python (`>=3.11`) package with hash-pinned
  CI tools (`requirements-ci.txt`), `ruff`, `mypy`, and `pytest` with an 80% coverage floor.
- **Lifecycle scripts (`scripts/`):** pure `bash` + `jq` (plus `awk`/`grep`). Never add
  `.py` files outside `pocs/demand-radar/` because SonarCloud scans `sonar.sources=.` while
  importing Python coverage solely from `pocs/demand-radar/coverage.xml`.
- **CI / config:** GitHub Actions workflows under `.github/workflows/` (org-standard
  thin-caller stubs plus repo-local `incubation-gate.yml` and `demand-radar-signal.yml`);
  Dependabot (`pip` security updates for `/pocs/demand-radar` + `github-actions` version
  updates for `/`); SonarCloud.
- **Docs & specs:** Markdown (`README.md`, `ROADMAP.md`, `ideas/PACKAGE.md`, `ideas/<slug>/*.md`)
  and JSON contract (`ideas/package-spec.json`).
- **Testing:** `bats` (`tests/*.bats`) for workflow/compliance regression guards and
  lifecycle scripts; `pytest` for `pocs/demand-radar/tests/`.

## Project Structure

```
.github/
  dependabot.yml            # pip (/pocs/demand-radar, limit 0) + github-actions (/, limit 10)
  workflows/                # org-standard stubs + incubation-gate.yml + decision-brief.yml + demand-radar-signal.yml
  CODEOWNERS
  copilot-instructions.md   # pointer stub -> AGENTS.md
ideas/
  package-spec.json         # machine-readable 4-artifact + terminal_statuses contract
  PACKAGE.md                # human-readable package lifecycle guide
  _TEMPLATE/                # scaffold for new idea packages
  <slug>/                   # brainstorm.md, market-research.md, brief.md, prd.md (+ optional ost.md)
pocs/
  demand-radar/             # internal feeder-tool spike (Python, weekly signal pipeline + Pages dashboard)
scripts/
  incubation-gate.sh        # structural, Tier-2 provenance, and parked/graduated gate
  idea-triage.sh            # classifies open Ideas Discussions -> "🧭 Idea Promotion Queue" (General)
  graduate-idea.sh          # promotes a 4/4 package to graduated + optional artifact export
tests/
  *.bats                    # compliance guards + script unit tests (incubation-gate, graduate-idea, idea-triage)
ROADMAP.md                  # milestones, active sprint, portfolio cohort gates, next horizon
BOOTSTRAP.md                # inherited combsmith/repo-template reference notes
sonar-project.properties    # SonarCloud project key, sources, exclusions, and Python coverage path
```

## Local Dev Commands

Run the repo-root `bats` and `pocs/demand-radar/` quality-check blocks documented in
[AGENTS.md](../AGENTS.md#pre-commit-quality-checks). Lifecycle commands:

```bash
bash scripts/incubation-gate.sh --all
bash scripts/idea-triage.sh --input <discussions.json> --ideas-dir ideas
bash scripts/graduate-idea.sh ideas/<slug> <owner/repo> [--date YYYY-MM-DD] [--export-dir <dir>]
```

## Key Workflows

- **`.github/workflows/incubation-gate.yml`:** runs on every PR (no `paths:` filter so the
  check always reports) and executes `scripts/incubation-gate.sh` against touched
  `ideas/<slug>/` packages, upserting a single checklist comment.
- **`.github/workflows/decision-brief.yml`:** thin caller stub pinned to
  `decision-brief/v1-stable`; sweeps the `"Ripe"` table in `"🧭 Idea Promotion Queue"`
  weekly (Mondays 14:43 UTC) or drafts a brief on `needs-brief` label.
- **`.github/workflows/demand-radar-signal.yml`:** weekly DemandRadar pipeline run and
  GitHub Pages dashboard staging/deployment.
- **`.github/workflows/ci.yml`:** runs org-standard checks alongside the DemandRadar
  `ruff`, `mypy`, `pytest`, and 80% coverage gate.

## Required Environment Variables

No application secrets are needed for local `bats`, `incubation-gate.sh`, or offline
`idea-triage.sh --input` runs. In CI (or live `gh` runs):

- `SONAR_TOKEN`: SonarCloud analysis token (org-wide). Never commit a real token.
- `GITHUB_TOKEN`: provided automatically by GitHub Actions; used by `gh` automation.
- `CLAUDE_CODE_OAUTH_TOKEN`: required by `dev-lead.yml` (org/repo secret).
- `APP_ID` / `APP_PRIVATE_KEY`: GitHub App credentials for `dependabot-automerge.yml`.
- `GH_PAT_WORKFLOWS`: required by `pr-review-mention.yml` / caller dispatch flows.

## Testing Framework

- **Shell & compliance guards:** `bats tests/*.bats` validates workflow YAML syntax,
  agent-pointer conformance, org-wide `SECURITY.md` inheritance, Dependabot/CI policies,
  and all three lifecycle scripts (`incubation-gate.sh`, `graduate-idea.sh`, `idea-triage.sh`).
- **Python POC (`pocs/demand-radar/`):** `ruff check`, `ruff format --check`, `mypy`, and
  `pytest --cov-fail-under=80` (with `requirements-ci.txt` hash-pinned).

## Repo-Specific Overrides

- **Edit org standards, not synced stubs.** Synced workflow stubs and pointer files are
  generated from `combsmith/.github` (`standards/`). Repo-specific governance lives in
  `scripts/`, `ideas/package-spec.json`, `ideas/PACKAGE.md`, and `docs/agent-context.md`.
- **Keep `required_artifacts` intact.** `tests/incubation-gate.bats` pins
  `["brainstorm.md","market-research.md","brief.md","prd.md"]` in `ideas/package-spec.json`.
- **No `SECURITY.md` locally.** Inherits `https://github.com/combsmith/.github/blob/main/SECURITY.md`.
- **Enforce HTTPS links and clean code.** Never embed clear-text HTTP URLs or inline Sonar suppression comments.

## Language Instruction Files

_No language-specific instruction files are deployed to `.github/instructions/` in this repo, so
the per-language links block is intentionally omitted per the Copilot Instructions Standard._
