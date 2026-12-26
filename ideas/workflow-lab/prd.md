---
artifact: prd
status: final
---

# PRD — WorkflowLab: Static Contract Verification for GitHub Actions Reusable Workflows

- **Slug:** `workflow-lab`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/98
- **Seeded from:** `brief.md`
- **Initial Home (internal-tooling approval):** `pocs/workflow-lab/` (standalone repo `combsmith/workflow-lab` deferred to graduation triggers)
- **Last updated:** 2026-12-26

## Vision

Platform teams manage fleet-wide GitHub Actions automation through central reusable workflows (`on.workflow_call`) and thin caller stubs, yet have no fast, offline way to verify that a reusable-workflow change stays compatible with every downstream caller *before* merging. Existing tools each cover a slice — `actionlint` lints single repos without fetching remote callees, `zizmor` audits security, `act` executes inside Docker, GitHub `actions.lock` pins SHAs without checking compatibility, and org compliance bots file drift issues *after* breakage lands. **WorkflowLab v1** is a zero-Docker static contract & expression-graph verifier that checks callee schemas, cross-repo caller stubs, permission cascades, channel-pin invariants, and setup-time expression traps (`#571`, `#90`), emitting breaking-change blast-radius diffs and semver bump recommendations as SARIF, JSON, or Markdown PR comments.

## Target User & JTBD

### Personas (from `brief.md`)
- **P1 — Platform / CI Maintainer (Primary):** Owns a central `.github` repository (e.g., `combsmith/.github` with 18 `*-reusable.yml` workflows and `combsmith/.github-private` with 4 — 22 central reusables total) serving 5–50+ caller repos. Wants to know before merging a callee PR which callers would break and whether the change requires a major/minor/patch channel move.
- **P2 — Caller-Repo Maintainer / AI Coding Agent:** Edits thin workflow stubs (e.g., `combsmith/incubator`'s 14 reusable callers — 12 calling `combsmith/.github` and 2 calling `combsmith/.github-private`). Wants instant local/CI feedback if an input, secret, permission, channel pin, or `#571` expression breaks the callee contract.
- **P3 — Org Compliance / Security Owner:** Wants pre-merge enforcement complementing `compliance-audit-and-improvement.yml`, `zizmor`, and GitHub `actions.lock`, emitted cleanly in SARIF for GitHub Code Scanning.

### Core JTBD
> When **I edit a reusable workflow or a caller stub across a multi-repo GitHub org**, I want **an offline static contract check that validates schemas, permissions, channel pins, setup-time expressions, and downstream blast radius in seconds**, so I can **stop cascading CI failures before `standards-sync` or channel tags propagate them — without Docker, secrets, or bespoke per-repo `.bats` regex scripts**.

## Architecture & Scope Boundary (v1 Static-Only)

WorkflowLab v1 explicitly resolves the Discussion #98 scope fork in favor of **static contract & expression-graph verification** (runtime execution is a documented Non-Goal for v1):

1. **Ring 0 — YAML & Callee/Caller IR Parser:** Safe YAML loader with line/column preservation and raw-scalar diagnostics (catching `#90` parse failures cleanly), extracting structured `CalleeContract` and `CallerInvocation` records.
2. **Ring 1 — Contract Matcher & Expression-Context Verifier:** Matches callers against callees across local paths or offline multi-repo manifest snapshots; evaluates expression contexts (`#571`), `timeout-minutes`, shell interpolation, and declarative org policy rules.
3. **Ring 2 — Contract Diff & Blast-Radius Classifier:** Compares `base` vs. `head` `CalleeContract`s against matched callers to classify `breaking` (major), `additive` (minor), and `compatible` (patch) changes and enumerate affected repos/jobs.
4. **Ring 3 — CLI, GitHub Action & Formatters:** Read-only CLI (`check`, `diff`, `extract`, `matrix`) emitting terminal table, `--json`, `--markdown`, and `--sarif` (`2.1.0`), with deterministic exit codes (`0` clean, `1` tool/config error, `2` contract/rule violations).

## Functional Requirements

| ID | Capability | Requirement (Testable) | Priority |
|---|---|---|---|
| **FR-1** | Safe Workflow YAML Parser with Line Tracking | Parse `.github/workflows/*.{yml,yaml}` preserving line numbers and emitting actionable diagnostics on YAML syntax errors, including unquoted `run:` scalars containing `: ` (`#90` class), non-mapping top-level documents, missing/empty `jobs:`, and non-mapping job definitions. | `must` |
| **FR-2** | Callee Contract Extraction (`on.workflow_call`) | Extract each reusable workflow's `on.workflow_call.inputs` (name, `type`, `required`, `default` presence), `outputs` (name, `value` reference validity against `jobs.<id>.outputs.<key>`), `secrets` (name, `required`), effective `permissions` union (computed across each callee job using its job-level `permissions` override when present, otherwise the callee's workflow-level `permissions` declaration, unioned transitively across nested `workflow_call` callees), `runs-on` labels, nested callee edges, and optional channel metadata into a canonical JSON `CalleeContract` schema (`workflow-lab extract`). Recursively traverse nested `workflow_call` chains up to GitHub Actions' 10-workflow-level limit in v1, flagging cycles and nesting depth `> 10` as errors (and failing explicitly if a nested callee cannot be resolved in the active snapshot unless skipped by policy). | `must` |
| **FR-3** | Caller Invocation Extraction | Extract every reusable job (`uses:` referencing local `./...` or remote `owner/repo/.github/workflows/<file>@<ref>`), its `with:` keys/values (preserving raw `${{ }}` ASTs and inferred literal types), `secrets:` (`inherit` vs. explicit map), job- and top-level `permissions:`, top-level `on:` event triggers, and `if:` guards into canonical `CallerInvocation` records. | `must` |
| **FR-4** | Offline Multi-Repo Snapshot Manifest | Support validating a single repo, a pair of local checkouts, or an offline `workflow-lab.yaml` manifest mapping `owner/repo` → local directory path (e.g., checked-out snapshot bundle of 25+ caller repos), with zero network calls or tokens required by default. | `must` |
| **FR-5** | Input Type, Required & Unknown Matching | For every caller↔callee match, verify: **(a)** all `required: true` callee inputs are provided in `with:`, **even when `default:` is also set** (in GitHub Actions, `required: true` always requires callers to pass the input; also flag any dead `default:` declared alongside `required: true`); **(b)** no unknown input keys absent from `on.workflow_call.inputs` are passed; **(c)** literal values and statically typed expressions (including `fromJSON(...)` casts and `needs.*.outputs.*` widened safely to `dynamic`) match declared `string` / `boolean` / `number` types without false positives on valid stubs. | `must` |
| **FR-6** | Secret & Permission Cascade Verification | Verify across every caller→callee hop (including each hop of recursive nested `workflow_call` chains up to 10 levels, flagging cycles and depth `> 10`): **(a)** every `required: true` callee secret is supplied explicitly or via `secrets: inherit` **by its direct caller** (GitHub Actions secret passing is **non-transitive** — an outer caller's `secrets:` does not satisfy a nested callee unless forwarded per hop explicitly or via `secrets: inherit` at each hop); **(b)** undeclared explicit secrets passed to a callee are flagged; **(c)** cross-owner `secrets: inherit` is flagged as an error unless both caller and callee owners belong to a configured enterprise owner set; **(d)** each caller job's effective `permissions` (job-level if present, else workflow-level) is a superset of the callee's transitive effective `permissions` union from FR-2 (treating `write` as satisfying `read`, and flagging missing scopes or `permissions: {}` mismatches). | `must` |
| **FR-7** | Pinned-Ref & Paired-Input Consistency | Verify caller `uses:` references conform to configurable org policy rules (`policy.ref_pattern` — e.g., moving channel tags vs. SHAs, disallowing `@main`) and optional paired-input invariants (e.g., `with.central_ref` in `decision-brief.yml`, or `with.agent_ref` in `dev-lead.yml` and `add-to-project.yml`, must equal the `@<ref>` suffix on `uses:`). | `must` |
| **FR-8** | Setup-Time Expression-Context Validator (`#571` Class) | Statically flag any reusable-caller job's `with:`, `jobs.<job_id>.secrets.<secret_id>`, or top-level `run-name:` that references `${{ inputs.* }}` when the workflow's `on:` triggers include any event outside `{workflow_dispatch, workflow_call}` (e.g., `discussion`, `schedule`, `pull_request`, `push`), regardless of `if:` guards on the job — explaining the zero-job setup failure and recommending `needs.prep.outputs.*`, splitting into event-specific workflow files, or — **strictly for `type: string` callee inputs whose non-dispatch fallback is `""`** (since `null` coerces to `""`, which fails `boolean`/`number` type validation and clobbers non-empty defaults) — using `github.event.inputs.*` (noting that it is deprecated/discouraged in favor of the `inputs` context). | `must` |
| **FR-9** | Workflow Hygiene & Shell-Injection Guards | Flag: **(a)** non-reusable-call jobs missing `timeout-minutes` (or exceeding configured ceiling); **(b)** raw `${{ ... }}` interpolation of untrusted/dynamic string contexts (e.g., `github.event.issue.title`, `github.event.head_commit.message`, `inputs.*`) directly inside shell `run:` blocks instead of `env:` bindings, while exempting known safe numeric fields (such as `github.event.number` and `github.event.pull_request.number`) and exempting `github.event.action` **only when every trigger in `on:`** belongs to the verified fixed-vocabulary built-in GitHub webhook set — never when `repository_dispatch` is present (including multi-trigger workflows such as `dev-lead.yml`, where `github.event.action` is the caller-supplied custom `event_type` string and must be bound via `env:` like other dynamic strings) and never inside standalone `on: workflow_call` validation (where `github.event` is inherited from the caller); **(c)** invalid or missing `uses:` syntax and duplicate YAML keys. | `must` |
| **FR-10** | Contract Diff & Semver Bump Classifier (`workflow-lab diff`) | Compare `base` vs. `head` `CalleeContract`s and classify each delta: **breaking (`major`)** — removed/renamed input, newly `required: true` input (even when `default:` is set, since callers omitting it fail workflow setup), changing an existing optional input to `required: true` (even with `default:`), narrowed input type, removed output, newly `required: true` secret, removed or renamed secret (even optional, since callers explicitly passing the old name fail under FR-6(b)), newly required higher transitive effective permission scope (including workflow-level or nested-callee increases); **additive (`minor`)** — new optional input (`required: false` or omitted), new output, new optional secret; **compatible (`patch`)** — description changes, default-value changes on optional inputs, removing a dead `default:` from an already `required: true` input (callers must already pass it; adding one triggers FR-5(a)'s dead-default warning), and internal step changes. Emit recommended semver/channel bump. | `must` |
| **FR-11** | Downstream Consumer Blast-Radius Report | Combine `FR-10` contract diffs with a `FR-4` caller snapshot to list every affected downstream `owner/repo`, workflow file, job ID, pinned `@<ref>`, and exact breaking reason — distinguishing callers pinned to the affected channel vs. unrelated channels/SHAs. | `must` |
| **FR-12** | Multi-Format Reporting & CI Exit Codes | Emit deterministic terminal table, machine-readable `--json` (versioned schema), PR-comment `--markdown` (summarizing violations and blast radius), and `--sarif` (`2.1.0` compatible with GitHub Code Scanning). Support `--fail-on error\|warning\|breaking` with deterministic exit codes (`0` clean, `1` tool/config error, `2` findings above threshold). | `must` |
| **FR-13** | Org Policy File & Suppressions (Optional per Repo) | Load `.workflow-lab.yml` when present (the config file stays optional per repo, while the loader itself is required to support `FR-7`, `FR-9(a)`, and `FR-6(c)`) allowing repos to configure policy checks (`ref_pattern`, `paired_refs`, `enterprise_owners`, `max_timeout_minutes`, `require_top_level_permissions_empty`, rule severity) and narrow, reasoned per-file/per-rule ignores (with explicit `reason:` field required so blind silences are rejected). | `must` |
| **FR-14** | Optional Live Org Snapshot Fetcher & Action Wrapper | Provide an optional opt-in CLI flag/helper to materialize a caller YAML snapshot from GitHub REST/GraphQL (`contents: read` token only, never write) for CI jobs, plus a reusable composite GitHub Action wrapper (`workflow-lab-action`) posting/updating one sticky PR summary comment. | `should` |

## Non-Functional Requirements

- **Zero Docker & Zero Network by Default:** Core `check`, `diff`, and `extract` commands execute purely offline with no Docker daemon, no cloud runners, and no GitHub tokens required.
- **Performance:** Validate and diff a 25-repo snapshot (~150–300 workflow files) in `< 2.0s` wall-clock on a standard `ubuntu-latest` runner.
- **Determinism:** Identical YAML inputs and manifests produce byte-identical `--json` and `--markdown` outputs (sorted paths, repos, rule IDs, and line numbers).
- **Precision / False-Positive Discipline:** Dynamic GitHub expressions (`needs.*.outputs.*`, `fromJSON(...)`, `vars.*`, matrix lookups) widen to `dynamic` rather than emitting speculative type errors. Target `0` false positives across valid `combsmith` workflows.
- **Security:** Never evaluate shell code, never print secret values, reject YAML anchors/aliases causing exponential blowup (safe loader + size cap), and restrict optional snapshot fetching strictly to read-only `contents: read`.
- **License & Packaging:** MIT-licensed core with minimal dependencies (Python `3.11+` + `PyYAML` for the `pocs/workflow-lab/` spike; packaged cleanly via `pyproject.toml`).

## Success Metrics

| Metric | Baseline (2026-12-26) | POC Graduation Target |
|---|---|---|
| **Valid-fleet false positives** | N/A | `0` false-positive errors across all 14 valid caller stubs in `combsmith/incubator` (12 calling `.github`, 2 calling `.github-private`) and all 22 central reusable callees (18 `*-reusable.yml` in `combsmith/.github` plus 4 in `combsmith/.github-private`) |
| **Seeded defect recall (`pytest` corpus)** | Caught only by manual `.bats` scripts or post-merge failures | `100%` recall on seeded cases: `#571` (`inputs.*` in multi-event `with:`, `jobs.<job_id>.secrets.<secret_id>`, and top-level `run-name:`), `#90` (unquoted `: ` in `run:`), missing `required: true` input (including one that also sets a `default:`, plus flagging the dead `default:`), unknown input, type mismatch, undeclared/missing secret (including non-transitive nested-callee secret forwarding and cross-owner `secrets: inherit`), narrowed caller permission (including against callee workflow-level and transitive nested-callee permissions), `central_ref` / `agent_ref` mismatch, missing `timeout-minutes`, shell-interpolated `${{ }}` (including `github.event.action` on `repository_dispatch`, multi-trigger workflows containing `repository_dispatch`, and standalone `on: workflow_call` callees), and breaking callee diff (including a newly `required: true` input even with `default:` and removing or renaming even an optional secret); plus no truncation on a valid nested `workflow_call` chain deeper than 4 levels (up to 10) and explicit failures on cycles and depth `> 10` |
| **`.bats` consolidation in `combsmith/incubator`** | 20 `.bats` files (217 `@test` checks, 3,147 lines) | Subsumes/replaces **>= 5** hand-written `.bats` contract-check files (or **>= 40** contract `@test` assertions) without losing coverage |
| **Real defect caught in shadow/PR runs** | Detected post-merge by Fleet Monitor / compliance issues | Catches **>= 1** real breaking contract mismatch, permission shortfall, channel-ref drift, or `#571`-class trap on `combsmith/.github` or `combsmith/incubator` before propagation |
| **Side-by-side delta vs. incumbents** | Assumed in brief | Documented benchmark proving unique catches vs. `rhysd/actionlint` + `zizmorcore/zizmor` on the same fixture suite |
| **Runtime & quality bar** | N/A | `< 2.0s` on 25-repo snapshot, `>= 85%` test coverage, clean lint & type checks |

## Scope & Non-Goals

**In Scope (v1):**
- Static YAML parsing, callee contract extraction (`on.workflow_call`), caller invocation parsing.
- Single-repo and offline multi-repo manifest contract verification (inputs, outputs, secrets, permission cascades, paired ref pins).
- Static expression-context validation (`#571`), `#90` scalar checks, `timeout-minutes`, shell `${{ }}` interpolation guards.
- `base` vs. `head` contract diffing, semver bump recommendation, downstream blast-radius reporting.
- Terminal table, `--json`, `--markdown`, and `--sarif` (`2.1.0`) outputs + optional `.workflow-lab.yml` policy config + optional read-only snapshot fetcher.

**Explicit Non-Goals (Out of Scope for v1):**
- **Runtime workflow execution / Docker emulation** (explicitly deferred from Discussion #98's 2026-08-31 weekly update — use `nektos/act` or canary branches for runtime tests).
- **Re-implementing `shellcheck`, general bash AST linting, or full security scanning** (pair with `actionlint` and `zizmor`).
- **Auto-modifying caller repos, auto-opening `standards-sync` PRs, or writing/updating `actions.lock` files** (read-only analysis only; GitHub's `gh actions-lock` handles SHA locking).
- **Validating non-GitHub CI formats** (GitLab CI, CircleCI, Buildkite) or third-party JS/TS `action.yml` unit testing (`github/local-action`).
- **Calling LLMs in the core verification path** (100% deterministic static analysis).

## Open Questions

1. **Python `3.11+` vs. Go:** POC starts in Python `3.11+` + `PyYAML` to match `incubator`'s CI toolchain; revisit Go only if standalone binary startup time or `actionlint` library reuse justifies the rewrite.
2. **Nested `workflow_call` 50-unique-workflows cap:** Recursive nested callee→callee traversal (up to GitHub Actions' 10-workflow-level limit, with cycle detection, depth `> 10` failure, transitive effective-permission union, per-hop non-transitive secret checks, and cross-owner `secrets: inherit` checks) is **committed to v1** (see FR-2, FR-6). Open question for implementation: should v1 enforce GitHub Actions' 50-unique-workflows-per-run cap as a hard error or a configurable policy warning during static analysis (since conditional branches may execute fewer unique workflows than the static call graph contains)?
3. **Inline suppression comments vs. policy file:** Should v1 allow inline YAML comments or strictly centralize ignores in `.workflow-lab.yml` (easier to audit and review in PRs)?
4. **Snapshot freshness SLA:** In central `combsmith/.github` PRs, should the caller snapshot be regenerated nightly via scheduled workflow, on push to callers, or fetched on demand with a short-lived `contents: read` App token?
5. **Graduation destination:** Standalone `combsmith/workflow-lab` repository vs. contributing cross-repo contract / `#571` rules upstream to `rhysd/actionlint` or `suzuki-shunsuke/ghalint` once internal value is proven.

## Assumptions

1. `combsmith`'s central `workflow_call` definitions and caller stubs reflect realistic multi-repo reusable-workflow patterns (`fromJSON` casts, `needs.prep.outputs.*` bridges, `secrets: inherit`, moving channel tags, paired `central_ref` / `agent_ref` inputs).
2. An offline snapshot manifest updated regularly (or fetched read-only at CI time) provides sufficient caller visibility for accurate blast-radius reporting without granting write permissions.
3. Conservative `dynamic` widening for complex GitHub expressions preserves `>= 90%` of real contract bugs while holding valid-stub false positives at `0` `[ASSUMPTION — target trade-off to validate on the POC fixture corpus]`.
4. Maintainers already run (or can run) `actionlint` / `zizmor` / `actions.lock` alongside WorkflowLab, so keeping WorkflowLab focused on contracts, `#571`/`#90` traps, and blast radius maximizes leverage without duplicating incumbents.
