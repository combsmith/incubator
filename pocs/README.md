# pocs/

Throwaway spikes for ideas that have passed the `idea:approved` gate and need a
**testable artifact** to answer their riskiest assumption. A working spike often
decides go/no-go faster than more documents.

```
pocs/requirements-ci.txt  # shared hash-pinned CI tooling for additional Python POCs
pocs/<slug>/              # one folder per POC; match the idea's slug
```

## Active POCs

- `pocs/demand-radar/` — internal feeder-tool spike (`#44`, PR `#121`, PR `#245`, PR `#247`),
  weekly discovery pipeline, GitHub Pages hub/dashboard, and `--full-package` handoff writer.
- `pocs/workflow-lab/` — offline static GitHub Actions reusable-workflow contract verifier
  and blast-radius differ (`#98`, PR `#248`). Dogfooded in `.github/workflows/ci.yml` via
  `.workflow-lab.yml`.
- `pocs/agent-firewall/` — zero-secret 4-layer prompt-injection & privilege-separation
  harness (`#115`, PR `#250`). Layer 1 audited in `.github/workflows/ci.yml` against
  `.github/agent-firewall-waivers.yml`; Layers 2–3 shadow-audited via
  `.github/workflows/factory-dogfood-audit.yml` (`mode: audit`).
- `pocs/slopguard/` — PR-diff + parsed-AST hallucinated dependency, Actions `uses:`,
  cross-registry collision, and HalluSquatting gate (`#96`, PR `#251`). Dogfooded on PRs
  via `.github/workflows/factory-dogfood-audit.yml` and `.slopguard.yml`.
- `pocs/kin-frames/` — makes people inside home videos matchable in a stock Immich library by adding
  stacked stills (`#282`, PR `#283`). Tested on a throwaway server only.

## Multi-POC CI & SonarCloud Support

`.github/workflows/ci.yml` and `.github/workflows/sonarcloud.yml` automatically discover
every `pocs/*/` directory containing a `tests/` folder:

- Install hash-pinned, wheels-only tooling from `pocs/<slug>/requirements-ci.txt` if
  present, otherwise from the shared `pocs/requirements-ci.txt`.
- Run `ruff check .`, `ruff format --check .`, `mypy --ignore-missing-imports .`, and
  `pytest tests/` with an 80% coverage floor (`coverage.xml`).
- Dynamically register each POC's `tests/` and `coverage.xml` in `sonar-project.properties`
  during SonarCloud runs (`pocs/*/output/**` and `pocs/*/tests/**` are excluded from
  `sonar.sources`).

## Rules

- **Disposable by default.** A POC exists to answer a question, then it's archived
  or deleted. It is not a product and must not accumulate production dependencies,
  user-facing deploys, or long-lived infrastructure.
- **Default to a subfolder here.** Only spin a standalone `poc-<slug>` repo when the
  spike genuinely needs its own CI / deploy / dependency isolation — and mark that
  repo disposable so it never masquerades as a product.
- **Record the verdict.** When a POC concludes, note what it proved or disproved in
  the idea's `brief.md` (§6 assumptions table). A dead POC with a recorded reason is
  worth more than a silent deletion.
- **Graduation ≠ growth.** If the POC proves out, create a *new* product repo from
  `combsmith/repo-template` and start the real build there. Don't grow the POC
  in place.
