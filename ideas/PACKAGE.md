# The incubation package

An idea graduates from "logged" to "approved to build" by accumulating a **complete
package** of artifacts on a single, long-lived **incubation PR**. The PR stays open
(and red) while the package is assembled through the human⇄agent loop in the idea's
Discussion; when the package is complete and a code owner approves, **that approval is
the authorization to begin work on the idea as defined**.

## Required artifacts

Each lives at `ideas/<slug>/<file>` (start from [`_TEMPLATE/`](./_TEMPLATE/)). The
machine-readable contract is [`package-spec.json`](./package-spec.json); the CI gate
(`.github/workflows/incubation-gate.yml`) enforces it.

| Artifact | File | Producer | Today |
|----------|------|----------|-------|
| Brainstorm | `brainstorm.md` | Mary (Analyst) | **Human-facilitated** in the Discussion — BMAD's brainstorm skill is interactive, not headless |
| Market & competitive research | `market-research.md` | Mary (Analyst) | **Human-facilitated** — likewise interactive today |
| Decision brief / PRD-lite | `brief.md` | Mary (Analyst) | Headless-capable |
| PRD | `prd.md` | John (PM), `bmad-prd` | Headless + has a validation checklist |

`ost.md` (opportunity-solution-tree) is a **supporting** artifact — encouraged, not gate-required.

> Fast-follow: headless producers + machine validators for brainstorm and
> market-research are being built in `combsmith/bmad-bgreat-suite` so the whole
> package can eventually be agent-generated and validated, not just structurally checked.

## What "done" means (what the gate checks)

For every required artifact, the gate requires **all** of:
1. **Present** — the file exists at `ideas/<slug>/<file>`.
2. **Final** — frontmatter `status: final` (templates ship `status: draft`; graduated
   packages also accept `status: graduated`).
3. **Structured** — its required section headers are present (see `package-spec.json`).
4. **Filled** — no leftover template placeholders (`<Idea Title>`, `<slug>`,
   `TODO — needs discovery`, …).
5. **Tier-2 provenance guard** (`market-research.md` and `brief.md`) — every
   non-heading, non-code-fence line containing a quantitative market-sizing claim
   (e.g., `$4.2B`, `$150M`, `30% of developers`) must carry a citation or explicit
   marker: `https://`, `[ASSUMPTION`, `[record:`, `[deep-dive:`,
   `unknown — needs discovery`, or a markdown link `](`.
6. **Tier-3 BMAD PRD gate** (`prd.md`, enforced on `final` and `graduated` packages;
   skipped on `parked`) — ignoring YAML frontmatter, fenced code blocks, and HTML
   comments (while preserving inline backtick spans), requires: ≥3 unique `FR-<N>`
   IDs, an explicit priority marker (`must`/`should`/`could` or `P0`/`P1`/`P2`), a
   numeric target in a `Metrics` / `Success Metrics` section, and explicit `Non-Goals`
   or `Out of Scope` text/section.

The gate posts a single checklist comment on the PR showing exactly which boxes are
still open, and updates it on every push. When every box is checked the gate goes
green.

> Additional BMAD content-quality validators (e.g., the full `bmad-prd` validation
> checklist) can layer on top as future tiers once automated in `bmad-bgreat-suite`.

## Terminal package states

Declared in `package-spec.json` (`terminal_statuses: ["parked", "graduated"]`) and set
on `brief.md` frontmatter so completed and paused ideas stay cleanly auditable:

- **`parked`** — `brief.md` sets `status: parked` and a non-empty `parked_reason`, keeps
  its required sections (`Problem`, `Target user`, `Recommendation`), and leaves zero
  template placeholders across any `*.md` file in `ideas/<slug>/`. Gate prints
  `**Package: PARKED ⏸️ (<reason>)**` and exits `0`.
- **`graduated`** — `brief.md` sets `status: graduated`, `graduated_repo: <owner/repo>`,
  and `graduated_at: <YYYY-MM-DD>`, and all four required artifacts continue to pass
  structure, placeholder, and Tier-2 provenance checks (accepting `status: final` or
  `status: graduated`). Gate prints
  `**Package: 4/4 — GRADUATED 🎓 (<owner/repo>)**` and exits `0`. Use
  `scripts/graduate-idea.sh` to perform this transition safely.

## The flow

1. **Capture & Triage** — idea Discussion (Ideas category). Run
   `scripts/idea-triage.sh` to classify open Discussions against `ideas/*` packages and
   publish the **"🧭 Idea Promotion Queue"** in the **General** category (the script
   refuses to post the queue in `Ideas`).
2. **Assemble** — open an incubation PR (`incubate/<slug>` or `onboard/<slug>`) and
   grow `ideas/<slug>/` through the Discussion loop: Mary facilitates brainstorm +
   market research, drafts the brief; John generates the PRD from the brief. Mark each
   artifact `status: final` as it lands.
3. **Gate** — the PR stays red until the package is complete (or cleanly parked); the
   checklist comment shows what's missing.
4. **Approve = go** — a green gate **plus** a code-owner approval (the `pr-quality`
   ruleset) authorizes work to begin. Merge records the decision. The default outcome is
   graduation to the idea's own product repo via `scripts/graduate-idea.sh`.
   **Exception: internal tooling** — when the brief recommends approval as an internal
   feeder/infra tool *without* external users or a standalone product repo, the brief's
   "Lifecycle note" or "Recommendation" section must explicitly scope what "approved"
   authorises (e.g., hardening a spike, wiring a handoff) and may defer product-repo
   graduation to a downstream trigger (e.g., ≥N downstream ideas graduate, or external user
   demand appears). Approval in this case authorises the scoped work and continues in the
   spike's home (`pocs/`, a private tooling repo, etc.), not product-repo graduation.

## Running lifecycle scripts locally

```bash
scripts/incubation-gate.sh ideas/<slug>                          # check one package
scripts/incubation-gate.sh --all                                 # check every package
scripts/idea-triage.sh --input <discussions.json>                # offline triage preview
scripts/idea-triage.sh --upsert-discussion                       # update Queue in General
scripts/graduate-idea.sh ideas/<slug> <owner/repo> [--export-dir <dir>]
scripts/portfolio-telemetry.sh --repo combsmith/incubator --ideas-dir ideas --pocs-dir pocs --format markdown
```
