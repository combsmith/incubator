---
artifact: market-research
status: final
---

# Market Research — WorkflowLab: Static Contract Verification for GitHub Actions Reusable Workflows

- **Slug:** `workflow-lab`
- **Last updated:** 2026-12-26

Scope: Developer tooling for validating GitHub Actions reusable workflows (`on.workflow_call`), cross-repo caller contracts, setup-time expression safety, and supply-chain locking. Desk research refreshed `2026-12-26` via GitHub REST API (`gh api`), direct URL checks, web search, and [`docs/ideas-triage-2026-10.md`](../../docs/ideas-triage-2026-10.md). Where an assertion originated only from the automated Discussion #98 comment without a verified primary source, it is flagged `[bot-cited in #98; verify primary source]`.

## How it's solved today

The claim in Discussion #98's 2026-08-31 comment that *"no competitor exists"* overstates the gap. Several strong, actively maintained tools solve *adjacent* slices of GitHub Actions validation, and teams stitch them together with manual test branches or bespoke shell/`.bats` tests:

| Alternative | Category | What it does well | Where it falls short for reusable-workflow contracts | Pricing / model |
|---|---|---|---|---|
| **[`nektos/act`](https://github.com/nektos/act)** (`73,008`★, verified `2026-12-26`) | Local Docker runner | Runs workflows locally inside Docker containers; supports local `workflow_call` execution for fast inner-loop testing | Requires Docker and runner-image approximations; environment/OIDC/`vars`/secret mismatches vs. hosted GitHub runners; cannot statically verify all callers across 20+ repos against a callee PR without executing every combination | MIT OSS |
| **[`rhysd/actionlint`](https://github.com/rhysd/actionlint)** (`4,508`★, verified `2026-12-26`) | General static linter | Fast Go binary; validates workflow syntax, job graphs, expressions, embedded `shellcheck`, and **local** (`./.github/workflows/...`) `workflow_call` inputs/outputs/secrets ([checks docs](https://github.com/rhysd/actionlint/blob/main/docs/checks.md)) | Intentionally offline: **cannot resolve remote** `owner/repo/.github/workflows/x.yml@ref` reusable workflows, has no multi-repo caller snapshot or breaking-change blast-radius diff, does not classify semver impact, and does not check org channel-pin parity (`central_ref` vs. `uses:` ref) or cross-event `#571` setup-time traps in callers | MIT OSS |
| **[`zizmorcore/zizmor`](https://github.com/zizmorcore/zizmor)** (`7,390`★, verified `2026-12-26`) | Security static analyzer | Fast Rust scanner finding security flaws (template injection, excessive permissions, unpinned actions, cache poisoning, artifact hazards); emits SARIF | Security-focused, not contract-focused: does not match callee `on.workflow_call` schemas against remote caller `with:`/`secrets:`/`permissions:`, nor compute downstream breaking-change impact or semver bumps | MIT OSS |
| **[`suzuki-shunsuke/ghalint`](https://github.com/suzuki-shunsuke/ghalint)** (`270`★, verified `2026-12-26`) | Policy & best-practice linter | Enforces security/style rules (SHA pinning, permissions, secret scoping) and ships an experimental `exp validate-input` command for action/reusable inputs | Focused on single-repo policy rules rather than cross-repo caller↔callee contract graphs, `base`→`head` breaking-change diffing, blast-radius reporting, or `#571` multi-event setup-time validation | MIT OSS |
| **[`mpalmer/action-validator`](https://github.com/mpalmer/action-validator)** (`383`★, verified `2026-12-26`) | JSON Schema validator | Validates single workflow and `action.yml` files against embedded schemas (`github-workflow.json` pattern) | Single-file schema validation only; blind to caller↔callee semantics, permission cascades, channel-ref consistency, and downstream consumer breakage | GPL-3.0 OSS |
| **[`github/local-action`](https://github.com/github/local-action)** (`471`★, verified `2026-12-26`) | Local JS/TS action harness | Runs individual JavaScript/TypeScript custom actions locally with mocked env/inputs | JS/TS actions only; does not handle YAML reusable workflows (`workflow_call`) or cross-repo contracts | MIT OSS |
| **GitHub Workflow Dependency Lockfiles (`actions.lock`)** ([GitHub Changelog](https://blog.github.com/changelog/) — Oct 2026; exact GA date listed under unverified claims below) | Platform supply-chain integrity | Locks direct and transitive action/reusable references to immutable commit SHAs via `gh actions-lock`, integrates with Dependabot, supports org "Require lockfile" policy | **Locks versions, does not verify compatibility:** guarantees *which* commit runs, not whether upgrading a callee commit/channel breaks caller `with:`/`secrets:`/`permissions:` or trips a setup-time expression error | Built into GitHub Free/Team/Enterprise |
| **Central compliance audit ([`combsmith/.github/compliance-audit-and-improvement.yml`](https://github.com/combsmith/.github/blob/main/.github/workflows/compliance-audit-and-improvement.yml))** | In-house org governance | Automatically audits repos against [`ci-standards.md`](https://github.com/combsmith/.github/blob/main/standards/ci-standards.md) and files stub-drift issues | **Post-hoc detection, not pre-merge prevention:** runs after drift or breakage lands, generating remediation issues instead of blocking the breaking reusable-workflow PR before `standards-sync` or channel-tag rollout | Internal org workflow |
| **Dedicated test branches & bespoke `.bats` suites** | Manual workaround | Repo-specific guards (e.g., `combsmith/incubator`'s 20 `.bats` files / 217 `@test` assertions / 3,147 lines) encode exact local invariants | Slow to author, brittle `grep`/`awk` YAML parsing, duplicated across repos, and never runs callee PRs against the fleet of downstream callers | Internal maintenance cost |

## The gap / wedge

The underserved problem is **cross-repo, pre-merge contract verification and blast-radius analysis for reusable workflows**:

1. **Callee-side prevention vs. post-hoc drift detection:** Existing org tooling (`compliance-audit-and-improvement.yml`) detects drift *after* a stub diverges or a Fleet Monitor run breaks. WorkflowLab flips the check to PR time: *"If I merge this change to `feature-ideation-reusable.yml`, which of its caller repos break, what fails, and is this a major/minor/patch change?"*
2. **Cross-repo snapshot verification (where `actionlint` stops):** `actionlint` explicitly skips inspecting remote `owner/repo/path@ref` reusable workflows so it can remain offline. WorkflowLab stays offline-by-default **too**, by accepting a declarative local snapshot/manifest of callee + caller YAML files (with optional opt-in org fetching), closing the cross-repo gap without requiring network calls in the core engine.
3. **Setup-time expression & permission-cascade traps:** [GitHub's reusable-workflow docs](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) define strict rules for `workflow_call` inputs, secrets, and caller-capped permissions, yet zero-job setup failures like `#571` (`${{ inputs.* }}` inside `with:` on multi-event workflows) slip past basic YAML parsers and single-file linters. Similarly, verifying that a caller stub grants *at least* the job-level permissions the callee requires — and keeps paired refs like `central_ref` equal to the `@<channel>` pin — is absent from general-purpose tools.
4. **Lockfiles make contracts *more* useful, not less:** As teams adopt GitHub's `actions.lock` (GA Oct 28, 2026) and Dependabot bumps SHAs/channels, they still need to know whether a callee bump is contract-compatible before merging — especially across dozens of caller stubs.

## Market signal

Evidence separating **verified primary signals** from **unverified bot assertions**:

### Verified signals
- **Direct internal org pain (`combsmith/incubator`):** At triage (`docs/ideas-triage-2026-10.md`, 2026-10-19), 57 commits included 13 stub-sync commits, 5 compliance drift fixes, and 12 Fleet Monitor workflow fixes. At HEAD `11ee870` (2026-12-25, 95 commits), the repo shows 17 stub-sync commits, 6 compliance drift/concurrency fixes, 12 Fleet Monitor workflow fixes, 14 reusable caller stubs (calling across 18 `*-reusable.yml` files in `combsmith/.github` plus 2 in `combsmith/.github-private`), and 20 `.bats` files (217 `@test` checks, 3,147 lines) compensating for missing contract tooling.
- **Verified adjacent-tool demand (GitHub stars checked `2026-12-26`):** `nektos/act` (`73,008`★), `zizmorcore/zizmor` (`7,390`★), and `rhysd/actionlint` (`4,508`★) demonstrate strong, sustained developer appetite for specialized, fast, open-source GitHub Actions tooling alongside GitHub's built-in platform features.
- **Platform reliability & developer trust pressure:** Mitchell Hashimoto's ["Ghostty Is Leaving GitHub"](https://mitchellh.com/writing/ghostty-leaving-github) (2026-04-28, verified in `docs/ideas-triage-2026-10.md`) publicly highlighted GitHub reliability frustration driving teams to minimize blind CI burn and validate locally where possible.
- **Supply-chain risk on shared workflows:** `tj-actions/changed-files` (`CVE-2025-30066` / [`GHSA-mrrh-fwg8-r2c3`](https://github.com/advisories/GHSA-mrrh-fwg8-r2c3), March 2025) exposed secret exfiltration via mutable tags across shared CI actions, accelerating adoption of SHA pinning and GitHub's `actions.lock` (Oct 2026). The "Megalodon" May 2026 workflow-poisoning campaign was also corroborated by web search (`2026-12-26`) via Cloud Security Alliance and CISA advisories; exact repo counts and primary report permalink remain to be linked directly (`[verify primary CSA/CISA report URL]`).
- **Well-defined, stable spec:** GitHub publishes the workflow contract format via [`docs.github.com` reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) and the community [`github-workflow.json` schema](https://www.schemastore.org/github-workflow.json).

### Unverified / bot-cited claims from Discussion #98 (not relied upon for sizing)
- `"57 outages between May 2025 and April 2026"` and `"Jan–Feb 2026 with 8 outages each"` — `[bot-cited in #98; verify primary source]`.
- `"10-hour outage on July 9, 2026"` — `[bot-cited in #98; verify primary source]`.
- `"GA Oct 28, 2026"` for `actions.lock` — `[verify exact changelog post permalink before quoting externally]`.
- `"23,000+ repos"` impacted by `tj-actions/changed-files` — `[bot-cited in #98; verify primary source]` (GHSA confirms severity and versions `<= 45.0.7`, not exact repo count).
- `"5,500+ repos"` for Megalodon — secondary search summaries cite ~5,561 repos / ~5,718 commits on May 18, 2026; `[verify primary CSA/CISA report URL]` before quoting externally.
- `"GitHub's 2026 Actions Security Roadmap"` exact five-feature list and `"self-repository $/ syntax (July 30, 2026)"` — `[bot-cited in #98; verify primary source]`.
- **External demand / willingness to pay:** `unknown — needs discovery`. No external user interviews, outside GitHub Discussion comments, or competing SaaS revenue benchmarks exist yet (Discussion #98 had 0 human comments at triage).

## Risks & unknowns

- **Incumbent overlap risk:** `rhysd/actionlint` or `suzuki-shunsuke/ghalint` could add cross-repo snapshot loading or `#571`-style checks upstream. *Mitigation:* Design WorkflowLab's contract IR and blast-radius diff cleanly so upstream contributions or composing with `actionlint` remains easy; focus our wedge on cross-repo contract diffing + semver blast radius + org policy checks.
- **Permission & secret-visibility constraints in private orgs:** Cross-repo verification requires reading workflow YAML from caller repos. Private repos require either a checked-in/exported snapshot artifact or read-only `contents: read` app token — *never* broad write tokens.
- **GitHub expression language corner cases:** Full static typing of GitHub's expression grammar (e.g., `fromJSON(...)`, dynamic matrix outputs, `secrets: inherit`) can produce false positives if implemented naively. *Mitigation:* Prefer explicit `unknown`/`dynamic` widening over false-positive errors, and gate graduation on `0` false positives across all real `combsmith` workflows.
- **External market size uncertainty:** Only teams managing reusable workflows across multiple repos (roughly 5+ repos) feel the cross-repo cascade pain acutely. `unknown — needs discovery` whether this is best kept as a lean internal tool, an open-source OSS utility (`combsmith/workflow-lab`), or an upstream PR series to `actionlint`/`ghalint`.
- **Static-only blind spots:** Static verification cannot detect shell runtime errors, API rate limits, or third-party action behavioral regressions — mitigated by documenting clear non-goals and pairing with `act` or canary repos.
