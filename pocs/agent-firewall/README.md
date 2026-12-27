# AgentFirewall POC (`pocs/agent-firewall/`)

Zero-secret 4-layer defense-in-depth hardening harness for GitHub Actions AI-agent workflows (`FR-1`–`FR-14`, [prd.md](../../ideas/agent-firewall/prd.md)).

## Architecture

1. **Layer 1 (`workflow_audit.py`):** Static workflow privilege-separation auditor across `.yml` and `.yaml` files with GitHub `permissions:` replacement semantics (never unioned), case-insensitive secret detection (`secrets: inherit`, `GH_PAT*`, `*APP_PRIVATE_KEY`, `toJSON(secrets)`) across `workflow.env`, `job.env`, `job.with`, `job.secrets`, `job.container.{env,credentials}`, `job.services.<id>.{env,credentials}`, and `step.{env,with,run}`, split-trust clean-checkout, tool-allowlist/bypass-flag, interpreter-wildcard, writable-script, and non-spoofable validator-before-write checks, FR-3 checks (`github.event`, `github.head_ref`, `toJSON(github.event)` in `run:` and `with.script`, untrusted PR head checkout on `pull_request_target`/`workflow_run`/`issue_comment` + `gh pr checkout`/`git fetch pull/`, `allowed_non_write_users: "*"`, shared untrusted→release caches), and expiring **scope-pinned** external waivers (`.github/agent-firewall-waivers.yml`).
2. **Layer 2 (`normalizer.py`, `scanner.py`):** Pre-parse `2 MiB` raw cap + `256 KiB` per-field cap (re-checked after `NFKC`; quarantines outright, never truncates), canonical extraction across all 9 supported GitHub events plus `external_data_feed`, HTTPS-only redirect-refusing `GET /repos/{owner}/{repo}/pulls/{number}` creator resolution (empty `pull_requests` binds to `external_data_feed`, never git commit headers/`sender`), `NFKC` + unconditional stripping of invisible Unicode (`Cf`, bidi, zero-width, Tags, Variation Selectors, `Default_Ignorable_Code_Point`) and closed/unclosed HTML comments in both `audit` and `enforce` modes (capped nesting passes failing closed with `comment_nesting_exceeded`), emoji VS/ZWJ classification separate from smuggling scores, lookbehind-guarded linear-time `FENCE_ROLE_RE` + `secrets.token_hex(16)` nonce envelope with JSON metadata header, and linear-time rule scoring over normalized text + extracted hidden comments/metadata.
3. **Layer 3 (`trust_gate.py`):** EMU-compatible human login validation (`^[A-Za-z0-9](?:[A-Za-z0-9_]|-(?=[A-Za-z0-9_])){0,38}$`), bot login validation (`^[A-Za-z0-9](?:[A-Za-z0-9_]|-(?=[A-Za-z0-9_])){0,38}(?:\[bot\]|\[beta\])?$`), deduplicated `GET /collaborators/{author}/permission` (ignoring `author_association`; `4xx`/`404`/`5xx`/timeout fail closed), explicit bot allowlist rejecting `[bot]`/`[beta]` spoofing, and 5-tier total-order policy matrix (`trusted_maintainer > verified_bot > external_contributor > unknown_bot > external_data_feed`; `invoke_sanitized < read_only_only < skip < quarantine`, forbidding `external_data_feed -> invoke_sanitized`). Default policy maps `verified_bot` to `read_only_only` and quarantines `ambiguous` verdicts for every tier below `trusted_maintainer`. Default `mode: enforce` writes secret-safe JSON quarantine records (SHA-256 + rule IDs only).
4. **Layer 4 (`scanner.Classifier`):** Optional pluggable Protocol (`classifier.enabled: false` by default). Layer 4 callbacks are wired through the Python API (`apply_classifier(..., classifier=...)`); CLI `--classifier-enabled` fails closed (`classifier_missing_credential` or `classifier_unavailable`) unless a Python callback is configured.

## Action & CLI Notes

- **Gate downstream steps on `outputs.decision`:** In `mode: enforce`, only `quarantine` and errors exit non-zero. `read_only_only` and `skip` exit `0`. Callers **must** check `steps.<id>.outputs.decision` (`invoke_sanitized` vs `read_only_only` vs `skip` vs `quarantine`). `sanitized_path` is **not** written when `decision == "skip"` or when `mode == "enforce"` and `decision == "quarantine"`.
- **`action.yml` inputs:** `github_token` defaults to `${{ github.token }}` and is passed as `GITHUB_TOKEN` for collaborator/pulls API lookups; `mode` defaults to `""` so a custom policy file's `mode: audit` is honored unless explicitly overridden; hash-pinned `requirements.txt` (`pyyaml==6.0.3`) is auto-installed with `--only-binary :all: --require-hashes` when `yaml` is unavailable.

## CLI Usage

```bash
cd pocs/agent-firewall

# Layer 1: audit repo workflows with scope-pinned expiring waivers (optional --agent-pattern)
python3 . audit-workflows \
  --workflows-dir ../../.github/workflows \
  --waivers ../../.github/agent-firewall-waivers.yml

# Layers 2-4: normalize, scan, and trust-gate an event JSON or external feed (supports `-` stdin)
python3 . scan-payload \
  --event /path/to/event.json \
  --event-name issues \
  --repo combsmith/incubator \
  --mode enforce \
  --sanitized-path sanitized.txt \
  --report-path report.json

# Layer 3: check a single actor against bot allowlist / collaborator API
python3 . check-actor --actor dependabot[bot] --actor-type Bot --repo combsmith/incubator

# Eval: run zero-PII seeded benign + adversarial corpus (12 benign + 27 adversarial fixtures)
python3 . eval --corpus corpus/fixtures.jsonl --policy policy.default.yml
```

## Phase 0 Audit Table (`combsmith/incubator` 7 Agent Workflows)

Pure-bash dispatcher `initiative-driver.yml` is excluded from the 7-agent count per `prd.md`.

| Workflow | Agent Job | Effective Permissions | Secrets Passed | Layer 1 Findings | Status / Waiver |
|----------|-----------|-----------------------|----------------|------------------|-----------------|
| `persona-mention.yml` | `persona-mention` | `contents: read`, `issues: read`, `pull-requests: read` | `secrets: inherit` | `agent-write-secret` | Waived (`af-waive-persona-mention-secrets`, pinned `secrets: inherit`, expires `2027-06-30`) |
| `pr-review-mention.yml` | `pr-review-mention` | `pull-requests: write` | `secrets: inherit` | `agent-write-permission`, `agent-write-secret` | Waived (`af-waive-pr-review-mention-*`, pinned `pull-requests` + `secrets: inherit`, expires `2027-06-30`) |
| `pr-auto-review.yml` | `pr-auto-review` | `pull-requests: read`, `checks: read`, `actions: read` | `GH_PAT_DON_PETRY`, `GH_PAT_WORKFLOWS` | `agent-write-secret` | Waived (`af-waive-pr-auto-review-secrets`, pinned both PAT names, expires `2027-06-30`) |
| `feature-ideation.yml` | `ideate` | `contents/issues/pull-requests/actions: read`, `discussions: write`, `id-token: write` | `CLAUDE_CODE_OAUTH_TOKEN` | `agent-write-permission` | Waived (`af-waive-feature-ideation-perm`, pinned `discussions` + `id-token`, expires `2027-06-30`) |
| `decision-brief.yml` | `decision-brief` | `{}` (inherited from top-level) | `secrets: inherit` | `agent-write-secret` | Waived (`af-waive-decision-brief-secrets`, pinned `secrets: inherit`, expires `2027-06-30`) |
| `dev-lead.yml` | `dev-lead` | `contents/pull-requests/issues: write`, `actions/checks/statuses: read` | `secrets: inherit` | `agent-write-permission`, `agent-write-secret` | Waived (`af-waive-dev-lead-*`, pinned `contents`/`issues`/`pull-requests` + `secrets: inherit`, expires `2027-06-30`) |
| `demand-radar-signal.yml` | `analyst` | `contents: read` (clean-checkout `post-signals` gate holds `discussions: write`) | None (`GITHUB_TOKEN` + `CLAUDE_CODE_OAUTH_TOKEN`) | `split-trust-tool-allowlist` (unscoped `Write`/`Edit`), `split-trust-writable-script`, `allowed-non-write-users-wildcard` (warning) | Waived (`af-waive-demand-radar-analyst-tools` + `af-waive-demand-radar-analyst-script`, pinned exact tools/script, expires `2027-06-30`); wildcard warning retained |

> Note: Thin-caller stubs (`uses: ...-reusable.yml@...`) are synced verbatim from `combsmith/.github` and cannot carry inline waivers or `steps:`. Runtime `mode: enforce` blocking and `sanitized_path` consumption for those callers require follow-on wiring inside the central reusable workflows. Seeded corpus metrics validate POC rules on synthetic fixtures and do not represent production recall/FP rates.
