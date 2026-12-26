---
artifact: brainstorm
status: final
---

# Brainstorm — WorkflowLab: Static Contract Verification for GitHub Actions Reusable Workflows

- **Slug:** `workflow-lab`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/98
- **Last updated:** 2026-12-26

## Problem space

Organizations scale GitHub Actions by extracting CI, review, and agent logic into central reusable workflows (`on.workflow_call`) called by thin stubs across many repositories. In `combsmith`, 22 central `*-reusable.yml` workflows exist — 18 in [`combsmith/.github`](https://github.com/combsmith/.github) plus 4 in `combsmith/.github-private` (`ci-failure-analyst-reusable.yml`, `decision-brief-reusable.yml`, `dev-lead-reusable.yml`, and `persona-runner-reusable.yml`) — while `combsmith/incubator` carries 21 workflow files: 14 of them thin reusable-workflow caller stubs (12 calling `combsmith/.github` and 2 calling `decision-brief-reusable.yml` and `dev-lead-reusable.yml` in `combsmith/.github-private`) pinned to moving channel tags such as `@feature-ideation/v1-stable` and `@decision-brief/v1-stable`.

When a reusable workflow or caller stub drifts, failures do not stay local: they cascade across every downstream repository on the next `standards-sync` PR or channel-tag advance. Verified repo evidence from [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md) (2026-10-19) and current git history (`11ee870`, 2026-12-25) shows the exact recurring cost:

- **High maintenance churn:** At triage time (57 commits), `combsmith/incubator` had 13 stub-sync commits, 5 compliance stub-drift fixes, and 12 Fleet Monitor workflow fixes. At `11ee870` (95 commits), the repo stands at 17 stub-sync commits, 6 compliance drift/concurrency fixes, and 12 Fleet Monitor workflow fixes.
- **Zero-job setup-time failures (`#571` class):** Documented directly inside `.github/workflows/feature-ideation.yml` and `.github/workflows/decision-brief.yml`: referencing `${{ inputs.* }}` inside a reusable job's `with:` block breaks multi-event workflows on `discussion` or `schedule` runs at workflow setup time — even when gated off by `if:` — producing a zero-job failure with no step logs.
- **Parse-time YAML traps (`#90` class):** Documented in `tests/workflows-yaml-valid.bats`: an unquoted `run:` scalar containing `: ` (e.g., `--only-binary :all:`) fails GitHub's parser before any job starts.
- **Manual `.bats` tax:** `combsmith/incubator/tests/` maintains 20 `.bats` files (217 `@test` assertions, 3,147 lines) hand-guarding workflow YAML contracts, trigger shapes, `central_ref` / `agent_ref` channel consistency, `timeout-minutes`, and `#571` guards one file at a time.

The core question for this session: **How do we catch reusable-workflow contract breaks and setup-time traps on the PR *before* they propagate across caller repos, without duplicating `act`, `actionlint`, or `zizmor`?**

## Ideas explored

Note the **scope fork surfaced during triage** (`docs/ideas-triage-2026-10.md`): Discussion #98's body (2026-08-07) proposed **static contract testing** with no Docker dependency, whereas its bot-authored Weekly Update (2026-08-31) re-scoped to **runtime contract testing** (invoking workflows with test inputs and asserting live outputs). We evaluated both forks alongside adjacent approaches:

| Idea | Promise | Why kept / dropped |
|---|---|---|
| **Runtime contract runner (Discussion #98 Weekly Update fork)** | Executes reusable workflows against test fixtures (`workflow-contract.json`) and asserts live outputs, catching runtime script bugs | **Dropped for v1:** Requires Docker emulation (`act` parity gaps on OIDC, `vars`, private tokens, runner images) or live GitHub runners that consume minutes, burn secrets, and fail during platform outages. Leaves the core multi-repo caller/callee schema and `#571` setup-time gap slow to test. Deferred as a possible v2 `act`/canary adapter. |
| **Thin wrapper around `rhysd/actionlint` only** | Reuses a mature, fast Go linter for local `./.github/workflows/` `workflow_call` checks | **Dropped as standalone solution:** `actionlint` intentionally runs offline and cannot resolve cross-repo `owner/repo/.github/workflows/x.yml@ref` callees or load a multi-repo caller snapshot to compute callee-side breaking-change blast radius. It also does not enforce org channel-pin invariants (`central_ref` / `agent_ref` == `uses` ref) or cross-event `#571` setup-time guards in caller `with:` blocks. Worth integrating alongside, not re-implementing. |
| **Hand-written per-repo `.bats` regression suites (status quo)** | Exact repo-specific invariants; already catches `#90` and `#571` regressions inside `incubator` | **Dropped as scalable strategy:** Every new reusable workflow spawns another bespoke 100–200 line `.bats` file (`grep`/`awk` over raw YAML). Duplicates logic across 25 `combsmith` repos and only protects the consumer *after* the stub is already copied — it never gates the central callee PR before propagation. |
| **Post-hoc central compliance auditing only (`compliance-audit-and-improvement.yml`)** | Detects stub drift automatically and files GitHub issues across the org | **Kept as complement, not replacement:** Detection after merge creates the Fleet Monitor and stub-drift issue backlog (`#141`, `#151`, `#152`, `#177`, `#178`, `#219`). It does not block a breaking change on the reusable-workflow PR before channel tags advance. |
| **JSON Schema-only validator (`action-validator` / `schemastore`)** | Fast single-file syntax and schema checks against `github-workflow.json` | **Dropped as insufficient:** Validates a single YAML document in isolation. Blind to callee↔caller input/output/secret/permission mismatches, channel-ref consistency, and breaking diff classification across revisions. |
| **Static contract & expression-graph verifier (WorkflowLab v1)** | Zero-Docker CLI + GitHub Action that extracts callee contracts (`on.workflow_call.*`, effective permissions (job-level overrides and workflow-level defaults), `runs-on`, channel pins), validates caller stubs across single-repo or multi-repo manifest snapshots, runs setup-time expression-context checks (`#571`, `#90`, `timeout-minutes`, shell-interpolated `${{ }}`), and emits breaking-change blast-radius diffs + semver bump recommendations (SARIF/JSON/Markdown) | **Selected:** Solves the exact gap between `actionlint` (single-repo lint), `zizmor` (security audit), `act` (Docker runtime), and central compliance (post-hoc issue filing) — in seconds, with zero secrets or Docker. |

## Selected direction

Resolve the Discussion #98 scope fork cleanly in favor of **static contract & expression-graph verification for v1**, explicitly keeping runtime workflow execution out of v1 scope.

WorkflowLab v1 acts as a **contract type-checker and blast-radius gate** between central reusable-workflow authors and downstream caller repositories:

1. **Callee contract extraction:** Parse `on.workflow_call` (`inputs` with types/required/defaults, `outputs`, `secrets`), effective permissions (job-level overrides and workflow-level defaults), `runs-on`, and channel ref metadata into a canonical intermediate representation (IR) — optionally exporting a lockable contract snapshot JSON (without inventing a heavy hand-maintained DSL when YAML itself is the contract).
2. **Cross-repo caller↔callee matching:** Accept a caller directory, a callee repo, or an explicit multi-repo manifest snapshot (`repos/` checkout or fetched YAML bundle) and verify every `uses:` invocation's `with:`, `secrets:`, `permissions:`, and paired ref inputs (e.g., `central_ref` / `agent_ref` matching the `@<channel>` pin in `uses:`).
3. **Static expression-context & setup-time lint:** Catch failure modes that bypass naive YAML checks — specifically `#571` (`${{ inputs.* }}` inside a reusable job's `with:` when non-dispatch/non-`workflow_call` triggers exist), `#90` (unquoted YAML `: ` inside `run:`), missing `timeout-minutes`, and raw `${{ }}` interpolation inside shell `run:` blocks.
4. **Blast-radius & semver bump report:** Diff `base` vs. `head` callee contracts against known downstream callers, classifying each change as `breaking` (major), `additive` (minor), or `compatible` (patch) and outputting Markdown PR comments, JSON, and SARIF.

**Complementary positioning:** Run `actionlint` for general expression/shellcheck syntax, `zizmor` for security audits, GitHub `actions.lock` for SHA integrity, `act` for occasional local Docker runs, and WorkflowLab specifically on reusable-workflow PRs and stub PRs for cross-repo contract safety and pre-merge blast radius.

## Open questions

1. **Implementation language:** Go is highly recommended over Python for the final tool. Python `3.11+` + `PyYAML` (matches `combsmith/incubator`'s CI toolchain, `demand-radar`, and `spendcomb`) is suitable for the initial `pocs/workflow-lab/` spike, but distributing a Python tool as a GitHub Action requires either Docker (slow cold-starts, no native macOS/Windows support) or runtime `pip` installation (adding 10-20s of overhead per run). A Go binary can be distributed via GitHub Releases and executes instantly, aligning with the 2.0s total execution target; it also offers potential library synergy with `actionlint`.
2. **Snapshot ingestion UX:** Should multi-repo caller discovery default strictly to an offline local manifest (`workflow-lab.yaml` listing paths to checked-out YAML bundles) with an optional opt-in GitHub API fetcher (`--fetch-org`), keeping the core 100% offline and zero-token?
3. **Overlap with `actionlint`:** Should WorkflowLab invoke/ingest `actionlint` findings when installed, or keep its own targeted expression-context checks standalone with zero external binary requirement?
4. **Policy packs vs. hardcoded rules:** Which `combsmith`-specific conventions (e.g., `central_ref` / `agent_ref` == `uses` ref, moving channel regex, `permissions: {}` top-level rule) belong in a declarative org policy file so external users don't inherit `combsmith` quirks?
5. **External demand:** Outside `combsmith`, how often do platform teams hit cross-repo `workflow_call` contract breaks (versus single-repo issues already covered by `actionlint`)? Needs 5–10 external platform-engineer conversations before any standalone product-repo graduation.
