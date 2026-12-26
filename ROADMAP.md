# Roadmap — `combsmith/incubator`

Pre-product incubation roadmap tracking completed foundations, active sprint work,
portfolio cohort gates, and next-horizon factory capabilities.

## Completed Milestones

- **DemandRadar spike & weekly pipeline** (`#44`, PR `#121`, `pocs/demand-radar/`):
  stdlib-first Python multi-source demand-discovery engine (1,250 priority keywords,
  314 leaders scanned for review-text resentment), 4/4 incubation package
  (`ideas/demand-radar/`), and GitHub Pages staging with GA4 + SEO files (`#237`, `#238`).
- **SpendComb graduation** (`#229`, PR `#230` → [`combsmith/spendcomb`](https://github.com/combsmith/spendcomb)):
  completed 4/4 incubation package and graduated to its standalone product repository on
  `2026-12-24` (`ideas/spendcomb/brief.md`).
- **PhotoSpool / CloudAlbumSync graduation** (`#227` → [`combsmith/cloudalbumsync`](https://github.com/combsmith/cloudalbumsync)):
  Discussion labeled `idea:graduated`; standalone repository active (`2026-12-24`).
- **WorldChest 4/4 package** (`#5`, `ideas/worldchest/`): complete incubation package
  with `product_repo_scaffold: combsmith/worldchest`; evidence sprint queued before
  product build.
- **Agent-pointer & CI compliance baseline** (`#221`, `#223`, `#232`): unified
  `AGENTS.md` pointers (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`),
  `bats` compliance guards, SonarCloud coverage wiring, and `pyyaml==6.0.3` CI pin.
- **Lifecycle governance & hygiene (`feat/lifecycle-hygiene-and-roadmap`):**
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

## Active Sprint Deliverables

1. **Lifecycle Governance & Documentation Hygiene** *(this branch)*: ship Dependabot fix,
   Tier-2 provenance + terminal-state gate, `graduate-idea.sh`, `idea-triage.sh`, package
   state updates (`content-twin`, `spendcomb`, `worldchest`), reconciled docs, and this
   roadmap.
2. **DemandRadar PRD Completion & v2** *(parallel lane `feat/demand-radar-prd-and-v2`)*:
   complete PRD backlog items (`FR-1` persistence + circuit breakers, `recheck_by` decay,
   community normalization, promotion handoff) toward the graduation trigger (≥3 promoted
   Discussions surviving triage and ≥1 reaching a decision brief).
3. **Idea Promotion Queue Triage Execution**: run `scripts/idea-triage.sh --upsert-discussion`
   to refresh **"🧭 Idea Promotion Queue"** in **General** and clear the 34 untriaged
   open Ideas Discussions into `Ripe`, `Parked`, `Duplicates`, or `Approved`.
4. **Three New Factory-Native 4/4 Incubation Packages** *(parallel lanes)*:
   - `ideas/slopguard/` (`#96`, branch `incubate/slopguard`)
   - `ideas/workflow-lab/` (`#98`, branch `incubate/workflow-lab`)
   - `ideas/agent-firewall/` (`#115`, branch `incubate/agent-firewall`)

## Portfolio Cohort Gates

| Idea | Discussion | Package State | Next Gate / Milestone | Target Home |
|------|------------|---------------|-----------------------|-------------|
| **CloudAlbumSync** *(PhotoSpool)* | [#227](https://github.com/combsmith/incubator/discussions/227) | No local package dir (`idea:graduated`) | Ship & iterate in standalone repo; backfill retrospective if needed | [`combsmith/cloudalbumsync`](https://github.com/combsmith/cloudalbumsync) |
| **SpendComb** | [#229](https://github.com/combsmith/incubator/discussions/229) | `4/4 — GRADUATED` (`2026-12-24`) | Pass POC container, cross-adapter parity, and real-ledger recall gates | [`combsmith/spendcomb`](https://github.com/combsmith/spendcomb) |
| **WorldChest** *(BlockVault)* | [#5](https://github.com/combsmith/incubator/discussions/5) | `4/4 — COMPLETE` (`evidence_sprint: pending-execution`) | Complete 5 parent interviews, fake-door test, Shizuku hallway test, EULA/COPPA check | [`combsmith/worldchest`](https://github.com/combsmith/worldchest) |
| **LedgerComb** | [#239](https://github.com/combsmith/incubator/discussions/239) | Branch `incubate/ledgercomb` (not on `main`) | Complete & merge 4/4 package or finalize graduation metadata | [`combsmith/ledgercomb`](https://github.com/combsmith/ledgercomb) |
| **DemandRadar** | [#44](https://github.com/combsmith/incubator/discussions/44) | `4/4 — COMPLETE` (`idea:approved`, internal feeder) | Complete v2 hardening; trigger graduation review once ≥3 promoted ideas survive triage & ≥1 reaches a brief | `pocs/demand-radar/` (until trigger) |
| **ContentTwin** | [#6](https://github.com/combsmith/incubator/discussions/6) | `PARKED` (`ICE 6/125`) | Re-open only after 5–10 small-org problem interviews & API cost spike | [`combsmith/ContentTwin`](https://github.com/combsmith/ContentTwin) |
| **SlopGuard** | [#96](https://github.com/combsmith/incubator/discussions/96) | In progress (`incubate/slopguard`) | Pass `incubation-gate.sh` 4/4 + Tier-2 provenance + code-owner review | TBD on graduation |
| **WorkflowLab** | [#98](https://github.com/combsmith/incubator/discussions/98) | In progress (`incubate/workflow-lab`) | Pass `incubation-gate.sh` 4/4 + Tier-2 provenance + code-owner review | TBD on graduation |
| **AgentFirewall** | [#115](https://github.com/combsmith/incubator/discussions/115) | In progress (`incubate/agent-firewall`) | Pass `incubation-gate.sh` 4/4 + Tier-2 provenance + code-owner review | TBD on graduation |

## Next-Horizon Factory Capabilities

- **Headless analyst producers (`combsmith/bmad-bgreat-suite`):** automate brainstorm and
  market-research generation with built-in provenance validation, closing the gap between
  `idea-triage` and `bmad-prd`.
- **Automated PRD content-quality gate tier:** layer BMAD PRD checklist verification on
  top of `scripts/incubation-gate.sh`'s structural and Tier-2 provenance tiers.
- **Closed-loop DemandRadar → Queue → Package feed:** persist weekly DemandRadar state,
  normalize community corroboration metrics, enforce `recheck_by` gap decay, and route
  operator-promoted records directly into pre-populated `market-research.md` drafts.
- **Scheduled triage refresh workflow:** run `scripts/idea-triage.sh --upsert-discussion`
  ahead of Monday's `decision-brief.yml` sweep (`43 14 * * 1`) so **"🧭 Idea Promotion
  Queue"** stays synchronized without manual intervention.
- **Portfolio lifecycle telemetry:** track idea throughput (Capture → Ripe → 4/4 Package →
  Graduated / Parked) and time-in-stage so dead-end discovery stops consuming sprint bandwidth.
