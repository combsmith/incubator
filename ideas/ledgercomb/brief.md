---
artifact: brief
status: graduated
graduated_repo: combsmith/ledgercomb
graduated_at: 2026-12-26
---

# Decision Brief — LedgerComb

- **Slug:** `ledgercomb`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/239
- **Author / owner:** Don Petry (CombSmith)
- **Status:** `approved` *(Phase 1 SimpleFIN Bridge POC **PASSED**; `D1`–`D5` locked and adversarial review decisions `1A`–`8A` incorporated)*
- **Last updated:** 2026-12-26

## 1. Problem

Plain-text accounting (`Beancount`/`Fava`) and self-hosted finance users lost the last popular free multi-institution feed in December 2026 when Empower retired `home.personalcapital.com` and placed `pc-api.empower-retirement.com` behind Cloudflare Bot Management (`HTTP 403`, `cf-mitigated: challenge`) for standard Python `requests` clients. Empower offers no public developer API and no CSV/JSON export for balances, net-worth history, or consolidated holdings. Users need a **reliable, ToS-compliant, automated extractor** that writes clean, hand-edit-safe Beancount ledgers without scraping, MFA churn, or closed SaaS lock-in.

## 2. Target user & JTBD

- **Who:** Primary — `Beancount`/`Fava` households and self-hosters managing 3–25+ banking, credit, loan, 529, and retirement accounts; Secondary — `SpendComb`/CSV analysts and Git-backed Beancount users who do not run a home Linux box and prefer a `$0/mo` turnkey GitHub Actions workflow inside their own private repo.
- **Job to be done:** When *I keep my financial history in a Git-versioned Beancount ledger*, I want *an official-API, Bring-Your-Own-Token extractor that isolates pending rows, preserves my hand edits, books investments truthfully without fake `$0` cost lots, and gates every write with an isolated `bean-check` rollback*, so I can *stay current every morning without broken scrapers, SMS prompts, or surrendering bank passwords*.

## 3. Market & competitive context

Summary from [`market-research.md`](market-research.md):

- Existing OSS SimpleFIN → Beancount tools are tiny and transactions-only (`robcohen/beangulp-simplefin` `2★`, `sfin2beancount` `0★`, `sfin2ledger` `13★` dormant since 2022), while full apps (`hermes-finance` `140★`, `Actual Budget`, `Sure`) lock state in SQLite/app databases.
- Supporting the **SimpleFIN Protocol** opens **both** US/CA coverage (**SimpleFIN Bridge**, `$15/yr` for 25 institutions — GA in `v1.0`) **and** UK/EU/Global coverage (**Lunch Flow**, `$34.99/yr+`, SimpleFIN-compatible server — `experimental` in `v1.0` pending live non-USD soak).
- Adversarial review (`3A`) retired the proposed `$5–$9/mo` hosted runner because a free user-owned GitHub Actions workflow beats it on both trust (no LedgerComb-operated token/ledger custody; GitHub remains a trusted third party holding the repo and Secrets) and price.

## 4. Opportunity → solution

Mapped onto [`ost.md`](ost.md):

- **Desired outcome (metric):** Operators run `30`+ consecutive unattended nightly syncs with `0` WAF blocks, `0` quota breaches, `0` lost hand-edited ledger lines, and `100%` isolated `bean-check` pass rate.
- **Opportunity addressed:** Broken scrapers, raw aggregator quirks (clearing-custodian cash-only balances, blank/truncated symbols, `"0.00"` cost bases), directive-injection hazards, and fragile DIY glue scripts with no rollback safety.
- **Proposed solution (`D1`–`D5`, hardened by `1A`–`8A`):** Standalone `*Comb` sister product (**LedgerComb**, `https://ledgercomb.combsmith.com`) shipping:
  - **100% MIT open-source local CLI/library:** `SimpleFIN 1.0` Bridge (**GA**) + `CSV`/`OFX`/`QFX` (**GA**) + `SimpleFIN 2.0` / `Lunch Flow` / `[plaid]` (**experimental**) → `Decimal`-exact multi-currency canonical schema → deterministic `beancount_map.yaml`-compatible rules & `ledgercomb_auto: TRUE`-guarded transfer pairing (optional redacted `smart_importer`/BYO-LLM strictly review-only) → **pending-isolated, Tiered Truthful Beancount** (subprocess `bean-check` rollback gate) + **canonical `JSONL` archive & `SpendComb`-compatible `transactions.csv`** (`--run-spendcomb` handoff).
  - **Turnkey `$0/mo` automation:** Shipped GitHub Actions workflow template (`examples/github-actions/ledgercomb-nightly.yml`) opening allowlist-checked PRs inside the user's own private ledger repo.

## 5. Value & feasibility (rough)

- **Impact:** **High** — solves a widespread Dec 2026 ecosystem outage (`14` connections / `43` accounts / `89` holdings verified live in multi-institution testing, recovering stale mortgage and charitable fund accounts) and fills a clear open-source gap beside `SpendComb`.
- **Effort:** **Medium (`~3–4 weeks` for `v1.0` Beancount + JSONL/CSV core)** — reuses `spendcomb`'s SSRF-safe SimpleFIN primitives, `empower-personal-dashboard`'s Beancount exporter patterns (fixing `#175`, `#176`, `#197`–`#201`), and a Stage 1/Stage 2 PR-based Git publisher.
- **RICE prioritization** *(solo early-stage estimate, Reach = projected Year-1 MIT CLI adopters)*:
  - `Reach = 500` · `Impact = 2.0` (high) · `Confidence = 0.85` · `Effort = 0.75` person-months *(narrowed to `Beancount + JSONL/CSV` in `v1.0`, no hosted SaaS billing)*
  - **`RICE = (500 × 2.0 × 0.85) / 0.75 = 1,133`**

## 6. Riskiest assumptions & cheapest test

| # | Assumption | If wrong… | Cheapest test | Result |
| :--- | :--- | :--- | :--- | :--- |
| 1 | SimpleFIN Bridge (MX) covers banks, cards, 529s, 401(k)s, mortgages & brokerages | Keep hybrid Plaid + CSV for gaps | `$1.50` 1-mo trial + multi-institution POC fetch | **PASS (`14` orgs / `43` accts / `89` holdings; recovered stale loan & DAF accounts)** |
| 2 | SimpleFIN `holdings[]` carries accurate tickers and cost bases | Default to Tier 3 uncosted units + CSV lot overlay; Tier 2 opt-in only | Inspect `holdings[]` fields in live snapshot | **MIXED → mitigated (`D3` / `2A`):** `0/89` `cost_basis`, `14/89` `purchase_price` (retail brokerage), clearing-custodian cash-only + packed symbol |
| 3 | SimpleFIN supports >90d history via backward `<90d` chunking | Rely on CSV/OFX + optional Plaid `730d` for backfills | Live fetch of preceding 89-day window | **PARTIAL (`5/13` orgs returned `108` rows; `8/13` returned `0` older rows — cause not established)** |
| 4 | SimpleFIN `transaction.id` stays stable across pending → posted transitions | Pending isolated in `pending.bean` / JSONL; reconcile via `(source, conn_id, account_id, tx_id)`, `pending_ref`, or tolerance+14d match | Diff snapshots across the 30-consecutive-night unattended soak | *Open — verify during the 30-consecutive-night unattended soak* |
| 5 | SimpleFIN `2.0`, Lunch Flow (non-USD), and `[plaid]` normalize cleanly | Keep marked `experimental` in `v1.0` until live soak passes | Capture anonymized live v2 / EUR / GBP / Plaid fixtures | *Open — post-`v1.0` GA promotion gate* |
| 6 | Turnkey GitHub Actions template covers non-server users without paid SaaS custody | Revisit optional paid offering only after waitlist proof + written SimpleFIN/MX & legal clearance | Ship template in `v1.0` and track community adoption | *Open — post-`v1.0`* |

## 7. Recommendation (go / no-go)

**GO — begin Ring 0–3 implementation of the `100%` MIT `v1.0` specification ([`prd.md`](prd.md)) incorporating all adversarial review decisions (`1A`–`8A`).**

**Graduation & compliance gates before public `v1.0` release:**
1. **Unattended soak:** `30`+ consecutive clean nightly runs (`0` WAF blocks, `0` quota breaches, `0` lost hand-edited lines, isolated `bean-check` subprocess green), measuring real pending → posted `tx_id` stability.
2. **Privacy & synthetic fixtures:** 100% synthetic test suite covering all `7` institution-category fixtures, all `7` protocol and schema quirks (`FR-1`, `FR-2`, `FR-6`, `FR-7`), directive-injection fuzzing, and zero PII or household data.
3. **Software-utility compliance:** Keep LedgerComb strictly a deterministic data-transport and plain-text ledger formatting utility (zero tax, investment, accounting, assurance, or legal advice; zero SLA/advisory/audit commitments in `README.md`).

## 8. Open questions

- Empirical SimpleFIN `transaction.id` mutation rate across pending → posted transitions during the 30-consecutive-night unattended soak.
- Live non-USD / SimpleFIN `2.0` / Lunch Flow / Plaid fixture capture to promote `experimental` connectors to GA.
- Clean extraction of `empower-personal-dashboard`'s Beancount exporter patterns (`#175`, `#176`, `#197`–`#201`) before archival.
