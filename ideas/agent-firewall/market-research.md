---
artifact: market-research
status: final
---

# Market Research — AgentFirewall

- **Slug:** `agent-firewall`
- **Last updated:** 2026-12-26

> **Provenance.** Claims are separated strictly by verification tier:
> - **Directly observed in this repo (`origin/main` @ `11ee870`):** exact workflow triggers,
>   permissions, `demand-radar-signal.yml` split-trust pattern, `feature-ideation.yml`
>   permission gate, `agent-shield.yml` caller stub, `pocs/demand-radar/analyst_check.py`,
>   and [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md).
> - **Search-summary-checked primary repos / papers (checked 2026-12-26 via web search):** repository
>   existence, archival status, and architecture summaries for `zizmor`, `harness-eval`,
>   `llm-guard`, Llama Prompt Guard 2, OWASP Agentic Top 10 taxonomy, and CaMeL. Exact archive
>   dates, paper IDs, and patched version numbers should be re-verified against primary sources
>   at Phase 0 kickoff. Note: search summaries were inspected, not full PDFs; exact benchmark
>   numbers are omitted unless confirmed directly.
> - **Bot-cited in [Discussion #115](https://github.com/combsmith/incubator/discussions/115)
>   (unverified exact figures):** tagged `[bot-cited in #115; verify primary source]` wherever
>   specific dates, durations, download counts, Fortune 500 tallies, or roadmap claims were
>   not independently opened at the primary source.

## How it's solved today

No single incumbent combines **GitHub Actions CI privilege-separation contract auditing**,
**runtime untrusted-payload normalization/nonce-wrapping**, and **collaborator/bot trust
tiering** into one lightweight, zero-secret pre-step. Teams piece together tools across four
separate categories:

| Alternative | What it does well | Where it falls short | Pricing / model |
|-------------|-------------------|----------------------|-----------------|
| **CI static analyzers** — [`zizmorcore/zizmor`](https://github.com/zizmorcore/zizmor) & [`zizmor-action`](https://github.com/zizmorcore/zizmor-action) | Fast static audit of GitHub Actions YAML: flags `${{ }}` template injection, overscoped `permissions`, unpinned actions, and dangerous `pull_request_target` patterns | Does not inspect runtime issue/PR/review/comment text payloads, does not normalize Unicode/HTML smuggling, and does not enforce multi-job split-trust LLM-to-write artifact gates | Open source (free); self-run CLI / GitHub Action |
| **Agent-harness static scanners** — [`redhat-community-ai-tools/harness-eval`](https://github.com/redhat-community-ai-tools/harness-eval) ([arXiv:2609.07360](https://arxiv.org/abs/2609.07360)) | Offline deterministic audit of agent configs (`CLAUDE.md`, `AGENTS.md`, skills, hooks, MCP declarations) across multiple coding agents; outputs JSON/SARIF in milliseconds *(citation ID to re-verify at Phase 0 kickoff)* | Static config/supply-chain exposure scanner only — does not intercept triggering GitHub event payloads at runtime or verify actor permission tiers before LLM jobs run | Open source (free); CLI, Action, pre-commit hook |
| **Org static check** — `agent-shield.yml` (calls `combsmith/.github` `agent-shield-reusable.yml@agent-shield/v2-stable`) | Runs org-wide on `push`, `pull_request`, and `merge_group` with `contents: read` for static AgentShield CLI + org structural checks | Static-only; reusable internals live in `combsmith/.github` (not visible in this repo), so exact rule overlap with workflow privilege-separation checks still needs Phase 0 audit | Org-internal reusable workflow |
| **Self-hosted LLM guardrail libraries** — [`protectai/llm-guard`](https://github.com/protectai/llm-guard) | Multi-scanner Python toolkit for prompt injection, secrets, and sanitization | **Reported archived read-only on 2026-07-09** *(re-verify archive date at Phase 0 kickoff)*; heavy ML model dependencies poorly suited to fast ephemeral GitHub Actions pre-steps; no GHA event/permission awareness | Open source (MIT, archived / unmaintained) |
| **Open-weight injection classifiers** — Meta Llama Prompt Guard 2 (`22M` / `86M` weights) | Purpose-built lightweight classifiers for prompt injection and jailbreak detection; open weights for local hosting or low-cost token inference | Probabilistic model only (no deterministic privilege separation, Unicode/HTML normalization, or GitHub actor gating); adds model-download or API-secret overhead and remains vulnerable to adaptive evasion | Open weights (free self-host compute) or low-cost third-party API inference [ASSUMPTION — pricing varies by provider; verify before opting in] |
| **Managed guardrails / frameworks** — Lakera Guard, NVIDIA NeMo Guardrails, Guardrails AI | Active maintenance (unlike archived `llm-guard`); policy/runtime rails for production LLM apps | Designed for chat/app serving stacks, not GitHub Actions event payloads or CI workflow topology; managed APIs introduce external data egress of private repo text, API keys, and recurring fees | Open source (self-host) or commercial SaaS |
| **Native coding-agent controls** — [`anthropics/claude-code-action`](https://github.com/anthropics/claude-code-action) | Built-in options such as `--allowedTools` and `allowed_non_write_users`; patched bot-actor authorization bypasses in January 2026 (`v1.0.94+`, *re-verify version at Phase 0 kickoff*) | Action docs and security analyses warn baseline setups are not inherently hardened against indirect prompt injection; easy to misconfigure (e.g., `allowed_non_write_users: "*"` or cascading write permissions on callers) | Free action (requires Claude API/OAuth token) |
| **Research dual-LLM / capability architectures** — CaMeL ([arXiv:2503.18813](https://arxiv.org/abs/2503.18813)) | Strongest principled defense: separates control flow (privileged LLM) from untrusted data flow (quarantined LLM without tools) plus capability provenance | Research framework with custom Python interpreter runtime; not packaged as a drop-in GitHub Actions contract validator or event pre-step | Academic paper / research prototype |
| **Ad-hoc in-repo pattern** — `demand-radar-signal.yml` (lines 292–410) + `feature-ideation.yml` (lines 127–137) | Proven directly in `combsmith/incubator`: read-only `analyst` → clean-checkout `post-signals` + `analyst_check.py`; collaborator API permission check rejecting `author_association` | Hand-rolled per workflow — nothing enforces the same contract automatically across `dev-lead.yml`, `pr-review-mention.yml`, `pr-auto-review.yml`, `persona-mention.yml`, `decision-brief.yml`, or sibling repos | Free (manual discipline; drifts easily) |

## The gap / wedge

Existing tools leave a concrete seam **specifically in GitHub Actions agentic CI/CD**:

1. **Static YAML scanners (`zizmor`, `harness-eval`, `agent-shield`) do not touch runtime
   event payloads or model-to-write artifact gates.** They catch `${{ }}` shell injection
   and unpinned configs, not hidden HTML comments / bidi chars inside a PR review, spoofed
   tool-error strings inside an App Store review excerpt, or whether a read-only model job
   properly passes output through a deterministic clean-checkout validator before a
   `discussions: write` job executes.
2. **ML/LLM guardrail toolkits (`llm-guard`, Prompt Guard 2, managed APIs) do not enforce
   CI privilege separation or actor trust tiers — and `llm-guard` is reported archived in July
   2026.** Worse, dropping an LLM-only scanner in front of an over-privileged workflow
   creates false confidence while adding secrets, latency, and a second prompt-injection
   target.
3. **AgentFirewall's wedge (scoped internally first):** codify the **split-trust
   architecture** this org already built once in `demand-radar-signal.yml` into a reusable,
   zero-secret, 4-layer hardening harness: (1) architectural contract validation,
   (2) deterministic payload normalization/nonce-wrapping/scanning, (3) collaborator-API
   and bot-allowlist trust gating, and (4) strictly optional Layer-4 LLM classification
   (off by default).

**Honest scope caveat:** this is a sharp wedge for hardening `combsmith` workflows today.
Whether external teams would adopt or pay for another GitHub Action rather than adding
`zizmor` + `harness-eval` + platform-native controls is **unknown — needs discovery**
once internal dogfooding produces real precision/recall data.

## Market signal

Evidence is split cleanly between **observable org facts**, **confirmed incident classes**,
and **unverified bot assertions** from Discussion #115:

| Signal | Source & verification tier | What it means |
|--------|---------------------------|---------------|
| **7 agent/AI-adjacent workflows in `combsmith/incubator` alone** (`persona-mention.yml`, `pr-review-mention.yml`, `pr-auto-review.yml`, `feature-ideation.yml`, `decision-brief.yml`, `dev-lead.yml`, `demand-radar-signal.yml`; excl. pure-bash dispatcher `initiative-driver.yml`) | **Directly observed** on `origin/main` @ `11ee870` | Concrete internal attack surface: `persona-mention.yml` subscribes to `discussion_comment`, `issue_comment`, `pull_request_review_comment`, and `pull_request`; `pr-auto-review.yml` triggers on `workflow_run`/`check_suite` with `GH_PAT_WORKFLOWS` despite read-only job permissions; `dev-lead.yml` cascades `contents: write`, `pull-requests: write`, `issues: write`; `demand-radar-signal.yml` line 340 passes `allowed_non_write_users: "*"` (the `analyst` job's token is read-only and posting is isolated in the clean-checkout `post-signals` job, but its tool allowlist still permits `Write`/`Edit` and running `python3 pocs/demand-radar/analyst_check.py`, so injected text could induce the model to overwrite and execute that script inside `analyst`; this is **not** a read-only execution boundary, which is why FR-2 also requires a restricted tool allowlist). |
| **In-org precedent already works** | **Directly observed:** `demand-radar-signal.yml` (lines 292–410) & `feature-ideation.yml` (lines 127–137) | Shows split-trust execution (`analyst` → clean-checkout `post-signals` + `analyst_check.py`) and collaborator permission checks are practical on GitHub-hosted runners without extra secrets. |
| **Claude Code Action bot-actor auth bypass + indirect prompt injection (Jan 2026)** | **Incident class reported** (researcher RyotaK / Flatt Security; CVSS v4.0 7.8; cited fix `v1.0.94+` — re-verify exact version/advisory at Phase 0 kickoff; `[bot]`/`[beta]` suffix trust flaw & OIDC exposure). Exact `"patched in 4 days"` and `"pushed malicious commits"` phrasing: `[bot-cited in #115; verify primary source]` | Proves naive `[bot]` suffix trust checks + high-privilege tokens on issue/PR triggers are a real, exploited failure mode — directly motivating Layer 3 explicit bot allowlisting and Layer 1 token isolation. |
| **Clinejection indirect prompt injection → cache poisoning → npm publish (early 2026)** | **Incident class corroborated** via web search (Adnan Khan research; Cline CLI `v2.3.0` compromised via issue title → tool-error spoof → shared cache poisoning → nightly release npm token theft). Exact `"February 2026"`, `"8 hours"`, and `"~4,000 downloads"` figures: `[bot-cited in #115; verify primary source]` | Demonstrates why input regexes alone fail (spoofed tool error) and why **shared cache scope** across untrusted triage and privileged release workflows must be audited in Layer 1. |
| **Aikido PromptPwnd CI/CD prompt injection findings** | **Vulnerability class corroborated** via web search (Aikido Security disclosure covering AI coding agents reading untrusted issue/PR text with privileged tools, including Gemini CLI). Exact `"at least five Fortune 500 companies as of mid-2026"` count: `[bot-cited in #115; verify primary source]` | Confirms the vulnerability pattern spans multiple vendors (Gemini CLI, Claude Code, Codex), not a single action bug. |
| **OWASP Top 10 for Agentic Applications (`ASI01`–`ASI10`)** | **Taxonomy corroborated** via web search (`ASI01`: Agent Goal Hijack; `ASI06`: Memory & Context Poisoning; also `ASI02` Tool Misuse, `ASI03` Identity & Privilege Abuse, `ASI05` Unexpected Code Execution). Exact `"December 2025, updated June 2026"` release/revision dates: `[bot-cited in #115; verify primary source]` | Industry vocabulary is consolidating around architectural containment (`ASI01`/`ASI03`/`ASI06`), validating AgentFirewall's multi-layer framing. |
| **GitHub 2026 Actions Security Roadmap claim** | `[bot-cited in #115; verify primary source]` — `"contains zero AI-agent-specific security features"` was **not verified** in this session | Do **not** rely on this claim for investment decisions; GitHub could ship native prompt-isolation or agent-approval controls at any time. |
| **Zero external engagement on Discussion #115** | **Directly observed** via `gh api graphql` (2026-12-26): `0` comments | No external user pull yet. Vendor comments on sibling clusters (`#119`, `#146`, `#137`) were marketing plugs per `docs/ideas-triage-2026-10.md` and are excluded. |
| **Supply-chain gap in OSS guardrails** | **Reported** via GitHub search (`protectai/llm-guard` archived read-only 2026-07-09 — re-verify archive date at Phase 0 kickoff) | Reinforces avoiding heavy, unmaintained third-party ML guardrail libraries in CI critical paths; keep Layers 1–3 stdlib Python + `PyYAML`. |

## Risks & unknowns

- **Private reusable blind spot:** `dev-lead-reusable.yml`, `feature-ideation-reusable.yml`,
  `persona-mention-reusable.yml`, `pr-review-mention-reusable.yml`,
  `pr-auto-review-reusable.yml`, `decision-brief-reusable.yml`, and
  `agent-shield-reusable.yml` live in `combsmith/.github` or `combsmith/.github-private`,
  not in `combsmith/incubator`. We cannot yet verify whether they already enforce parts of
  Layers 1–3 internally, nor how much `agent-shield` overlaps Layer 1.
- **Platform incumbency risk:** GitHub (Actions / Copilot coding agent) or Anthropic
  (`claude-code-action`) may ship built-in untrusted-input wrapping, cache-isolation
  warnings, or dual-context sandboxing natively, shrinking external product viability.
  (This does *not* invalidate hardening our own workflows today.)
- **False-positive fatigue & bypass arms race:** security repositories, bug reports quoting
  payloads, and docs (including `ideas/agent-firewall/` itself) contain literal injection
  phrases. An overly aggressive Layer 2 will train maintainers to add `mode: audit` or
  bypass labels everywhere; an overly permissive Layer 2 creates false security theater.
- **Indirect data-channel coverage:** prompt injection also enters via git diffs, commit
  messages, dependency READMEs, MCP responses, and fetched web pages — not just issue/PR
  bodies. v1 focuses on GitHub event payloads and explicit untrusted artifact files; repo
  contents and web fetches remain residual risks mitigated primarily by Layer 1.
- **No external demand evidence yet:** zero non-bot comments across #115 and all 52
  bot-generated discussions (`docs/ideas-triage-2026-10.md`). Internal ROI must justify
  the work on its own.
- **Compliance & privacy constraint:** any optional Layer-4 classifier sends untrusted
  external text (or private repo excerpts) to an external model API — requiring strict
  opt-in per repo so private repos never leak text to unintended third-party endpoints.
