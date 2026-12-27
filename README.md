# incubator

[![Contributing](https://img.shields.io/badge/contributions-welcome-brightgreen.svg)](https://github.com/combsmith/.github/blob/main/CONTRIBUTING.md)

Front-of-funnel home for **pre-product** work in `combsmith`: raw idea
Discussions that aren't yet a product, the **decision brief / PRD-lite** an idea
is judged on, and **disposable POCs**. When a POC proves out, the idea
**graduates to its own product repo** — it does not grow up here.

This repo is the missing pre-product stage of the org ideation pipeline
(`combsmith/.github-private` → `feature-ideation` → `idea-triage` →
`idea:approved` → `initiative-planner`). Approved *products* already own their
PRDs in their own repos (`_bmad-output/planning-artifacts/`); this repo is where
an idea lives **before** it earns a repo of its own.

## Lifecycle

| Stage | Gate | Where it lives |
|-------|------|----------------|
| Raw idea capture | — | **Discussions** here (Ideas category) — for ideas not tied to an existing product repo |
| Triage queue | `scripts/idea-triage.sh` (scheduled via `.github/workflows/idea-triage-refresh.yml`) | **"🧭 Idea Promotion Queue"** Discussion (General category) |
| Full **incubation package** (`brainstorm`, `market-research`, `brief`, `prd`) | `scripts/incubation-gate.sh` (4/4 + Tier-2 provenance + Tier-3 PRD gate) + code-owner approval | `ideas/<slug>/` in this repo |
| **POC / spike** (throwaway, or scoped internal feeder tool) | after package approval | `pocs/<slug>/` in this repo |
| POC needing real CI / deploy / dependency isolation | — | a **disposable** standalone `poc-<slug>` repo |
| **Parked** (terminal state) | `status: parked` + `parked_reason` on `brief.md`, no placeholders | `ideas/<slug>/` in this repo |
| **Graduation** to a real product (terminal state) | `scripts/graduate-idea.sh` (`status: graduated` + `graduated_repo` + `graduated_at`) | a **new product repo** (planning artifacts exported to `_bmad-output/planning-artifacts/`) |

The hard rule: **graduation is a boundary, not organic growth.** A proven POC
seeds a *new* product repo where the full PRD is written. Keeping the incubator
small is what keeps `dev-lead` / `pr-review` pointed at real products.

## Layout

```
ideas/
  <slug>/
    brainstorm.md       # required — facilitated problem/solution exploration (Mary)
    market-research.md  # required — competitive / market context + cited claims (Mary)
    brief.md            # required — decision brief / PRD-lite; tracks terminal state (Mary)
    prd.md              # required — full PRD (John, PM — bmad-prd)
    ost.md              # supporting — Mermaid opportunity-solution-tree (optional)
  package-spec.json     # machine-readable contract enforced by scripts/incubation-gate.sh
  _TEMPLATE/            # copy this folder to start a new idea
pocs/
  requirements-ci.txt   # shared hash-pinned Python CI tooling for additional pocs/*
  <slug>/               # throwaway spikes (or scoped internal feeder tools)
scripts/
  incubation-gate.sh    # structural + Tier-2 provenance + Tier-3 PRD + terminal-state gate
  idea-triage.sh        # classifies Ideas Discussions into "🧭 Idea Promotion Queue"
  graduate-idea.sh      # transitions a 4/4 package to graduated + optional artifact export
  portfolio-telemetry.sh # funnel stage counts, conversion rates, and age summaries (MD/JSON)
```

## How an idea moves through here

1. **Capture & Triage** — open a Discussion in the **Ideas** category (or one is filed
   for you). Ideas that clearly belong to an existing product go in *that* product's
   repo instead; cross-cutting or net-new ideas come here. Run
   `scripts/idea-triage.sh` (also scheduled Mondays at `14:13 UTC` via
   `.github/workflows/idea-triage-refresh.yml`, 30m before `decision-brief.yml`) to refresh
   the **"🧭 Idea Promotion Queue"** in the **General** category (buckets: `Ripe`,
   `Approved / In Package`, `Graduated`, `Parked`, `Duplicates`, `Untriaged`). Use
   `scripts/portfolio-telemetry.sh` for funnel counts, conversion rates, and age summaries.
2. **Assemble the 4/4 Package** — copy `ideas/_TEMPLATE/` to `ideas/<slug>/` on an
   `incubate/<slug>` branch and complete all four required artifacts (`brainstorm.md`,
   `market-research.md`, `brief.md`, `prd.md`, plus optional `ost.md`). Every required
   artifact must carry `status: final`, its required headers, and zero placeholders;
   `market-research.md` and `brief.md` must also pass the **Tier-2 provenance guard**
   (quantitative market-sizing claims require `https://`, `[ASSUMPTION]`,
   `[record:...]`, `[deep-dive:...]`, `unknown — needs discovery`, or a markdown link);
   and `prd.md` (for `final` and `graduated` packages) must pass the **Tier-3 BMAD PRD
   gate** (≥3 unique `FR-<N>` IDs, priority markers, quantifiable `Metrics` /
   `Success Metrics` targets, and explicit `Non-Goals` / `Out of Scope`).
   See [ideas/PACKAGE.md](./ideas/PACKAGE.md) for the full contract.
3. **Gate & Approval** — `scripts/incubation-gate.sh` (and `.github/workflows/incubation-gate.yml`)
   keeps the incubation PR red until 4/4 checks pass. A green gate **plus** a
   code-owner approval authorizes work to begin (either a POC/internal feeder tool or
   graduation).
4. **Terminal States (`parked` / `graduated`)** —
   - **Park:** if discovery stalls or evidence is missing, set `status: parked` and a
     non-empty `parked_reason` on `brief.md` (with zero leftover template placeholders
     across `ideas/<slug>/*.md`). Parked packages pass the gate as `PARKED ⏸️`.
   - **Graduate:** once ready for a standalone product repo, run
     `scripts/graduate-idea.sh ideas/<slug> <owner/repo> [--export-dir <dir>]` to record
     `status: graduated`, `graduated_repo`, and `graduated_at` on `brief.md` and
     optionally copy planning artifacts into `<dir>/_bmad-output/planning-artifacts/`.
     Graduated packages remain validated (`4/4 — GRADUATED 🎓`).

## Conventions

- **`<slug>`** — short kebab-case, stable, matches the Discussion where practical.
- **Ideas that die cost nothing** — do not delete history; close/archive so the
  reasoning stays searchable for the next person (or agent).
- **Nothing here is a product.** No production dependencies, no user-facing
  deploys, no long-lived infrastructure. If it needs those, it's time to graduate.

---

Baseline scaffolding (workflows, CODEOWNERS, LICENSE, SECURITY) comes from
`combsmith/repo-template`; see [BOOTSTRAP.md](./BOOTSTRAP.md) for the
one-time per-repo setup and [AGENTS.md](./AGENTS.md) for the org-standards pointer.

---

## 💼 Commercial Support & Enterprise Prototyping

Need custom proof-of-concept development, tailored AI agent prototyping, or enterprise product incubation?

Commercial prototyping and architecture services are offered through **[CombSmith LLC](https://combsmith.com)**:
- **Rapid Prototyping & POC Sprints:** $250/hour for bespoke spikes, technical validation, and agent architecture feasibility.
- **Enterprise Product Incubation:** Custom engineering sprints turning ideas into production-ready repositories.
- **Consulting & Implementation:** Architectural guidance, local-first data pipelines, and agentic workflows.

For commercial inquiries, email [support@combsmith.com](mailto:support@combsmith.com) or visit [combsmith.com](https://combsmith.com).

---

## Contributing

See the org-wide [Contributing Guide](https://github.com/combsmith/.github/blob/main/CONTRIBUTING.md) and [Security Policy](https://github.com/combsmith/.github/blob/main/SECURITY.md).
