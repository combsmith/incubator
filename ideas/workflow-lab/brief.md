---
artifact: brief
status: final
---

# Decision Brief — WorkflowLab: Static Contract Verification for GitHub Actions Reusable Workflows

- **Slug:** `workflow-lab`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/98
- **Author / owner:** don-petry
- **Status:** `ready-for-decision`
- **Last updated:** 2026-12-27

> **Provenance.** Built from verified `combsmith/incubator` git history and workflow files (`11ee870`), [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md) (2026-10-19), `combsmith/.github` inventory via `gh api` (2026-12-26), live read-only 22-reusable fleet check via `gh api` (2026-12-27), Discussion #98, and competitive checks in [`market-research.md`](./market-research.md). Bot-only assertions from Discussion #98 are flagged and excluded from decision weight.

## 1. Problem

`combsmith` runs 22 central `*-reusable.yml` workflows — 18 in [`combsmith/.github`](https://github.com/combsmith/.github) plus 4 in `combsmith/.github-private` (`ci-failure-analyst-reusable.yml`, `decision-brief-reusable.yml`, `dev-lead-reusable.yml`, `persona-runner-reusable.yml`) — consumed by thin caller stubs across 25 org repositories. In `combsmith/incubator` alone, 14 of 21 workflows at `11ee870` (22 at `HEAD`) are reusable caller stubs (12 calling `combsmith/.github` and 2 calling `decision-brief-reusable.yml` and `dev-lead-reusable.yml` in `combsmith/.github-private`), and maintaining them has produced sustained churn: at triage (`docs/ideas-triage-2026-10.md`, 2026-10-19), 13 stub-sync commits, 5 compliance drift fixes, and 12 Fleet Monitor workflow fixes in 57 commits (now 17 stub-sync, 6 compliance drift/concurrency, and 12 Fleet Monitor fixes in 95 commits at `11ee870`). Two real failure modes — zero-job setup-time failures from `${{ inputs.* }}` inside reusable `with:` blocks on non-dispatch events (`#571` class, documented in `.github/workflows/feature-ideation.yml` and `decision-brief.yml`) and parse-time YAML breaks from unquoted `: ` in `run:` (`#90` class, documented in `tests/workflows-yaml-valid.bats`) — bypass ordinary tests and only surface once runs fail or central compliance files issues. To compensate, `incubator` maintains 20 `.bats` files (217 `@test` assertions, 3,147 lines) of bespoke YAML regex checks that run *only* inside consumer repos after stubs are copied, never gating central callee PRs before propagation.

## 2. Target user & JTBD

- **Who:** Primary user (v1): **platform / CI maintainer** operating a central `.github` repository with >= 5 downstream caller repos (today: `combsmith/.github` and `combsmith/incubator`). Secondary: **caller-repo maintainer / AI coding agent** editing thin workflow stubs without breaking central contracts.
- **Job to be done:** When _I modify a central reusable workflow (`on.workflow_call`) or a downstream caller stub_, I want to _statically verify every caller↔callee contract, permission cascade, channel pin, and setup-time expression rule in seconds before merging — with a clear blast-radius list and semver bump recommendation_, so I can _prevent cascading CI breakages across every repo without running Docker or maintaining dozens of bespoke `.bats` regex files_.

## 3. Market & competitive context

Detail in [`market-research.md`](./market-research.md). Takeaway:

- **Discussion #98's "no competitor exists" claim is inaccurate**, but the cross-repo contract gap is real. [`rhysd/actionlint`](https://github.com/rhysd/actionlint) (`4,508`★) lints single repos and *local* `workflow_call` files well, [`zizmorcore/zizmor`](https://github.com/zizmorcore/zizmor) (`7,390`★) audits security, [`nektos/act`](https://github.com/nektos/act) (`73,008`★) executes workflows in Docker, [`suzuki-shunsuke/ghalint`](https://github.com/suzuki-shunsuke/ghalint) (`270`★) enforces single-repo policy rules (with experimental input validation), and GitHub's `actions.lock` (Oct 2026) locks SHAs for supply-chain integrity.
- **What WorkflowLab adds beyond all of them (and beyond `combsmith`'s own `compliance-audit-and-improvement.yml`):** (1) offline **cross-repo snapshot matching** of remote `uses: owner/repo/path@ref` callers against callee schemas; (2) **callee-side PR blast-radius diffing** classifying `breaking` (major) / `additive` (minor) / `compatible` (patch) across downstream callers *before* `standards-sync` or moving channel tags roll out; (3) **setup-time trap detection** (`#571` multi-event `${{ inputs.* }}` inside `with:`, `#90` unquoted `: ` in `run:`, paired `central_ref` / `agent_ref` == tag-channel invariants); and (4) **prevention at PR time** instead of post-hoc Fleet Monitor / drift issue filing.
- **Scope fork resolution:** Discussion #98's body described static validation while its 2026-08-31 weekly update re-scoped to runtime contract testing. This brief explicitly selects **static contract & expression-graph verification for v1** (fast, zero-Docker, zero-secret) and excludes runtime emulation from v1.

## 4. Opportunity → solution

Mapped onto [`ost.md`](./ost.md):

- **Desired outcome (metric):** Zero cascading breaking changes or setup-time workflow failures merged to `combsmith/.github` reusable workflows or `combsmith/incubator` stubs, while retiring repetitive hand-written `.bats` contract checks.
- **Opportunity addressed:** Central reusable workflows and downstream caller stubs lack a pre-merge, cross-repo static contract gate covering remote callers, permission cascades, `#571`-class setup traps, and breaking-change blast radius.
- **Proposed solution (v1, static only):** A zero-Docker CLI and GitHub Action (`workflow-lab`) that:
  1. Extracts callee contracts (`on.workflow_call.inputs`/`outputs`/`secrets`, effective permissions (job-level overrides and workflow-level defaults), `runs-on`, channel pins).
  2. Matches caller stubs (`uses:`/`with:`/`secrets:`/`permissions:`) across single-repo or multi-repo manifest snapshots (verifying types, required/unknown inputs, undeclared secrets, insufficient caller permissions, and paired ref pins like `central_ref` / `agent_ref` == channel tag).
  3. Runs static expression-context & setup-time validators (`#571`, `#90`, missing `timeout-minutes`, shell-interpolated `${{ }}`).
  4. Computes `base` → `head` downstream consumer blast-radius diffs with semver bump recommendations and SARIF/JSON/Markdown output.

## 5. Value & feasibility (rough)

- **Impact:** **High internally** — directly targets the #3 evidence-ranked cluster in `docs/ideas-triage-2026-10.md` and eliminates duplicate `.bats` maintenance across 25 `combsmith` repos. **Medium externally** — acute for multi-repo platform teams, unproven willingness to adopt standalone (`unknown — needs discovery`).
- **Effort:** **Small-medium (`2–3` weeks)** for a focused static POC in Python `3.11+` + `PyYAML` covering extraction, snapshot matching, `#571`/`#90` checks, blast-radius diffing, and SARIF/JSON/Markdown output.
- **Prioritization score — ICE (chosen over RICE because v1 Reach is one internal org first, matching `demand-radar`):**
  - **Impact = 4/5.** Prevents recurring multi-repo CI breakage and replaces brittle `.bats` contract guards across 14+ caller stubs and 22 central reusables.
  - **Confidence = 3/5.** High confidence in the internal problem (verified git history + `#571`/`#90` fixtures); medium confidence in false-positive control across full GitHub expression syntax and external demand (`0` external human comments on #98).
  - **Ease = 4/5.** YAML parsing, schema extraction, and graph diffing require zero Docker, zero secrets, and fit existing CI tooling (`PyYAML`, `pytest`, `bats`).
  - **ICE = 4 × 3 × 4 = 48 / 125 (`0.38` normalized).**

## 6. Riskiest assumptions & cheapest test

| # | Assumption | If wrong… | Cheapest test | Result |
|---|---|---|---|---|
| 1 | Static checks catch real `combsmith` contract mismatches and `#571`/`#90` traps with `0` false positives on valid stubs | Alert fatigue causes maintainers to ignore or disable the gate | Run the POC read-only against a snapshot of all 22 central reusables (18 in `combsmith/.github` + 4 in `combsmith/.github-private`) + 14 `incubator` stubs (12 calling `.github`, 2 calling `.github-private`) + seeded mutations (`#571`, `#90`, renamed input, narrowed permission, mismatched `central_ref` / `agent_ref`) | **PROVEN** (2026-12-27) — Offline read-only check of 22 real reusables (18 `combsmith/.github` + 4 `combsmith/.github-private`) + 22 `incubator` workflows (14 stubs) ran in `352.1 ms` with `0` contract errors / `0` false positives on valid stubs. Caught 3 real warnings in `.github/workflows/incubation-gate.yml` (`WL022` line 31; 2× `WL024` lines 59, 91), 27 findings in `combsmith/.github` (9 `WL024` errors in `pr-auto-review-reusable.yml` and `pr-review-mention-reusable.yml`, 3 `WL024` warnings, 15 `WL022` warnings), and 1 `WL022` warning in `combsmith/.github-private` (`dev-lead-reusable.yml:138`, `timeout-minutes: 120` > `60`). |
| 2 | WorkflowLab adds clear net value beyond `actionlint` + `zizmor` + `compliance-audit-and-improvement.yml` | Redundant maintenance; better to contribute rules upstream to `actionlint`/`ghalint` | Side-by-side matrix run of `actionlint` + `zizmor` vs. `workflow-lab` on the same 5 seeded real bugs (`#571`, `#90`, remote caller missing required input, insufficient caller permission, breaking callee input rename) | **PROVEN** (2026-12-27 vs. `actionlint`; `zizmor` not installed locally) — `workflow-lab` exited `2` on all 5 (`WL023` for `#571` with declared `workflow_dispatch.inputs.target`, `WL002` for `#90`, `WL011` for missing required input, `WL020` for insufficient permission, `diff` `major` with 2 impacts for breaking rename). `actionlint` exited `1` only on `#90` (YAML parse error) and `0` on the other 4. |
| 3 | Cross-repo YAML snapshots stay fresh enough for accurate blast-radius diffs without fragile PAT sprawl | Stale snapshots miss a newly added caller repo and report false "safe" changes | Test snapshot workflow using a generated org-wide workflow-only manifest artifact (`actions/upload-artifact` or scheduled read-only fetch) on `combsmith` | **PROVEN (local snapshot; scheduled CI artifact pending)** (2026-12-27) — Read-only `gh api` snapshot of 22 reusables + `workflow-lab check --manifest` ran in `352.1 ms` with zero committed private files; `extract --manifest` returned `18` (`combsmith/.github`) and `4` (`combsmith/.github-private`) contracts (`0` nested calls). |
| 4 | Expression-context typing handles `fromJSON(...)`, `needs.*.outputs.*`, and `secrets: inherit` conservatively | High false-positive rate forces `ignore` sprawl | Unit-test corpus of all real `incubator` expressions (e.g., `dry_run: ${{ fromJSON(needs.prep.outputs.dry_run) }}`) requiring `0` false positives | **PROVEN** (2026-12-27) — `0` false-positive errors across all 14 real `incubator` caller stubs (including `fromJSON(...)`, `needs.prep.outputs.*`, and `secrets: inherit`); `54` passing tests (`93.38%` coverage) covering `#252`–`#257` regressions (quoted `}}` in `format()`, bare `github`, `github.*`, `inputs.*`, local `uses:` `@ref`, relative workflow dir discovery, dynamic `timeout-minutes`, and `extract --manifest`). |
| 5 | External platform teams care enough to adopt a dedicated tool outside `actionlint` | Should stay an internal `combsmith` tool (or upstream PRs), never a standalone product repo | Share POC results + 5–10 platform-engineer conversations after internal shadow runs prove value | **OPEN** — post-POC |

## 7. Recommendation (go / no-go)

**Go — as an internal tooling POC (`pocs/workflow-lab/`). No-go — on graduating immediately to a standalone product repo (`combsmith/workflow-lab`) or building runtime Docker emulation.**

Why go: Verified org history proves the pain is real and recurring (`17` stub-sync commits, `6` compliance drift/concurrency fixes, `12` Fleet Monitor fixes, `20` `.bats` files / `3,147` lines), and static contract verification directly fills a gap left by `actionlint` (no remote cross-repo matching), `zizmor` (security only), `act` (Docker runtime), and `compliance-audit-and-improvement.yml` (post-hoc issue filing). Cost is low (`2–3` weeks, zero Docker, zero secrets).

Why defer product-repo graduation: External demand is unvalidated (`0` outside comments on #98), and `actionlint` / `ghalint` already serve single-repo users. Prove value in `combsmith` first.

**Lifecycle note (per `ideas/PACKAGE.md` "The flow", step 4):** Approval of this package authorizes an **internal-tooling build in `pocs/workflow-lab/`** (shadow/PR verification against `combsmith/.github` and `combsmith/incubator` snapshots) — **not** product-repo graduation. Re-open for standalone repo graduation (`combsmith/workflow-lab`) only when **all graduation triggers** below are met:

1. **`.bats` consolidation:** Subsumes/replaces **>= 5** hand-written `.bats` contract-check files (or >= 40 workflow-contract `@test` assertions covering reusable stubs, `#571`, `#90`, and `timeout-minutes`) in `combsmith/incubator`.
2. **Real defect caught:** Catches **>= 1** real breaking contract mismatch, permission shortfall, channel-ref drift, or `#571`-class setup trap in shadow/PR runs against `combsmith/.github` reusable workflows before propagation via `standards-sync` or moving channel tags.
3. **Zero false positives:** Produces **0** false-positive errors across all 14 valid caller stubs in `combsmith/incubator` (12 calling `.github`, 2 calling `.github-private`) and all 22 central reusable callees (18 in `combsmith/.github` plus 4 in `combsmith/.github-private`) (including `secrets: inherit`, `fromJSON(...)`, and `needs.prep.outputs.*` patterns).
4. **Performance & quality floor:** Runs offline on a 25-repo snapshot in `< 2.0s` with zero Docker, `>= 85%` test coverage, clean lint/type checks, and a green side-by-side comparison proving unique catches over `actionlint` + `zizmor`.

## 8. Open questions

- **Python vs. Go:** Prototype in Python `3.11+` + `PyYAML` for repo consistency, or Go for single-binary GitHub Action distribution and potential upstreaming to `actionlint`?
- **Org snapshot transport:** How should `combsmith/.github` pull the latest caller YAML snapshot from private/public repos in PR CI (scheduled snapshot branch/artifact vs. GitHub App `contents: read` token)?
- **Rule-pack boundary:** Which `combsmith`-specific invariants (`central_ref` / `agent_ref` == `uses` ref, `permissions: {}` top-level, moving channel tag regex) live in an external `.workflow-lab.yml` policy config vs. core built-ins?
- **Externalization path:** At graduation, is the best public outcome a standalone `combsmith/workflow-lab` repo, or upstreaming cross-repo contract checks / `#571` rules into `rhysd/actionlint` or `suzuki-shunsuke/ghalint`?
