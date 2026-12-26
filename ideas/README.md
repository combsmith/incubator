# ideas/

One folder per idea tracked through the incubation pipeline. Start a new package by
copying [`_TEMPLATE/`](./_TEMPLATE/) to `ideas/<slug>/`. See [`PACKAGE.md`](./PACKAGE.md)
for the complete contract and [`package-spec.json`](./package-spec.json) for the
machine-readable schema enforced by `scripts/incubation-gate.sh`.

```
ideas/<slug>/
  brainstorm.md       # required — problem/solution exploration (Mary)
  market-research.md  # required — competitive / market context + Tier-2 provenance (Mary)
  brief.md            # required — decision brief / PRD-lite; tracks terminal state (Mary)
  prd.md              # required — full PRD (John, PM — bmad-prd)
  ost.md              # supporting — Mermaid opportunity-solution-tree (optional)
```

- **`<slug>`** — short, kebab-case, stable; link the source Discussion URL in `brief.md`.
- **Gate & Provenance** — all four required artifacts must carry `status: final`, required
  headers, and zero placeholders; quantitative market-sizing claims in `market-research.md`
  and `brief.md` must carry a citation or explicit assumption/discovery marker (Tier-2
  provenance guard); and `prd.md` in `final` / `graduated` packages must pass the Tier-3
  BMAD PRD gate (≥3 unique `FR-<N>` IDs, priority markers, numeric target in a `Metrics` /
  `Success Metrics` section, and `Non-Goals` / `Out of Scope`).
- **Terminal states** — do not delete history:
  - **`parked`** — `brief.md` sets `status: parked` and a non-empty `parked_reason`, with
    zero leftover template placeholders in `ideas/<slug>/*.md`.
  - **`graduated`** — transition a complete `4/4` package via
    `scripts/graduate-idea.sh ideas/<slug> <owner/repo> [--export-dir <dir>]`, which
    records `status: graduated`, `graduated_repo`, and `graduated_at` on `brief.md` and
    optionally exports planning artifacts to `_bmad-output/planning-artifacts/`.
- **Triage & Telemetry** — `scripts/idea-triage.sh` reconciles open **Ideas** Discussions
  against `ideas/*` packages to produce the **"🧭 Idea Promotion Queue"**, and
  `scripts/portfolio-telemetry.sh` reports funnel stage counts, conversion rates, and age
  summaries in Markdown or JSON.
