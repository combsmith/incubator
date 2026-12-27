# Roadmap — `combsmith/incubator`

Pre-product incubation roadmap tracking completed foundations, active sprint work,
portfolio cohort gates, and next-horizon factory capabilities.

## Completed Milestones

- **DemandRadar spike, PRD completion & weekly pipeline** (`#44`, PR `#121`, PR `#245`, `pocs/demand-radar/`):
  stdlib-first Python multi-source demand-discovery engine (1,250 priority keywords,
  314 leaders scanned for review-text resentment), 4/4 incubation package
  (`ideas/demand-radar/`), PRD `FR-1`..`FR-7` completion with OSS v2 extractor and
  funnel hub (`#245`), and GitHub Pages staging with GA4 + SEO files (`#237`, `#238`).
- **SpendComb graduation** (`#229`, PR `#230` → [`combsmith/spendcomb`](https://github.com/combsmith/spendcomb)):
  completed 4/4 incubation package and graduated to its standalone product repository on
  `2026-12-24` (`ideas/spendcomb/brief.md`).
- **PhotoSpool / CloudAlbumSync graduation** (`#227`, PR `#228` → [`combsmith/cloudalbumsync`](https://github.com/combsmith/cloudalbumsync)):
  approved decision brief merged (`#228`), 4/4 package recorded `graduated` on `2026-12-24`
  (`ideas/photo-spool-icloud-nas-bridge/brief.md`), and stale `needs-brief` label cleared
  (`idea:approved`, `idea:graduated` retained).
- **LedgerComb graduation** (`#239`, PR `#240` → [`combsmith/ledgercomb`](https://github.com/combsmith/ledgercomb)):
  4/4 incubation package merged (`#240`), transitioned to `graduated` on `2026-12-26`
  (`ideas/ledgercomb/brief.md`), and Discussion labeled `idea:approved` + `idea:graduated`.
- **Three factory-native 4/4 incubation packages** (`idea:approved`):
  - **WorkflowLab** (`#98`, PR `#241`, `ideas/workflow-lab/`)
  - **SlopGuard** (`#96`, merges `#156`, PR `#242`, `ideas/slopguard/`)
  - **AgentFirewall** (`#115`, PR `#243`, `ideas/agent-firewall/`)
- **WorldChest 4/4 package** (`#5`, `ideas/worldchest/`): complete incubation package
  with `product_repo_scaffold: combsmith/worldchest`; evidence sprint queued before
  product build.
- **Agent-pointer, CI compliance & engine resilience baseline** (`#221`, `#223`, `#232`, `combsmith/.github-private#2993`):
  unified `AGENTS.md` pointers (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`),
  `bats` compliance guards, SonarCloud coverage wiring, `pyyaml==6.0.3` CI pin, and
  central API-key → OAuth fallback on workspace API usage limits (`.github-private#2993`).
- **Lifecycle governance & hygiene** (PR `#244`):
  - Switched `.github/dependabot.yml` from unused `npm` (`/`) to `pip` (`/pocs/demand-radar`,
    security-only limit `0`) while keeping `github-actions` (`/`, limit `10`).
  - Upgraded `scripts/incubation-gate.sh` + `ideas/package-spec.json` with `fm_field`,
    Tier-2 provenance checks on `market-research.md` and `brief.md`, and terminal states
    (`parked`, `graduated`).
  - Parked `ideas/content-twin` with explicit `parked_reason` and removed leftover
    template placeholders.
  - Added pure `bash` + `jq` lifecycle scripts: `scripts/graduate-idea.sh` and
    `scripts/idea-triage.sh` (with hermetic `bats` test suites).
  - Reconciled `README.md`, `ideas/README.md`, `ideas/PACKAGE.md`, `docs/agent-context.md`,
    and `BOOTSTRAP.md`.
- **Multi-POC CI/Sonar & Next-Horizon Factory Automation** (`feat/next-horizon-factory-and-reconciliation`):
  - Multi-POC Python CI & SonarCloud coverage support (`09687a6`): shared hash-pinned
    `pocs/requirements-ci.txt`, automatic `pocs/*/` discovery in `ci.yml` and
    `sonarcloud.yml`, and generalized `sonar-project.properties` exclusions.
  - Tier-3 BMAD PRD content-quality gate in `scripts/incubation-gate.sh` (enforced on
    `final` and `graduated` packages; skipped for `parked`): ≥3 unique `FR-<N>` IDs,
    priority markers, quantifiable `Metrics` / `Success Metrics` target, and
    `Non-Goals` / `Out of Scope`.
  - Portfolio lifecycle telemetry script (`scripts/portfolio-telemetry.sh` +
    `tests/portfolio-telemetry.bats`): offline/live stage counts, conversion rates, and
    discussion/graduation age summaries in Markdown or JSON.
  - Scheduled triage refresh workflow (`.github/workflows/idea-triage-refresh.yml`,
    Mondays `14:13 UTC`, 30m before `decision-brief.yml`'s `14:43 UTC` sweep).

## Active Sprint Deliverables

1. **Factory Next-Horizon & Portfolio Reconciliation** *(this branch)*: ship CloudAlbumSync
   and LedgerComb graduations, Tier-3 PRD gate, `portfolio-telemetry.sh`,
   `idea-triage-refresh.yml`, synced Discussion labels, and reconciled docs.
2. **Wave-2 POC Spikes** *(parallel branches)*: validate riskiest assumptions under
   `pocs/<slug>/` using the multi-POC CI/SonarCloud pipeline (`workflow-lab`,
   `slopguard`, `agent-firewall`).
3. **DemandRadar Closed-Loop Hardening** *(parallel lane)*: drive promoted Discussions
   through triage toward the graduation trigger (≥3 promoted Discussions surviving triage
   and ≥1 reaching a decision brief).
4. **WorldChest Evidence Sprint & Graduated Product Execution**: execute the WorldChest
   parent-interview/hallway-test sprint and iterate in standalone repos
   (`cloudalbumsync`, `spendcomb`, `ledgercomb`).

## Portfolio Cohort Gates

| Idea | Discussion | Package State | Next Gate / Milestone | Target Home |
|------|------------|---------------|-----------------------|-------------|
| **CloudAlbumSync** *(PhotoSpool)* | [#227](https://github.com/combsmith/incubator/discussions/227) | `4/4 — GRADUATED` (`2026-12-24`) | Ship & iterate in standalone repo | [`combsmith/cloudalbumsync`](https://github.com/combsmith/cloudalbumsync) |
| **SpendComb** | [#229](https://github.com/combsmith/incubator/discussions/229) | `4/4 — GRADUATED` (`2026-12-24`) | Pass POC container, cross-adapter parity, and real-ledger recall gates | [`combsmith/spendcomb`](https://github.com/combsmith/spendcomb) |
| **LedgerComb** | [#239](https://github.com/combsmith/incubator/discussions/239) | `4/4 — GRADUATED` (`2026-12-26`) | Deliver `v1.0` soak reliability, fixture coverage, and SpendComb CSV export | [`combsmith/ledgercomb`](https://github.com/combsmith/ledgercomb) |
| **WorldChest** *(BlockVault)* | [#5](https://github.com/combsmith/incubator/discussions/5) | `4/4 — COMPLETE` (`evidence_sprint: pending-execution`) | Complete 5 parent interviews, fake-door test, Shizuku hallway test, EULA/COPPA check | [`combsmith/worldchest`](https://github.com/combsmith/worldchest) |
| **DemandRadar** | [#44](https://github.com/combsmith/incubator/discussions/44) | `4/4 — COMPLETE` (`idea:approved`, internal feeder) | Track weekly pipeline + trigger graduation review once ≥3 promoted ideas survive triage & ≥1 reaches a brief | `pocs/demand-radar/` (until trigger) |
| **ContentTwin** | [#6](https://github.com/combsmith/incubator/discussions/6) | `PARKED` (`ICE 6/125`) | Re-open only after 5–10 small-org problem interviews & API cost spike | [`combsmith/ContentTwin`](https://github.com/combsmith/ContentTwin) |
| **SlopGuard** | [#96](https://github.com/combsmith/incubator/discussions/96) | `4/4 — COMPLETE` (`idea:approved`, merges `#156`) | Validate POC recall/false-positive gates under `pocs/slopguard/` | TBD on graduation |
| **WorkflowLab** | [#98](https://github.com/combsmith/incubator/discussions/98) | `4/4 — COMPLETE` (`idea:approved`) | Validate static contract verifier against fleet stubs under `pocs/workflow-lab/` | TBD on graduation |
| **AgentFirewall** | [#115](https://github.com/combsmith/incubator/discussions/115) | `4/4 — COMPLETE` (`idea:approved`) | Validate L1–L3 injection detection & fail-closed behavior under `pocs/agent-firewall/` | TBD on graduation |

## Next-Horizon Factory Capabilities

- **Headless analyst producers (`combsmith/bmad-bgreat-suite`):** automate brainstorm and
  market-research generation with built-in provenance validation, closing the gap between
  `idea-triage` and `bmad-prd`.
- **Automated PRD content-quality gate tier *(shipped)*:** Tier-3 BMAD PRD checks enforced
  in `scripts/incubation-gate.sh` (`final` and `graduated` packages).
- **Closed-loop DemandRadar → Queue → Package feed *(in progress)*:** persistence,
  corroboration normalization, and `recheck_by` decay shipped (`#245`); automated draft
  handoff into pre-populated `market-research.md` remains next horizon.
- **Scheduled triage refresh workflow *(shipped)*:** `.github/workflows/idea-triage-refresh.yml`
  runs Mondays `14:13 UTC` (30m before `decision-brief.yml`'s `43 14 * * 1`) to keep
  **"🧭 Idea Promotion Queue"** synchronized automatically.
- **Portfolio lifecycle telemetry *(shipped)*:** `scripts/portfolio-telemetry.sh` reports
  stage counts, conversion rates, and package/discussion age summaries in Markdown or JSON.
