# WorkflowLab (`pocs/workflow-lab`)

Offline static contract verifier for GitHub Actions reusable workflows (`on.workflow_call`) and their cross-repo caller stubs. Zero Docker, zero secrets, and zero network calls by default.

## Quickstart

Run from `pocs/workflow-lab/` (Python `3.11+` + `PyYAML==6.0.3`):

```bash
# Single repository check
python3 . check /path/to/repo --format terminal

# Offline multi-repo snapshot check (FR-4)
python3 . check --manifest workflow-lab.yaml --policy .workflow-lab.yml --format sarif

# Extract canonical CalleeContract JSON (FR-2); with --manifest, resolves nested callees while scoping output/diagnostics to TARGET
python3 . extract /path/to/central-repo --repo combsmith/.github --format json

# Diff base vs. head callee contracts with downstream blast radius (FR-10, FR-11)
python3 . diff /path/to/base-repo /path/to/head-repo \
  --repo combsmith/.github \
  --manifest workflow-lab.yaml \
  --channel dev-lead/v1-stable \
  --format markdown \
  --fail-on breaking
```

### Exit Codes

| Code | Meaning |
|---|---|
| `0` | Clean (no findings above `--fail-on` threshold) |
| `1` | Tool or configuration error (missing file, empty workflow directory, invalid manifest/policy, blind ignore without `reason:`) |
| `2` | Contract, rule, or breaking-change violations above `--fail-on` (`error` \| `warning` \| `breaking`) |

### Output Formats (`--format`)

- `terminal` — aligned human-readable summary table
- `json` — versioned (`schema_version: "1.0"`), byte-deterministic sorted JSON
- `markdown` — deterministic PR-comment summary table (including blast radius for `diff`)
- `sarif` — SARIF `2.1.0` (`https://json.schemastore.org/sarif-2.1.0.json`) for GitHub Code Scanning

## Configuration

### Offline Snapshot Manifest (`workflow-lab.yaml`)

```yaml
repos:
  combsmith/.github: ./snapshots/dot-github
  combsmith/.github-private: ./snapshots/dot-github-private
  combsmith/incubator: .
```

### Optional Policy File (`.workflow-lab.yml`)

```yaml
ref_pattern: "^[a-z0-9-]+/v[0-9]+-(stable|next)$"
disallow_refs: [main, master]
paired_refs:
  - input: central_ref
    workflows: ["decision-brief.yml"]
  - input: agent_ref
    workflows: ["dev-lead.yml", "add-to-project.yml"]
enterprise_owners: [combsmith]
max_timeout_minutes: 60
require_top_level_permissions_empty: true
ignore_unresolved_callees: false
skip_unresolved_owners: []
rule_severity:
  WL022: warning
ignores:
  - file: ".github/workflows/legacy.yml"
    rule: "WL022"
    reason: "Migrating to bounded timeout in follow-up PR"
```

Every `ignores` entry requires a non-empty `reason:`; blind silences exit with code `1`.

## Rule Reference

| Rule | Default | Scope |
|---|---|---|
| `WL001` | `error` | YAML syntax error, duplicate keys, file-size cap, alias/merge-key blowup guard |
| `WL002` | `error` | `#90` unquoted `: ` in `run:` scalar or non-string `run:` value |
| `WL003` | `error` | Non-mapping top-level doc, missing/empty `jobs:`, non-mapping job definition |
| `WL004` | `error`/`warning` | `on.workflow_call.outputs.<key>.value` reads a missing job or job output (every `jobs.*` reference in every `${{ }}` span is checked, so `a \|\| b` and `v${{ ... }}` forms pass); `warning` when the value never reads the `jobs` context |
| `WL010` | `error` | Invalid or missing reusable `uses:` syntax at job level (rejects local `./`/`../` with `@ref` or `..`, and remote `.`/`..` owner/repo) |
| `WL011` | `error` | Missing `required: true` callee input (enforced even when `default:` is set) |
| `WL012` | `error` | Static input type mismatch (widens `fromJSON`, `needs.*`, `vars.*`, `matrix.*` to `dynamic`) |
| `WL013` | `error` | Unknown input passed in `with:` |
| `WL014` | `error` | Cycle in nested `workflow_call` graph |
| `WL015` | `error` | Nested `workflow_call` depth exceeds GitHub Actions limit (`10`) |
| `WL016` | `error` | Unresolved callee workflow in active snapshot |
| `WL017` | `error` | Missing `required: true` callee secret on direct caller→callee hop (non-transitive) |
| `WL018` | `error` | Undeclared explicit secret passed to callee |
| `WL019` | `error` | Cross-owner `secrets: inherit` outside `policy.enterprise_owners` |
| `WL020` | `error` | Caller effective `permissions` shortfall vs. callee transitive effective permissions |
| `WL021` | `error` | Disallowed/non-matching `uses:` ref or paired input mismatch (`central_ref`, `agent_ref`) |
| `WL022` | `warning` | Missing `timeout-minutes` on non-reusable job, invalid static value, or exceeding `max_timeout_minutes` (skips dynamic `${{ ... }}` expressions) |
| `WL023` | `error` | `#571` setup-time `${{ inputs.* }}` in `with:`, `secrets:`, or `run-name:` with non-input triggers (quote-aware span scanner handles `format('{{...}}', ...)`) |
| `WL024` | `error`/`warning` | Raw `${{ ... }}` interpolation in shell `run:` (quote-aware scanner; catches bare `github`, `github.*`, and `inputs.*`; exempts safe numeric refs; exempts `github.event.action` only when every trigger is fixed-vocabulary built-in — never `repository_dispatch` or `workflow_call`) |
| `WL025` | `warning` | Dead `default:` declared alongside `required: true` on callee input |
| `WL026` | `error` | Top-level `permissions:` is not `{}` when `require_top_level_permissions_empty: true` |

## `.bats` Consolidation Mapping (`combsmith/incubator`)

WorkflowLab subsumes the contract, hygiene, and YAML-safety assertions currently duplicated across 7 hand-written `.bats` suites in `combsmith/incubator` (64+ `@test` assertions; repo-specific cron/prose/name checks stay in repo policy):

| Existing `.bats` Suite | Replaced Checks | WorkflowLab Rules / Policy |
|---|---|---|
| `tests/workflows-yaml-valid.bats` (6 tests) | Valid YAML mapping, non-empty `jobs:`, non-mapping job, `#90` unquoted `: ` in `run:` | `WL001`, `WL002`, `WL003` |
| `tests/ci-job-timeout-backstop.bats` (10 tests) | Job-level `timeout-minutes` presence/bounds, duplicate-key check | `WL001`, `WL022` + `max_timeout_minutes` |
| `tests/decision-brief-workflow.bats` (16 tests) | Top-level `permissions: {}`, channel pin (not `@main`/SHA), `central_ref` == `uses:` ref, `#571` avoidance | `WL021`, `WL023`, `WL026` |
| `tests/dev-lead-workflow.bats` (10 tests) | Top-level `permissions: {}`, channel pin, `agent_ref` == `uses:` ref, required job permissions | `WL020`, `WL021`, `WL026` |
| `tests/feature-ideation-workflow.bats` (12 tests) | Top-level `permissions: {}`, channel pin, required scopes, `CLAUDE_CODE_OAUTH_TOKEN` secret wiring | `WL017`, `WL020`, `WL021`, `WL026` |
| `tests/pr-review-mention-workflow.bats` (10 tests) | Top-level `permissions: {}`, `pull-requests: write`, moving channel tag, `secrets: inherit` | `WL019`, `WL020`, `WL021`, `WL026` |
| `tests/agent-shield-workflow.bats` / `tests/dependency-audit-workflow.bats` (14 tests) | First-party reusable channel pin & contract check | `WL011`–`WL013`, `WL021` |

## Unique Catches vs. `actionlint` + `zizmor`

| Defect Class | `actionlint` | `zizmor` | WorkflowLab |
|---|---|---|---|
| Remote cross-repo `uses:` input/type/required/unknown matching (offline manifest) | No (local only) | No | Yes (`WL011`–`WL013`) |
| `required: true` with dead `default:` enforcement + warning | Partial | No | Yes (`WL011`, `WL025`) |
| Non-transitive per-hop secret checks across nested `workflow_call` up to 10 levels + cycle/depth cap | No (remote) | No | Yes (`WL014`, `WL015`, `WL017`) |
| Cross-owner `secrets: inherit` policy gate (`enterprise_owners`) | No | No | Yes (`WL019`) |
| Caller permission superset vs. callee transitive effective permissions | No | Partial (broad perms) | Yes (`WL020`) |
| Callee `base` vs. `head` breaking-change diff, semver bump, downstream blast radius | No | No | Yes (`diff`) |
| Paired `central_ref` / `agent_ref` == `@<ref>` channel pin invariants | No | No | Yes (`WL021`) |
| `#571` multi-event `${{ inputs.* }}` in `with:`, `secrets:`, and `run-name:` (ignoring `if:` guards) | Partial | No | Yes (`WL023`) |
| `github.event.action` injection check rejecting `repository_dispatch` multi-trigger & standalone `workflow_call` | No | Partial | Yes (`WL024`) |
| `#90` unquoted `: ` in `run:` diagnostic with line number | Parse error | Parse error | Yes (`WL002`) |

## Development Checks

```bash
ruff check .
ruff format --check .
mypy --ignore-missing-imports .
python3 -m pytest tests/ --cov=. --cov-report=term-missing --cov-fail-under=85
```
