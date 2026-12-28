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
- **WorldChest graduation** (`#5`, → [`combsmith/worldchest`](https://github.com/combsmith/worldchest)):
  complete 4/4 incubation package graduated to its standalone product repository on
  `2026-12-25` (`ideas/worldchest/brief.md`), where `v0.1.0`/`v0.2.0` engineering and
  `_bmad-output/` planning/evidence specs are active.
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
- **Multi-POC CI/Sonar & Next-Horizon Factory Automation** (PR `#249`):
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
- **DemandRadar closed-loop scaffolding & Hub lifecycle funnel** (PR `#247`):
  - `--full-package` 5-file BMAD draft scaffolding in `pocs/demand-radar/promote.py` with
    provenance markers and external-text sanitization.
  - Portfolio lifecycle funnel bar and graduated-repo badges in
    `pocs/demand-radar/build_hub.py`.
- **Wave-2 factory-native POC spikes delivered** (PR `#248`, PR `#250`, PR `#251`):
  - **WorkflowLab** (`pocs/workflow-lab/`, PR `#248`): offline static GitHub Actions
    reusable-workflow contract verifier and blast-radius differ (`FR-1`–`FR-13`).
  - **AgentFirewall** (`pocs/agent-firewall/`, PR `#250` + `.github/agent-firewall-waivers.yml`):
    zero-secret 4-layer prompt-injection & privilege-separation harness (`FR-1`–`FR-14`),
    isolated composite Action, and 39-fixture evaluation corpus.
  - **SlopGuard** (`pocs/slopguard/`, PR `#251`): PR-diff + parsed-AST hallucinated
    dependency, Actions `uses:`, cross-registry collision, and HalluSquatting gate
    (`FR-1`–`FR-14`) with DNS-pinned SSRF-safe HTTP client and isolated composite Action.
- **Wave-3 bug/security remediation, POC gate validation & live dogfooding** (PRs `#261`–`#264`, `#269`, `#272`, `#273`):
  - Resolved DemandRadar PR `#247` deferred findings (`#226`, PR `#261`), WorkflowLab
    `#252`–`#257` + 22-reusable fleet validation (PR `#262`), SlopGuard `#265`–`#266` +
    offline replay/corpus graduation gate suite (PR `#263`), AgentFirewall `#258`–`#260` +
    Phase 0 audit (PR `#264`), and CI `gitleaks` `HEAD`-scoped secret scan (`#268`, PR
    `#269`). Follow-on false-positive fixes: WorkflowLab `WL004` compound outputs (`#270`,
    PR `#272`) and SlopGuard local reusable workflows (`#271`, PR `#273`).
  - Hardened `.github/workflows/incubation-gate.yml` (`timeout-minutes`,
    `persist-credentials: false`, `env:` bindings), added `.workflow-lab.yml`,
    `.slopguard.yml`, CI dogfood gates in `ci.yml`,
    `.github/workflows/factory-dogfood-audit.yml` (shadow `mode: audit` + PR-diff checks),
    and Dependabot `pip` entries for `/pocs/agent-firewall` and `/pocs/slopguard`.

## Active Sprint Deliverables

1. **Wave-3 Shadow Soak & Telemetry** *(live)*: monitor `factory-dogfood-audit.yml`
   (`mode: audit`) and `slopguard-pr-diff` across real PRs, Issues, and Discussions to
   measure benign false-positive rates before any `mode: enforce` rollout.
2. **DemandRadar Closed-Loop Execution**: promote top eligible entries from the live
   weekly `promotion-queue.md` into Ideas Discussions toward the graduation trigger
   (≥3 promoted Discussions surviving triage and ≥1 reaching a decision brief).
3. **Graduated Product Execution**: continue delivery inside standalone product repos
   ([`combsmith/cloudalbumsync`](https://github.com/combsmith/cloudalbumsync),
   [`combsmith/spendcomb`](https://github.com/combsmith/spendcomb),
   [`combsmith/ledgercomb`](https://github.com/combsmith/ledgercomb),
   [`combsmith/worldchest`](https://github.com/combsmith/worldchest)).

## Portfolio Cohort Gates

| Idea | Discussion | Package State | Next Gate / Milestone | Target Home |
|------|------------|---------------|-----------------------|-------------|
| **CloudAlbumSync** *(PhotoSpool)* | [#227](https://github.com/combsmith/incubator/discussions/227) | `4/4 — GRADUATED` (`2026-12-24`) | Ship & iterate in standalone repo | [`combsmith/cloudalbumsync`](https://github.com/combsmith/cloudalbumsync) |
| **SpendComb** | [#229](https://github.com/combsmith/incubator/discussions/229) | `4/4 — GRADUATED` (`2026-12-24`) | Pass POC container, cross-adapter parity, and real-ledger recall gates | [`combsmith/spendcomb`](https://github.com/combsmith/spendcomb) |
| **LedgerComb** | [#239](https://github.com/combsmith/incubator/discussions/239) | `4/4 — GRADUATED` (`2026-12-26`) | Deliver `v1.0` soak reliability, fixture coverage, and SpendComb CSV export | [`combsmith/ledgercomb`](https://github.com/combsmith/ledgercomb) |
| **WorldChest** *(BlockVault)* | [#5](https://github.com/combsmith/incubator/discussions/5) | `4/4 — GRADUATED` (`2026-12-25`) | Execute evidence field checks alongside `v0.1.0`/`v0.2.0` builds in standalone repo | [`combsmith/worldchest`](https://github.com/combsmith/worldchest) |
| **DemandRadar** | [#44](https://github.com/combsmith/incubator/discussions/44) | `4/4 — COMPLETE` (`idea:approved`, internal feeder) | Track weekly pipeline + trigger graduation review once ≥3 promoted ideas survive triage & ≥1 reaches a brief | `pocs/demand-radar/` (until trigger) |
| **ContentTwin** | [#6](https://github.com/combsmith/incubator/discussions/6) | `PARKED` (`ICE 6/125`) | Re-open only after 5–10 small-org problem interviews & API cost spike | [`combsmith/ContentTwin`](https://github.com/combsmith/ContentTwin) |
| **SlopGuard** | [#96](https://github.com/combsmith/incubator/discussions/96) | `4/4 — COMPLETE` (`idea:approved`, merges `#156`) | Complete live CI PR-diff soak (`factory-dogfood-audit.yml`) in `pocs/slopguard/` | TBD on graduation |
| **WorkflowLab** | [#98](https://github.com/combsmith/incubator/discussions/98) | `4/4 — COMPLETE` (`idea:approved`) | Enforce live dogfood check in `ci.yml` & track `.bats` consolidation under `pocs/workflow-lab/` | TBD on graduation |
| **AgentFirewall** | [#115](https://github.com/combsmith/incubator/discussions/115) | `4/4 — COMPLETE` (`idea:approved`) | Run shadow `mode: audit` soak (`factory-dogfood-audit.yml`) before central reusable `enforce` wiring | TBD on graduation |

## Next-Horizon Factory Capabilities

- **Headless analyst producers (`combsmith/bmad-bgreat-suite`):** automate brainstorm and
  market-research generation with built-in provenance validation, closing the gap between
  `idea-triage` and `bmad-prd`.
- **Automated PRD content-quality gate tier *(shipped)*:** Tier-3 BMAD PRD checks enforced
  in `scripts/incubation-gate.sh` (`final` and `graduated` packages).
- **Closed-loop DemandRadar → Queue → Package feed *(shipped — awaiting human promotion)*:**
  persistence, corroboration normalization, `recheck_by` decay (`#245`), `--full-package`
  5-file BMAD draft handoff (`#247`), and per-claim source attribution + atomic staging
  are live. The graduation gate remains ≥3 promoted Discussions surviving triage and ≥1
  reaching a decision brief; promotion alone does not meet it.
- **Scheduled triage refresh workflow *(shipped)*:** `.github/workflows/idea-triage-refresh.yml`
  runs Mondays `14:13 UTC` (30m before `decision-brief.yml`'s `43 14 * * 1`) to keep
  **"🧭 Idea Promotion Queue"** synchronized automatically.
- **Portfolio lifecycle telemetry *(shipped)*:** `scripts/portfolio-telemetry.sh` reports
  stage counts, conversion rates, and package/discussion age summaries in Markdown or JSON.
- **Live factory dogfooding *(shipped)*:** `workflow-lab` and `agent-firewall` Layer 1
  run in `ci.yml`; `factory-dogfood-audit.yml` runs AgentFirewall `mode: audit` and
  SlopGuard PR-diff checks against live repository activity.
