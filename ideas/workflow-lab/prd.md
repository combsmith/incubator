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
- **P1 — Platform / CI Maintainer (Primary):** Owns a central `.github` repository (e.g., `combsmith/.github` with 18 `*-reusable.yml` workflows) serving 5–50+ caller repos. Wants to know before merging a callee PR which callers would break and whether the change requires a major/minor/patch channel move.
- **P2 — Caller-Repo Maintainer / AI Coding Agent:** Edits thin workflow stubs (e.g., `combsmith/incubator`'s 14 reusable callers). Wants instant local/CI feedback if an input, secret, permission, channel pin, or `#571` expression breaks the callee contract.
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
| **FR-2** | Callee Contract Extraction (`on.workflow_call`) | Extract each reusable workflow's `on.workflow_call.inputs` (name, `type`, `required`, `default` presence), `outputs` (name, `value` reference validity against `jobs.<id>.outputs.<key>`), `secrets` (name, `required`), effective `permissions` union (computed across each callee job using its job-level `permissions` override when present, otherwise the callee's workflow-level `permissions` declaration), `runs-on` labels, and optional channel metadata into a canonical JSON `CalleeContract` schema (`workflow-lab extract`). | `must` |
| **FR-3** | Caller Invocation Extraction | Extract every reusable job (`uses:` referencing local `./...` or remote `owner/repo/.github/workflows/<file>@<ref>`), its `with:` keys/values (preserving raw `${{ }}` ASTs and inferred literal types), `secrets:` (`inherit` vs. explicit map), job- and top-level `permissions:`, top-level `on:` event triggers, and `if:` guards into canonical `CallerInvocation` records. | `must` |
| **FR-4** | Offline Multi-Repo Snapshot Manifest | Support validating a single repo, a pair of local checkouts, or an offline `workflow-lab.yaml` manifest mapping `owner/repo` → local directory path (e.g., checked-out snapshot bundle of 25+ caller repos), with zero network calls or tokens required by default. | `must` |
| **FR-5** | Input Type, Required & Unknown Matching | For every caller↔callee match, verify: **(a)** all `required: true` callee inputs without defaults are provided; **(b)** no unknown input keys absent from `on.workflow_call.inputs` are passed; **(c)** literal values and statically typed expressions (including `fromJSON(...)` casts and `needs.*.outputs.*` widened safely to `dynamic`) match declared `string` / `boolean` / `number` types without false positives on valid stubs. | `must` |
| **FR-6** | Secret & Permission Cascade Verification | Verify: **(a)** every `required: true` callee secret is supplied explicitly or via `secrets: inherit`; **(b)** undeclared explicit secrets passed to a callee are flagged; **(c)** each caller job's effective `permissions` (job-level if present, else workflow-level) is a superset of the callee's required effective `permissions` union from FR-2 (treating `write` as satisfying `read`, and flagging missing scopes or `permissions: {}` mismatches). | `must` |
| **FR-7** | Pinned-Ref & Paired-Input Consistency | Verify caller `uses:` references conform to configurable org policy rules (`policy.ref_pattern` — e.g., moving channel tags vs. SHAs, disallowing `@main`) and optional paired-input invariants (e.g., `with.central_ref` must equal the `@<ref>` suffix on `uses:`, matching `combsmith`'s `decision-brief.yml` and `dev-lead.yml` convention). | `must` |
| **FR-8** | Setup-Time Expression-Context Validator (`#571` Class) | Statically flag any reusable-caller job's `with:` (or top-level `run-name:`) that references `${{ inputs.* }}` when the workflow's `on:` triggers include any event outside `{workflow_dispatch, workflow_call}` (e.g., `discussion`, `schedule`, `pull_request`, `push`), regardless of `if:` guards on the job — explaining the zero-job setup failure and recommending `needs.prep.outputs.*`, splitting into event-specific workflow files, or using `github.event.inputs.*` (with a note that it is deprecated/discouraged in favor of the `inputs` context). | `must` |
| **FR-9** | Workflow Hygiene & Shell-Injection Guards | Flag: **(a)** non-reusable-call jobs missing `timeout-minutes` (or exceeding configured ceiling); **(b)** raw `${{ ... }}` interpolation of untrusted/dynamic string contexts (e.g., `github.event.issue.title`, `github.event.head_commit.message`, `inputs.*`) directly inside shell `run:` blocks instead of `env:` bindings, while exempting known safe numeric fields (such as `github.event.number` and `github.event.pull_request.number`) and exempting `github.event.action` strictly for built-in GitHub webhook triggers with a verified fixed action vocabulary — explicitly excluding `repository_dispatch` (where `github.event.action` is the caller-supplied custom `event_type` string and must be bound via `env:` like other dynamic strings); **(c)** invalid or missing `uses:` syntax and duplicate YAML keys. | `must` |
| **FR-10** | Contract Diff & Semver Bump Classifier (`workflow-lab diff`) | Compare `base` vs. `head` `CalleeContract`s and classify each delta: **breaking (`major`)** — removed/renamed input, newly `required: true` input without default, removing a `default` from an already `required: true` input, narrowed input type, removed output, newly `required: true` secret, removed or renamed secret (even optional, since callers explicitly passing the old name fail under FR-6(b)), newly required higher effective permission scope (including workflow-level increases); **additive (`minor`)** — new optional input (or required with default), new output, new optional secret; **compatible (`patch`)** — description changes, default-value changes on optional inputs or non-removal default updates, and internal step changes. Emit recommended semver/channel bump. | `must` |
| **FR-11** | Downstream Consumer Blast-Radius Report | Combine `FR-10` contract diffs with a `FR-4` caller snapshot to list every affected downstream `owner/repo`, workflow file, job ID, pinned `@<ref>`, and exact breaking reason — distinguishing callers pinned to the affected channel vs. unrelated channels/SHAs. | `must` |
| **FR-12** | Multi-Format Reporting & CI Exit Codes | Emit deterministic terminal table, machine-readable `--json` (versioned schema), PR-comment `--markdown` (summarizing violations and blast radius), and `--sarif` (`2.1.0` compatible with GitHub Code Scanning). Support `--fail-on error\|warning\|breaking` with deterministic exit codes (`0` clean, `1` tool/config error, `2` findings above threshold). | `must` |
| **FR-13** | Optional Org Policy File & Suppressions | Load optional `.workflow-lab.yml` allowing repos to configure policy checks (`ref_pattern`, `paired_refs`, `max_timeout_minutes`, `require_top_level_permissions_empty`, rule severity) and narrow, reasoned per-file/per-rule ignores (with explicit `reason:` field required so blind silences are rejected). | `should` |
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
| **Valid-fleet false positives** | N/A | `0` false-positive errors across all 14 valid caller stubs in `combsmith/incubator` and all 20 reusable callees (18 `*-reusable.yml` in `combsmith/.github` plus 2 in `combsmith/.github-private`) |
| **Seeded defect recall (`pytest` corpus)** | Caught only by manual `.bats` scripts or post-merge failures | `100%` recall on seeded cases: `#571` (`inputs.*` in multi-event `with:`), `#90` (unquoted `: ` in `run:`), missing required input, unknown input, type mismatch, undeclared/missing secret, narrowed caller permission (including against callee workflow-level permissions), `central_ref` mismatch, missing `timeout-minutes`, shell-interpolated `${{ }}` (including `github.event.action` on `repository_dispatch`), and breaking callee diff (including removing a `default` from an already `required: true` input and removing or renaming even an optional secret); plus no truncation on a valid nested `workflow_call` chain deeper than 4 levels (up to 10) |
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
2. **Transitive reusable workflows (nested `workflow_call`):** Plan to resolve nested callee→callee chains (up to GitHub Actions' limit of 10 workflow levels, with cycle detection, and include a valid fixture chain deeper than 4 levels so nested input/secret checks are not silently truncated) for permission-union and input/secret verification in v1 or an immediate v1.x fast-follow; capping at depth 1 leaves a significant blind spot for complex platform setups.
3. **Inline suppression comments vs. policy file:** Should v1 allow inline YAML comments or strictly centralize ignores in `.workflow-lab.yml` (easier to audit and review in PRs)?
4. **Snapshot freshness SLA:** In central `combsmith/.github` PRs, should the caller snapshot be regenerated nightly via scheduled workflow, on push to callers, or fetched on demand with a short-lived `contents: read` App token?
5. **Graduation destination:** Standalone `combsmith/workflow-lab` repository vs. contributing cross-repo contract / `#571` rules upstream to `rhysd/actionlint` or `suzuki-shunsuke/ghalint` once internal value is proven.

## Assumptions

1. `combsmith`'s central `workflow_call` definitions and caller stubs reflect realistic multi-repo reusable-workflow patterns (`fromJSON` casts, `needs.prep.outputs.*` bridges, `secrets: inherit`, moving channel tags, paired `central_ref` inputs).
2. An offline snapshot manifest updated regularly (or fetched read-only at CI time) provides sufficient caller visibility for accurate blast-radius reporting without granting write permissions.
3. Conservative `dynamic` widening for complex GitHub expressions preserves `>= 90%` of real contract bugs while holding valid-stub false positives at `0` `[ASSUMPTION — target trade-off to validate on the POC fixture corpus]`.
4. Maintainers already run (or can run) `actionlint` / `zizmor` / `actions.lock` alongside WorkflowLab, so keeping WorkflowLab focused on contracts, `#571`/`#90` traps, and blast radius maximizes leverage without duplicating incumbents.
