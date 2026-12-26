---
artifact: ost
status: final
---

# Opportunity–Solution Tree — WorkflowLab

- **Slug:** `workflow-lab`
- **Last updated:** 2026-12-26

```mermaid
flowchart TD
    O["Outcome: Zero cascading reusable-workflow breaks or setup-time failures merged across combsmith repos, while retiring repetitive .bats contract checks"]

    O --> OPP1["Opportunity 1: Central callee PRs cannot see which downstream caller repos break before channel tags or standards-sync roll out"]
    O --> OPP2["Opportunity 2: Setup-time expression and YAML traps (#571 inputs.* in multi-event with:, #90 unquoted ': ') fail with zero jobs and no step logs"]
    O --> OPP3["Opportunity 3: Single-repo linters (actionlint, zizmor) and post-hoc compliance audits leave teams hand-writing 20 .bats files (3,147 lines)"]

    OPP1 --> S1["Solution: Offline cross-repo contract matcher (workflow-call inputs, outputs, secrets, permission union, paired central_ref / agent_ref pin)"]
    OPP1 --> S2["Solution: Base-to-head contract diff and downstream blast-radius report with semver bump classification (major, minor, patch)"]
    OPP2 --> S3["Solution: Static expression-context and YAML scalar validator (#571, #90, timeout-minutes, shell-interpolated expressions)"]
    OPP3 --> S4["Solution: SARIF, JSON, and Markdown PR reporter plus declarative .workflow-lab.yml org policy pack"]

    S1 --> A1["Assumption test: Run read-only on 22 central reusables (18 in combsmith/.github, 4 in combsmith/.github-private) plus 14 incubator stubs (12 calling .github, 2 calling .github-private) with 0 false positives"]
    S2 --> A2["Assumption test: Seed breaking input rename, narrowed permission, and channel-ref drift; verify 100% blast-radius recall in < 2.0s"]
    S3 --> A3["Assumption test: Side-by-side run vs. actionlint and zizmor on seeded #571 and #90 bugs proves unique pre-merge catches"]
    S4 --> A4["Assumption test: Replace >= 5 incubator .bats contract files (>= 40 assertions) while keeping CI green"]
```

## Notes
- **Outcome** tracks defect prevention and `.bats` maintenance reduction — not feature count.
- **Scope discipline:** Runtime Docker workflow emulation (raised in Discussion #98's 2026-08-31 comment) is intentionally excluded from this v1 tree so every solution stays offline, fast, and zero-secret.
- **Assumption tests** map directly to the internal-tooling POC exit criteria and graduation triggers in [`brief.md`](./brief.md) and [`prd.md`](./prd.md).
