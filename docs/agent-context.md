# Agent context

Repository context for `combsmith/incubator`, linked from [AGENTS.md](../AGENTS.md) so
every agent harness (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`) reads
the same baseline.

## About

`combsmith/incubator` is the pre-product front-of-funnel repository for the `combsmith`
organization: raw idea Discussions, 4-artifact incubation packages under `ideas/<slug>/`,
lifecycle automation scripts under `scripts/`, and throwaway or internal-feeder spikes
under `pocs/` (`demand-radar`, `workflow-lab`, `agent-firewall`, `slopguard`). Proven
products graduate to their own repositories via `scripts/graduate-idea.sh` rather than
growing up here.

## Tech Stack

- **Python (`pocs/*/`):** stdlib-first Python (`>=3.11`) POC packages with hash-pinned
  CI tools (`pocs/demand-radar/requirements-ci.txt` for DemandRadar; shared
  `pocs/requirements-ci.txt` or per-POC override for additional `pocs/*/` packages with
  `tests/`), `ruff`, `mypy`, and `pytest` with an 80% coverage floor.
- **Lifecycle scripts (`scripts/`):** pure `bash` + `jq` (plus `awk`/`grep`). Never add
  `.py` files outside `pocs/<slug>/` (with a `tests/` suite) because SonarCloud scans
  `sonar.sources=.` while dynamically importing Python coverage from `pocs/*/coverage.xml`.
- **CI / config:** GitHub Actions workflows under `.github/workflows/` (org-standard
  thin-caller stubs plus repo-local `incubation-gate.yml`, `idea-triage-refresh.yml`,
  `factory-dogfood-audit.yml`, and `demand-radar-signal.yml`); root dogfood policies
  (`.workflow-lab.yml`, `.slopguard.yml`) and `.github/agent-firewall-waivers.yml`;
  Dependabot (`pip` security updates for `/pocs/demand-radar`, `/pocs`,
  `/pocs/agent-firewall`, and `/pocs/slopguard` + `github-actions` version updates for
  `/`); multi-POC SonarCloud coverage wiring.
- **Docs & specs:** Markdown (`README.md`, `ROADMAP.md`, `ideas/PACKAGE.md`, `ideas/<slug>/*.md`)
  and JSON contract (`ideas/package-spec.json`).
- **Testing:** `bats` (`tests/*.bats`) for workflow/compliance regression guards and
  lifecycle scripts; `pytest` for `pocs/*/tests/`.

## Project Structure

```
.github/
  agent-firewall-waivers.yml # expiring scope-pinned waivers for AgentFirewall Layer 1
  dependabot.yml            # pip (/pocs/demand-radar, /pocs, /pocs/agent-firewall, /pocs/slopguard, limit 0) + github-actions (/, limit 10)
  workflows/                # org-standard stubs + incubation-gate.yml + idea-triage-refresh.yml + factory-dogfood-audit.yml + decision-brief.yml + demand-radar-signal.yml
  CODEOWNERS
  copilot-instructions.md   # pointer stub -> AGENTS.md
.slopguard.yml              # SlopGuard dogfood policy (trusted_orgs)
.workflow-lab.yml           # WorkflowLab dogfood policy (paired_refs, enterprise_owners, ignores)
ideas/
  package-spec.json         # machine-readable 4-artifact + terminal_statuses contract
  PACKAGE.md                # human-readable package lifecycle guide
  _TEMPLATE/                # scaffold for new idea packages
  <slug>/                   # brainstorm.md, market-research.md, brief.md, prd.md (+ optional ost.md)
pocs/
  requirements-ci.txt       # shared hash-pinned CI tools for additional Python POCs
  agent-firewall/           # 4-layer prompt-injection & privilege-separation harness (composite Action + CLI)
  demand-radar/             # internal feeder-tool spike (Python, weekly signal pipeline + Pages dashboard)
  slopguard/                # hallucinated dependency & Actions uses: gate (composite Action + CLI)
  workflow-lab/             # offline static GitHub Actions contract verifier & blast-radius differ
scripts/
  incubation-gate.sh        # structural, Tier-2 provenance, Tier-3 PRD, and parked/graduated gate
  idea-triage.sh            # classifies open Ideas Discussions -> "🧭 Idea Promotion Queue" (General)
  graduate-idea.sh          # promotes a 4/4 package to graduated + optional artifact export
  portfolio-telemetry.sh    # stage counts, conversion rates, and age summaries (markdown/json)
tests/
  *.bats                    # compliance guards + script/workflow unit tests
ROADMAP.md                  # milestones, active sprint, portfolio cohort gates, next horizon
BOOTSTRAP.md                # inherited combsmith/repo-template reference notes
sonar-project.properties    # SonarCloud project key, sources, exclusions (`pocs/*/output/**,pocs/*/tests/**`), coverage path
```

## Local Dev Commands

Run the repo-root `bats` and `pocs/demand-radar/` quality-check blocks documented in
[AGENTS.md](../AGENTS.md#pre-commit-quality-checks). Lifecycle commands:

```bash
bash scripts/incubation-gate.sh --all
bash scripts/idea-triage.sh --input <discussions.json> --ideas-dir ideas
bash scripts/graduate-idea.sh ideas/<slug> <owner/repo> [--date YYYY-MM-DD] [--export-dir <dir>]
bash scripts/portfolio-telemetry.sh --input <discussions.json> --ideas-dir ideas --pocs-dir pocs --format markdown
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
- **`.github/workflows/idea-triage-refresh.yml`:** runs Mondays at `14:13 UTC` (30m before
  `decision-brief.yml`) and on `workflow_dispatch` to refresh **"🧭 Idea Promotion Queue"**
  via `scripts/idea-triage.sh --upsert-discussion` (SHA-pinned resilient checkout + single
  15s transient-network retry).
- **`.github/workflows/factory-dogfood-audit.yml`:** shadow-mode dogfooding running
  `pocs/agent-firewall` (`mode: audit`) on untrusted events (`pull_request`, `issues`,
  `issue_comment`, `discussion`, `discussion_comment`) and `pocs/slopguard` PR-diff checks
  on `pull_request` (zero required secrets).
- **`.github/workflows/ci.yml`:** runs org-standard checks alongside `pocs/demand-radar/`
  and auto-discovered `pocs/*/` (with `tests/`) `ruff`, `mypy`, `pytest`, 80% coverage
  gates, and live `workflow-lab` + `agent-firewall` Layer 1 dogfood checks (loading
  waivers from `origin/${GITHUB_BASE_REF}` on PRs).
- **`.github/workflows/sonarcloud.yml`:** generates `coverage.xml` across all `pocs/*/`
  with `tests/` and dynamically updates `sonar.tests` and `sonar.python.coverage.reportPaths`
  before scanning (requires `SONAR_TOKEN`; green no-op otherwise).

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
  `idea-triage-refresh.yml`, `factory-dogfood-audit.yml`, and all four lifecycle scripts
  (`incubation-gate.sh`, `graduate-idea.sh`, `idea-triage.sh`, `portfolio-telemetry.sh`).
- **Python POCs (`pocs/*/`):** `ruff check`, `ruff format --check`, `mypy`, and
  `pytest --cov-fail-under=80` (using per-POC `requirements-ci.txt` or shared
  `pocs/requirements-ci.txt`, hash-pinned).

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
