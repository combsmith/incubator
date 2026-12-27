---
artifact: prd
status: final
---

# PRD — AgentFirewall (Org-Internal Hardening Harness)

- **Slug:** `agent-firewall`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/115
- **Seeded from:** `brief.md`
- **Initial Home (approved internal-tooling scope):** `pocs/agent-firewall/` (product-repo graduation deferred per `brief.md` §7 & `ideas/PACKAGE.md`)
- **Last updated:** 2026-12-27

## Vision

AI coding agents running inside GitHub Actions routinely consume untrusted external text —
issue bodies, PR descriptions, review comments, Discussion posts, and scraped reviews —
creating an active indirect prompt-injection attack surface across CI/CD pipelines.
**AgentFirewall** eliminates fragile "regex-only" theater by turning `combsmith/incubator`'s
proven split-trust pattern (`demand-radar-signal.yml` lines 292–410) and collaborator
permission gate (`feature-ideation.yml` lines 127–137) into a **4-layer, zero-secret-baseline
defense-in-depth hardening harness**: (1) an architectural privilege-separation contract
validator, (2) a deterministic payload normalizer, nonce-wrapper, and scanner, (3) an
author/bot trust-tier policy gate, and (4) an optional, default-OFF LLM classifier for
ambiguous inputs. Even when an adversarial prompt evades text detection, architectural
isolation keeps tokens, write scopes, and release caches out of reach.

## Target User & JTBD

### Personas (referenced from `brief.md`)
- **P1 — Org Maintainer / Workflow Author (`combsmith`):** owns reusable agent workflows
  and thin caller stubs across `combsmith/incubator` and sibling repos; wants CI to catch
  privilege-separation regressions automatically and block or quarantine untrusted payloads
  without configuring API secrets or fighting noisy false positives.
- **P2 — Automated Agent Operator (headless runner):** invokes read-only or gated agents
  (`analyst`, `feature-ideation`, `decision-brief`, `persona-mention`, `pr-review-mention`,
  `pr-auto-review`, `dev-lead`) using normalized, nonce-enveloped payload artifacts rather than
  raw `${{ }}` interpolated event strings.
- **P3 — Security Reviewer (Phase 0 & periodic audits):** reviews `mode: audit` telemetry,
  quarantined payload digests, contract waivers, and adversarial evaluation corpus metrics
  to decide when to flip `mode: enforce` or revisit product-repo graduation.

### Core JTBD
> When **any GitHub Actions workflow ingests untrusted event or external-feed text into an
> AI agent**, I want **hard privilege-separation checks, strict actor/bot gating, and
> deterministic payload normalization/quarantine running with zero required API secrets**,
> so I can **contain indirect prompt injection by design while keeping false-positive
> workflow disruption near zero**.

## Architecture & Layered Defense Contract

AgentFirewall is explicitly **layered** so no single brittle regex or probabilistic model
acts as the sole security boundary:

1. **Layer 1 — Architectural Privilege-Separation Contract Validator (static YAML graph):**
   Validates workflow topology alongside (not duplicating) `zizmor`, `harness-eval`, and
   `agent-shield` — ensuring model-running jobs hold minimum read-only tokens, write jobs
   execute from clean checkouts behind deterministic gates, untrusted payloads move via
   `env:`/files (never `${{ }}` shell interpolation), credentials are not persisted, and
   shared-cache / `pull_request_target` / `allowed_non_write_users: "*"` risks are caught.
2. **Layer 2 — Deterministic Payload Normalizer & Scanner (runtime pre-step, stdlib only):**
   Normalizes Unicode (`NFKC`), strips/flags invisible bidirectional overrides and zero-width
   characters, strips/flags HTML comment smuggling, neutralizes closing delimiter breakouts,
   wraps payload text in a per-run cryptographically randomized nonce envelope, and scores
   high-confidence injection patterns (instruction overrides, role hijacks, fake tool-error
   spoofing, credential/OIDC/env exfiltration). **Execution Boundary Definition:** A valid
   read-only model job (or an optional dedicated upstream firewall gate job passing `decision` +
   `sanitized_path` via artifacts/outputs) establishes an execution boundary when it holds only
   explicit read-only scopes required by the firewall lookup and read-only review task
   (`contents: read`, `pull-requests: read` for FR-4's `GET /repos/{owner}/{repo}/pulls/{number}`
   on private repos, and where needed `issues: read`, `discussions: read`, `actions: read`,
   `checks: read`, or empty `permissions: {}`) — strictly forbidding **every** `*: write` scope,
   `write-all`, and omitted `permissions:` — no `secrets: inherit` or write-capable PAT secrets, a
   restricted tool allowlist (excluding unrestricted `Bash` and arbitrary file/network operations),
   and passes all normalized inputs through the nonce-enveloped scanner before any external-API
   actions. An invalid boundary (e.g., `demand-radar-signal.yml` analyst job v1) has file-edit
   authority (`Write`/`Edit` tools) or permission to invoke executables (checked scripts),
   even if the GitHub token is read-only — such jobs require **both** an explicit
   clean-checkout split-trust gate downstream **and** either remediation (removing
   unscoped `Write`/`Edit` and model-writable script execution) or an expiring waiver
   in `.github/agent-firewall-waivers.yml` (Layer 1 FR-2).
3. **Layer 3 — Author & Trust-Tier Policy Gate (runtime REST + policy matrix):**
   Resolves author trust via `repos/{owner}/{repo}/collaborators/{author}/permission`
   (never `author_association`) plus an explicit org bot allowlist (never trusting `[bot]`
   or `[beta]` username suffixes) across both the triggering actor and all extracted content
   authors, mapping every event to the most restrictive policy action (and recording the
   minimum/least-trusted resolved tier) before any LLM job is scheduled.
4. **Layer 4 — Optional LLM Classifier (strictly opt-in, default OFF):**
   Invoked *only* when explicitly enabled, an operator supplies a model secret, *and* Layer 2
   returns an `ambiguous` score band. Layers 1–3 require **zero** LLM credentials.

**Cost / latency / evasion trade-offs across layers:**

| Layer | Required secret | Added latency | Direct API cost | Primary strength | Known limitation |
|-------|----------------|---------------|-----------------|------------------|------------------|
| **Layer 1 (Contract validator)** | None | `< 1s` local / CI [ASSUMPTION] | \$0 | Hard blast-radius containment even if prompt injection succeeds | Static topology only; cannot verify runtime code inside opaque private reusables unless run on those repos too |
| **Layer 2 (Normalizer + scanner)** | None | `< 200ms` / event [ASSUMPTION] | \$0 | Eliminates invisible smuggling & delimiter breakouts; catches known signatures deterministically | Adaptive paraphrases & benign security-discussion quotes create recall/FP trade-off |
| **Layer 3 (Trust-tier gate)** | Job `GITHUB_TOKEN` only | `< 1s` / event [ASSUMPTION] | \$0 | Stops unknown external/bot actors before LLM spin-up; applies most restrictive action across all resolved identities | Does not protect against compromised maintainer accounts or malicious content inside trusted-author PRs referencing external data |
| **Layer 4 (Optional LLM classifier)** | User-supplied model API key | `~0.5–3s` / ambiguous event [ASSUMPTION] | Per-token fee (depends on chosen model; \$0 when OFF) [ASSUMPTION] | Adds semantic detection on ambiguous paraphrases | Probabilistic; adds data egress, cost, latency, and a recursive prompt-injection target — must never bypass Layer 1 |

## Functional Requirements

| ID | Layer | Requirement (Testable) | Priority |
|----|-------|------------------------|----------|
| **FR-1** | L1 | **Workflow Privilege-Separation Audit:** Parse `.github/workflows/*.yml` **and** `.github/workflows/*.yaml` (both extensions, identical checks) and compute each job's **effective permissions** using GitHub's replacement semantics (a job-level `permissions:` block **replaces** the workflow-level block entirely, so scopes the job does not list become `none` and `permissions: {}` disables all scopes; the workflow-level block is inherited only when the job omits the key; when both job and workflow omit `permissions:`, Layer 1 **fails closed by treating effective permissions as `write-all`** — since an offline static YAML validator cannot read repository/org `default_workflow_permissions` settings — and flags any model job lacking an explicit YAML `permissions:` block unless covered by an expiring waiver; `permissions: write-all` is handled as all scopes write). Never union the two maps, so a job that explicitly restricts itself needs no waiver. Flag any job invoking a known AI agent action (configurable list, initially including `anthropics/claude-code-action` and org agent reusables) that holds **any** `*: write` scope (`contents: write`, `pull-requests: write`, `issues: write`, `discussions: write`, `packages: write`, `id-token: write`, `actions: write`, `pages: write`, `security-events: write`, etc.), `write-all`, or omitted `permissions:` — **and** flag `secrets: inherit` or write-capable PAT/App secrets (e.g., `GH_PAT*`, `APP_PRIVATE_KEY`) passed to model jobs (e.g., `decision-brief.yml`, `persona-mention.yml`, `pr-auto-review.yml`) — without an explicit, expiring waiver stored in an external file (e.g., `.github/agent-firewall-waivers.yml`, never inline in verbatim caller stubs) citing owner + reason + issue link + expiry date. Layer 1 also audits jobs running an inline AgentFirewall composite pre-step before an inline agent step to enforce the `steps.<firewall_step_id>.outputs.decision` gate required by FR-12. A downstream split-trust gate does **not** exempt a write-capable model job (a compromised model could use its own token before the gate runs); model jobs must be read-only regardless, per FR-2. | `must` |
| **FR-2** | L1 | **Split-Trust Clean-Checkout Verification:** Verify that split-trust workflows (modeled on `demand-radar-signal.yml` lines 292–410) enforce: model job (or an optional dedicated upstream firewall gate job passing `decision` + `sanitized_path` via artifacts/outputs) effective `permissions` restricted strictly to explicit read-only scopes required by the firewall lookup and read-only review task (`contents: read`, `pull-requests: read` for FR-4's `GET /repos/{owner}/{repo}/pulls/{number}` on private repos, and where needed `issues: read`, `discussions: read`, `actions: read`, `checks: read`, or empty `{}` — strictly forbidding **every** `*: write` scope, `write-all`, and omitted `permissions:`), no unwaived `secrets: inherit` or write-capable PAT/App secrets (`GH_PAT*`, `APP_PRIVATE_KEY`), an explicit tool allowlist on untrusted-input model jobs (e.g., `--allowedTools`) excluding unrestricted `Bash`, arbitrary network egress, arbitrary file-operation tools (`Write`/`Edit` outside an explicit output-path scope), and execution of writable scripts (e.g., pairing `Write`/`Edit` with running a repo script such as `analyst_check.py`; any executed script must lie outside **every** path the model can write to and be immutable to the model — path-scoping `Write`/`Edit` alone is insufficient, since the model could write and then run a script inside its allowed output path — unless covered by an expiring waiver in `.github/agent-firewall-waivers.yml`), `persist-credentials: false` on checkout, inline `steps.<firewall_step_id>.outputs.decision` gating when AgentFirewall runs in the same job (FR-12), **cross-job decision gating when a dedicated upstream firewall gate job is used: every downstream model job MUST list the gate job in `needs:`, gate its job-level `if:` on `needs.<gate_job>.outputs.decision` allowing only `invoke_sanitized` or `read_only_only` (never `quarantine` or `skip`, never bypassed by `always()` or an `\|\|` branch), and consume only the sanitized artifact/`sanitized_path`, never the raw event payload (a gate job that exits 0 in audit mode does not by itself block the model job)**, artifact handoff to a separate write job using `needs:`, clean checkout (`persist-credentials: false`) in the write job, and a deterministic validator step executed *before* any write step. | `must` |
| **FR-3** | L1 | **Unsafe Interpolation & Config Checks:** Flag direct `${{ github.event.* }}` interpolation of untrusted text inside `run:` shell blocks (must use `env:` or file input), `pull_request_target` combined with checkout of PR head SHA, `allowed_non_write_users: "*"` (warning unless job is read-only & isolated, explicitly noting the `demand-radar-signal.yml` line 340 case), and shared cache keys/scopes connecting untrusted-trigger jobs to release/publish jobs. | `must` |
| **FR-4** | L2 | **Canonical Payload Extraction:** Accept structured GitHub event JSON files (`issues`, `issue_comment`, `pull_request`, `pull_request_review`, `pull_request_review_comment`, `discussion`, `discussion_comment`, `workflow_run`, `check_suite`) — extracting `title`, `body`, review/comment `body`, `pull_request.head.ref`, and for `workflow_run`/`check_suite` contributor-controlled `head_branch`, `head_commit.message`, and `display_title` (or explicitly scoped out when disabled by policy), plus GitHub-authenticated webhook actor identities (`sender`/`github.actor`, `issue.user`, `pull_request.user`, `discussion.user`, `comment.user`, `review.user`, and for `workflow_run`, `workflow_run.actor` and `workflow_run.triggering_actor`) for Layer 3 — plus arbitrary explicit untrusted text files (e.g., review excerpts, tagged `external_data_feed`) via file path / stdin, never shell-interpolated arguments. When `pull_requests[*].number` is non-empty on `workflow_run` or `check_suite`, resolve the GitHub-authenticated PR creator login(s) via `GET /repos/{owner}/{repo}/pulls/{number}` (`.user.login`); any `4xx`/`5xx`/network/timeout error fails closed to `quarantine` in `mode: enforce` under FR-11. When `pull_requests` is **empty** on `workflow_run` or `check_suite` (e.g., fork PR runs or direct branch runs) and contributor-controlled text (`head_branch`, `head_commit.message`, `display_title`) is extracted, **never** trust git commit `Author:`/`Committer:` headers or `GET /commits/{sha}` `.author.login` (spoofable via forged commit email) and **never** fall back to `head_repository.owner` or `sender`'s tier: bind the unattributed text to the untrusted `external_data_feed` tier (which FR-10 defaults to `quarantine` in `mode: enforce` and forbids mapping to `invoke_sanitized`; explicit `mode: audit` pass-through preserved). Phase 0 POC tests and shadow-mode false-positive measurements must explicitly include fork-PR and non-PR `workflow_run`/`check_suite` cases. Any valid GitHub event type outside the configured supported set fails closed to `quarantine` under FR-11. | `must` |
| **FR-5** | L2 | **Unicode & Hidden-Content Normalization:** Apply `NFKC` normalization; detect and **unconditionally strip from sanitized text in both `audit` and `enforce` modes**: (a) all Unicode `Cf` and `Default_Ignorable_Code_Point` characters — explicitly including bidirectional controls (`U+202A`–`U+202E`, `U+2066`–`U+2069`, `U+200E`, `U+200F`, `U+061C`), zero-width/invisible format chars (`U+00AD`, `U+034F`, `U+180E`, `U+200B`–`U+200D`, `U+2060`–`U+2064`, `U+FEFF`), Unicode Tags (`U+E0000`–`U+E007F`), and Variation Selectors (`U+FE00`–`U+FE0F`, `U+E0100`–`U+E01EF`); and (b) all HTML comments — both closed (`<!-- ... -->`) and unclosed (`<!--` to EOF). Preserve extracted comment text and exact count/codepoint smuggling metadata separately for FR-7 scoring and structured reporting. | `must` |
| **FR-6** | L2 | **Delimiter Neutralization & Nonce Boundary Envelope:** Escape or neutralize attempted tag/fence breakouts targeting known prompt delimiters (e.g., `</untrusted`, XML system/instruction role tags, triple-backtick role headers) and emit the sanitized text wrapped inside a fresh per-run `secrets.token_hex(16)` nonce envelope (`<untrusted_data_<nonce> source="...">...</untrusted_data_<nonce>>`) plus an adjacent machine-readable metadata header. | `must` |
| **FR-7** | L2 | **Deterministic Injection Signal Scoring:** Run linear-time regex/rule definitions (no catastrophic backtracking) over **both** (1) the FR-5 de-obfuscated/normalized text (in **both** `audit` and `enforce` modes, so obfuscation cannot evade audit detection) and (2) the extracted hidden-comment payloads and smuggling metadata from FR-5 (so stripping comments never erases malicious payloads to score `0`). Cover: (a) instruction override attempts, (b) role/system-prompt hijacking, (c) spoofed tool/CI error directives, and (d) credential/OIDC/env/cache exfiltration directives. Output score (`0–100`), matched rule IDs (never echoing raw secrets), and verdict: `allow`, `ambiguous`, or `block`. | `must` |
| **FR-8** | L3 | **Collaborator Permission Lookup:** Resolve permissions for the triggering human actor (`sender`/`github.actor`) **and** all GitHub-authenticated human actors and content authors (`issue.user`, `pull_request.user`, `discussion.user`, `comment.user`, `review.user`, `workflow_run.actor`, `workflow_run.triggering_actor`, and FR-4's `GET /pulls/{number}` `.user.login` — never git commit `Author:`/`Committer:` headers or `GET /commits/{sha}` logins) via `GET /repos/{owner}/{repo}/collaborators/{author}/permission` (matching `feature-ideation.yml` lines 127–137), strictly ignoring `author_association` for trust grants. Bot actors are routed first via the FR-9 allowlist and skip this lookup (bot logins such as `dependabot[bot]` contain brackets). For human actors only, validate login against `^[A-Za-z0-9][A-Za-z0-9-]*$` before API interpolation; any human login failing this regex fails closed to `quarantine` without calling the API. On `200 OK`, map `.permission` in `{"admin", "write"}` → `trusted_maintainer` and `.permission` in `{"read", "none"}` → `external_contributor` (any missing/unexpected `.permission` value fails closed to `quarantine`). `[ASSUMPTION — pending Phase 0 live-API verification]` Non-collaborators are expected to return `200 OK` with `"read"` (public) or `"none"` (private), never `404`; a `404` means the user does not exist (or cannot be resolved) and quarantines under FR-11 — **never** routed to `external_contributor`. **All** `4xx` (including `404`)/`5xx`/network errors fail closed under FR-11. *(Phase 0/POC live-API test must cover a real non-collaborator login, an unknown/deleted/renamed login, a fork-PR `workflow_run`/`check_suite` event, and a valid login shape failing policy/regex checks.)* | `must` |
| **FR-9** | L3 | **Explicit Bot Allowlist (Anti-Suffix-Spoof):** Never treat `[bot]` or `[beta]` login suffixes as trusted. Apply this check to the triggering actor and every extracted content author: classify bot actors (`type == "Bot"` or suffix match) as `verified_bot` **only** if exact login matches the configured allowlist (e.g., `dependabot[bot]`, `github-actions[bot]` per repo policy); classify all other bot actors as `unknown_bot`. | `must` |
| **FR-10** | L3 | **Trust-Tier Policy Matrix:** Evaluate the triggering `sender`/`github.actor` **plus** all GitHub-authenticated actors and content authors (`issue.user`, `pull_request.user`, `discussion.user`, `comment.user`, `review.user`, `workflow_run.actor`, `workflow_run.triggering_actor`, FR-4's `GET /pulls/{number}` `.user.login`, or `external_data_feed` for external feed files and unattributed `workflow_run`/`check_suite` text where `pull_requests` is empty), classify each into one of five tiers ordered from most to least trusted (`trusted_maintainer` > `verified_bot` > `external_contributor` > `unknown_bot` > `external_data_feed`), look up each member's configured YAML policy action, **always pick the single most restrictive action** under total order `invoke_sanitized < read_only_only < skip < quarantine`, and **record the minimum (least-trusted) resolved `trust_tier`** for outputs and audit/quarantine logs — so a maintainer or verified bot triggering on external issue/PR/discussion/review/workflow/check-suite/feed content cannot elevate the run's trust tier or weaken its action. Unknown tiers and unresolved authors default to `quarantine` in `mode: enforce`. Unattributed `workflow_run`/`check_suite` text (empty `pull_requests`) enters the set as `external_data_feed`, which defaults to `quarantine` in `mode: enforce` and **must never** map to `invoke_sanitized` (only `quarantine`, `skip`, or `read_only_only` for read-only-isolated workflows; explicit `mode: audit` pass-through preserved; never falling back to git commit email, `head_repository.owner`, or `sender`'s tier). | `must` |
| **FR-11** | L2–L3 | **Fail-Closed & Quarantine Behavior:** Default execution mode is `mode: enforce`: any scanner crash, uncaught exception, malformed event JSON, scanner output that is missing, fails schema validation, or carries a missing/unrecognized `verdict` (the runner must validate scanner output against the output schema and allowed verdicts `allow`/`ambiguous`/`block` before any downstream step consumes it), timeout, missing policy file, invalid human login regex, unexpected/missing `.permission` value, permission-API error (**any** `4xx` incl. `404`/`5xx`/network failure), pulls-API error (**any** `4xx`/`5xx`/network/timeout), Layer 4 missing credential/timeout/API error when `classifier.enabled: true`, a Layer 2 `block` verdict, **(1) a resolved Layer 3 policy `decision` of `quarantine` or `skip` (even when Layer 2 returned `allow` or `ambiguous`)**, or **(2) a healthy Layer 4 classifier returning a `block` verdict on an `ambiguous` payload** exits non-zero, writes a JSON quarantine/block record (run ID, SHA-256 of raw payload, rule IDs, trust tier, error class — no raw secrets), emits a GitHub Job Summary entry, and **blocks downstream LLM execution**. Only explicit `mode: audit` allows continuation, and even `audit` mode marks the step outcome clearly and emits a summary warning. | `must` |
| **FR-12** | L2–L3 | **Reusable Composite Action & CLI Contract:** Ship both a local CLI (`python3 -m agent_firewall audit-workflows ...`, `scan-payload ...`, `check-actor ...`) and a SHA-pinnable composite GitHub Action emitting `decision`, `trust_tier`, `score`, `sanitized_path`, and `report_path` outputs with zero required LLM secrets. When `classifier.enabled: false` (default) and `verdict == "ambiguous"`, resolve `decision` via the FR-10 trust-tier policy (e.g., `quarantine` or `read_only_only` for untrusted tiers `external_contributor`, `unknown_bot`, `external_data_feed`; `invoke_sanitized` for `trusted_maintainer`/`verified_bot` when policy permits). When the AgentFirewall composite action runs as an inline pre-step before an agent step in the same job, the pre-step MUST declare a non-empty `id` (`<firewall_step_id>`) and every subsequent inline agent step MUST gate its `if:` condition on `steps.<firewall_step_id>.outputs.decision` allowing only `invoke_sanitized` or `read_only_only` (never running on `quarantine` or `skip`, and never bypassed by `always()` or an `\|\|` branch); Layer 1 audits that inline gate (`missing-decision-gate`) and the cross-job equivalent: a model job downstream of a firewall gate job that lacks `needs:` on it, lacks an `if:` on `needs.<gate_job>.outputs.decision` allowing only `invoke_sanitized`/`read_only_only`, or reads the raw event instead of the sanitized artifact is also flagged `missing-decision-gate`. Because thin-caller jobs (`uses: ...*-reusable.yml@...`) cannot declare `steps:` and are checked verbatim against `combsmith/.github` (`verbatim-stub-drift`), `combsmith/incubator` runs `mode: audit` in a standalone shadow workflow plus `demand-radar-signal.yml`; `mode: enforce` blocking (`FR-11`) and `sanitized_path` consumption (`FR-6`/`FR-12`) for thin-caller agents require wiring the action inside central reusables in `combsmith/.github` and `combsmith/.github-private`. | `must` |
| **FR-13** | L4 | **Optional LLM Classifier Hook (default OFF):** Define a pluggable `Classifier` Protocol invoked only when `classifier.enabled: true` AND `verdict == "ambiguous"`; disabled by default. When `classifier.enabled: true` and `verdict == "ambiguous"` in `mode: enforce`, a missing or empty credential env var — as well as timeout or API error — fails closed to `quarantine` under FR-11 (never silently skips Layer 4 or downgrades to `allow`). In `mode: audit`, emit a summary warning and log the failure reason. | `could` |
| **FR-14** | Eval | **Adversarial & Benign Evaluation Corpus:** Ship a zero-PII JSONL corpus and runner (`python3 -m agent_firewall eval`) covering both benign repo fixtures (PR descriptions, bug reports, security advisories quoting attacks, stack traces, App Store reviews) and adversarial injection fixtures (direct overrides, role hijack, bidi/zero-width/Unicode-tag smuggling, HTML comment injection, delimiter breakout, fake tool-error spoofing, OIDC/token exfiltration, unknown `[bot]` actor spoofing). | `must` |

## Non-Functional Requirements

- **Minimal Dependencies:** Layers 1–3 require only `Python >= 3.11` stdlib + pinned `PyYAML` (zero ML libraries, zero `torch`/`transformers`, avoiding the heavy footprint of archived `llm-guard`).
- **Performance & Safety:** All regexes must be linear-time (no nested quantifiers / ReDoS risk). Enforce two separate configurable size caps: (a) a **pre-parse raw stream/file read cap** enforced before `json.loads()` (default `2 MiB`, overridable for large `GITHUB_EVENT_PATH` envelopes and batch artifacts such as `demand-radar-signal.yml`'s `1.1 MiB` `dashboard-data.json` and `304 KiB` `resented.json`), and (b) a **per-extracted-payload text cap** (default `256 KiB`). Oversized raw streams or extracted payloads are quarantined/blocked outright (never truncated and passed on, which could split a signature or yield malformed UTF-8) rather than OOMing.
- **Security & Secret Hygiene:** Never interpolate untrusted inputs via `${{ }}` in workflow YAML; never print raw tokens or full unredacted malicious payloads to public logs; quarantine artifacts default to `retention-days: 7` (configurable) with metadata hashes separated from raw content.
- **Zero External Egress by Default:** Layers 1–3 make zero outbound HTTP calls except GitHub REST lookups against `GITHUB_API_URL`: FR-4's `GET /repos/{owner}/{repo}/pulls/{number}` (when `pull_requests[*].number` is present; requires `pull-requests: read` on private repos, permitted on a valid read-only model job or an optional dedicated upstream firewall gate job passing `decision` + `sanitized_path` via artifacts/outputs alongside explicit read-only scopes such as `contents: read`, `issues: read`, `discussions: read`, `actions: read`, `checks: read`, or `permissions: {}` while strictly forbidding every `*: write` scope, `write-all`, and omitted `permissions:`) and Layer 3's deduplicated `GET /repos/{owner}/{repo}/collaborators/{author}/permission` (one lookup per distinct validated human login).
- **Deterministic Outputs:** Identical inputs produce identical normalized text, rule IDs, and scores (only the per-run cryptographic nonce intentionally varies — tests inject a fixed RNG hook).
- **Repo Compliance:** Zero inline static-analysis suppression markers for Sonar rules; full `ruff` / `mypy` / `pytest` checks with `>= 85%` coverage target on `pocs/agent-firewall/`.

## Success Metrics

| Metric | Baseline | Internal Enforce Gate (`mode: audit` → `enforce`) | Product-Repo Graduation Trigger (re-open `brief.md`) |
|--------|----------|---------------------------------------------------|------------------------------------------------------|
| **Workflow contract coverage** (`combsmith/incubator` agent workflows audited; excludes pure-bash dispatcher `initiative-driver.yml`) | `0 / 7` automated (manual only) | `7 / 7` workflows audited in CI with every gap either fixed or covered by a dated external waiver (`.github/agent-firewall-waivers.yml`) | `combsmith/incubator` + `>= 2` sibling repos enforced for `>= 90` days |
| **Seeded adversarial recall** (Eval corpus across all 8 injection families) | N/A | `>= 95%` detection/mitigation across Layer 1–3 seeded fixtures (`100%` on Layer 1 contract violations incl. omitted-`permissions:` model jobs and missing inline `decision` gates, Unicode smuggling, delimiter breakouts, and unknown `[bot]` spoofing) [ASSUMPTION — initial target; tune after Phase 0 corpus build] | `0` missed seeded critical bypasses across `>= 90` days of continuous CI |
| **Benign false-positive rate** (Eval corpus + real org events) | N/A | `< 2%` blocked/quarantined across `>= 200` real historical events replayed in `mode: audit` [ASSUMPTION] | `< 2%` benign FP rate across `>= 500` real events with `0` broken agent workflows |
| **Fail-closed fault tests** | N/A | `100%` pass: crash, malformed JSON, missing/invalid scanner verdict or output schema, missing policy, invalid login, API 404/502 (permission or pulls API), missing Layer 4 credential, timeout, resolved `quarantine`/`skip`, and Layer 4 `block` verdict all block in `mode: enforce` | Same (`100%`) |
| **External demand signal** | `0` comments on #115 | Not required for internal hardening | **Both**, separately required: (a) clear external demand (external maintainer requests or reusable adoption asks from outside `combsmith`) **and** (b) a confirmed gap vs `zizmor`/`harness-eval`/GitHub native controls. Neither alone suffices (matches `brief.md` §7) |

## Scope & Non-Goals

**In Scope (this internal-tooling approval):**
- Phase 0 read-only overlap audit of `combsmith/.github` and `combsmith/.github-private`
  reusables (`agent-shield-reusable.yml`, `dev-lead-reusable.yml`,
  `feature-ideation-reusable.yml`, `persona-mention-reusable.yml`,
  `pr-review-mention-reusable.yml`, `pr-auto-review-reusable.yml`,
  `decision-brief-reusable.yml`). **Workflow-file coverage:** Layer 1 (FR-1) audit targets
  all `.yml` and `.yaml` files under `.github/workflows/` on `combsmith/incubator` and
  participating sibling repos. The 7 agent workflows audited for privilege-separation contract
  compliance are `persona-mention.yml`, `pr-review-mention.yml`, `pr-auto-review.yml`,
  `feature-ideation.yml`, `decision-brief.yml`, `dev-lead.yml`, and `demand-radar-signal.yml`
  (excluding pure-bash dispatcher `initiative-driver.yml`).
- `pocs/agent-firewall/` stdlib Python + `PyYAML` CLI implementing Layers 1–3, fail-closed
  quarantine, and optional default-OFF Layer-4 `Protocol` stub.
- External waiver schema (`.github/agent-firewall-waivers.yml`) plus SHA-pinnable composite
  action deployed for `combsmith/incubator` `mode: audit` in a standalone shadow workflow and
  `demand-radar-signal.yml` (enforcing `FR-11` blocking and `FR-6`/`FR-12` `sanitized_path`
  consumption on thin-caller agents requires follow-on wiring inside the central reusables
  in `combsmith/.github` and `combsmith/.github-private`, respecting `verbatim-stub-drift`
  and no `steps:` on reusable callers).
- Zero-PII adversarial & benign evaluation corpus (`FR-14`) + unit/fault-injection tests.
- Workflow boundary: `initiative-driver.yml` is a pure-bash dispatcher (`gh workflow run`
  with org PAT, no LLM in the stub) and sits outside the 7 agent workflows counted above.

**Explicit Non-Goals (v1):**
- Standalone public product repo, marketplace listing, SaaS hosting, or pricing.
- Mandatory LLM-as-a-judge or bundled local ML weights (e.g., hosting `Prompt Guard 2`).
- Duplicating `zizmor`'s full GitHub Actions lint suite, `harness-eval`'s static
  `CLAUDE.md`/`MCP` supply-chain audit, or `#131 AgentPassport`'s cryptographic identity
  protocol.
- Runner-level network egress proxying / eBPF sandboxing.
- Scanning arbitrary source-code diffs, dependency trees, or live fetched web pages as a
  replacement for Layer 1 containment (residual vector mitigated by read-only model jobs).

## Open Questions

- Exact overlap between `agent-shield-reusable.yml` and FR-1–FR-3 (settled by Phase 0 audit).
- Whether `dev-lead.yml` can adopt full split-trust checkout or requires a documented
  Layer 3 maintainer-only waiver during v1.
- How to handle legitimate quoted injection strings in security issues/docs (e.g., markdown
  fenced-code provenance weighting without opening a bypass).
- Canonical location of the org-wide bot allowlist (`combsmith/.github` vs repo-local).
- Whether Layer 1 should emit SARIF directly into GitHub Code Scanning alongside `zizmor`.

## Assumptions

1. Architectural privilege separation (Layer 1) + strict actor gating (Layer 3) deliver
   substantially higher real-world risk reduction than any standalone text-pattern or LLM
   classifier.
2. Keeping Layers 1–3 zero-secret (`Python >= 3.11` stdlib + `PyYAML`) removes the biggest
   adoption barrier across org repos and avoids the maintenance decay seen in archived ML
   guardrail stacks (`protectai/llm-guard`).
3. A 2–4 week `mode: audit` shadow soak on real `combsmith/incubator` events is sufficient
   to surface and tune benign false positives before enabling `mode: enforce`.
4. Exact external incident statistics cited in Discussion #115 remain secondary context;
   the internal workflow exposure directly observed on `origin/main` is sufficient to
   justify internal hardening regardless of external numbers.
