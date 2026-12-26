# AgentFirewall POC (`pocs/agent-firewall/`)

Zero-secret 4-layer defense-in-depth hardening harness for GitHub Actions AI-agent workflows (`FR-1`–`FR-14`, [prd.md](../../ideas/agent-firewall/prd.md)).

## Architecture

1. **Layer 1 (`workflow_audit.py`):** Static workflow privilege-separation auditor across `.yml` and `.yaml` files with GitHub `permissions:` replacement semantics (never unioned), sensitive secret detection (`secrets: inherit`, `GH_PAT*`, `*APP_PRIVATE_KEY`), split-trust clean-checkout & writable-script checks, FR-3 checks (`${{ github.event.* }}` in `run:`, `pull_request_target` head checkout, `allowed_non_write_users: "*"`, shared untrusted→release caches), and expiring external waivers (`.github/agent-firewall-waivers.yml`).
2. **Layer 2 (`normalizer.py`, `scanner.py`):** Pre-parse `2 MiB` raw cap + `256 KiB` per-field cap (quarantines outright, never truncates), canonical extraction across all 9 supported GitHub events plus `external_data_feed`, HTTPS-only `GET /repos/{owner}/{repo}/pulls/{number}` creator resolution (empty `pull_requests` binds to `external_data_feed`, never git commit headers/`sender`), `NFKC` + unconditional stripping of invisible Unicode (`Cf`, bidi, zero-width, Tags, Variation Selectors) and closed/unclosed HTML comments in both `audit` and `enforce` modes, delimiter neutralization + `secrets.token_hex(16)` nonce envelope, and linear-time regex scoring over normalized text + extracted hidden comments/metadata.
3. **Layer 3 (`trust_gate.py`):** Strict human login validation (`^[A-Za-z0-9][A-Za-z0-9-]*$`), deduplicated `GET /collaborators/{author}/permission` (ignoring `author_association`; `4xx`/`404`/`5xx`/timeout fail closed), explicit bot allowlist rejecting `[bot]`/`[beta]` spoofing, and 5-tier total-order policy matrix (`trusted_maintainer > verified_bot > external_contributor > unknown_bot > external_data_feed`; `invoke_sanitized < read_only_only < skip < quarantine`, forbidding `external_data_feed -> invoke_sanitized`). Default `mode: enforce` writes secret-safe JSON quarantine records (SHA-256 + rule IDs only).
4. **Layer 4 (`scanner.Classifier`):** Optional pluggable Protocol (`classifier.enabled: false` by default). When enabled on `ambiguous` verdicts, missing credentials, timeouts, or API errors fail closed in `mode: enforce`.

## CLI Usage

```bash
cd pocs/agent-firewall

# Layer 1: audit repo workflows with external expiring waivers
python3 . audit-workflows \
  --workflows-dir ../../.github/workflows \
  --waivers ../../.github/agent-firewall-waivers.yml

# Layers 2-4: normalize, scan, and trust-gate an event JSON or external feed
python3 . scan-payload \
  --event /path/to/event.json \
  --event-name issues \
  --repo combsmith/incubator \
  --mode enforce \
  --sanitized-path sanitized.txt \
  --report-path report.json

# Layer 3: check a single actor against bot allowlist / collaborator API
python3 . check-actor --actor dependabot[bot] --actor-type Bot --repo combsmith/incubator

# Eval: run zero-PII benign + 8-family adversarial corpus
python3 . eval --corpus corpus/fixtures.jsonl --policy policy.default.yml
```

## Phase 0 Audit Table (`combsmith/incubator` 7 Agent Workflows)

Pure-bash dispatcher `initiative-driver.yml` is excluded from the 7-agent count per `prd.md`.

| Workflow | Agent Job | Effective Permissions | Secrets Passed | Layer 1 Findings | Status / Waiver |
|----------|-----------|-----------------------|----------------|------------------|-----------------|
| `persona-mention.yml` | `persona-mention` | `contents: read`, `issues: read`, `pull-requests: read` | `secrets: inherit` | `agent-write-secret` | Waived (`af-waive-persona-mention-secrets`, expires `2027-06-30`) |
| `pr-review-mention.yml` | `pr-review-mention` | `pull-requests: write` | `secrets: inherit` | `agent-write-permission`, `agent-write-secret` | Waived (`af-waive-pr-review-mention-*`, expires `2027-06-30`) |
| `pr-auto-review.yml` | `pr-auto-review` | `pull-requests: read`, `checks: read`, `actions: read` | `GH_PAT_WORKFLOWS` | `agent-write-secret` | Waived (`af-waive-pr-auto-review-secrets`, expires `2027-06-30`) |
| `feature-ideation.yml` | `ideate` | `contents/issues/pull-requests/actions: read`, `discussions: write`, `id-token: write` | `CLAUDE_CODE_OAUTH_TOKEN` | `agent-write-permission` | Waived (`af-waive-feature-ideation-perm`, expires `2027-06-30`) |
| `decision-brief.yml` | `decision-brief` | `{}` (inherited from top-level) | `secrets: inherit` | `agent-write-secret` | Waived (`af-waive-decision-brief-secrets`, expires `2027-06-30`) |
| `dev-lead.yml` | `dev-lead` | `contents/pull-requests/issues: write`, `actions/checks/statuses: read` | `secrets: inherit` | `agent-write-permission`, `agent-write-secret` | Waived (`af-waive-dev-lead-*`, expires `2027-06-30`) |
| `demand-radar-signal.yml` | `analyst` | `contents: read` (clean-checkout `post-signals` gate holds `discussions: write`) | None (`GITHUB_TOKEN` + `CLAUDE_CODE_OAUTH_TOKEN`) | `split-trust-writable-script` (error), `allowed-non-write-users-wildcard` (warning) | Waived (`af-waive-demand-radar-analyst-script`, expires `2027-06-30`); wildcard warning retained |

> Note: Thin-caller stubs (`uses: ...-reusable.yml@...`) are synced verbatim from `combsmith/.github` and cannot carry inline waivers or `steps:`. Runtime `mode: enforce` blocking and `sanitized_path` consumption for those callers require follow-on wiring inside the central reusable workflows.
