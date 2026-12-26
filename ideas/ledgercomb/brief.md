---
artifact: brief
status: final
---

# Decision Brief — LedgerComb

- **Slug:** `ledgercomb`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/239
- **Author / owner:** Don Petry (CombSmith)
- **Status:** `approved` *(Phase 1 SimpleFIN Bridge POC **PASSED**; `D1`–`D5` locked and `v1.0` PRD finalized)*
- **Last updated:** 2026-12-25

## 1. Problem

Plain-text accounting (`Beancount`/`Fava`) and self-hosted finance users lost the last popular free multi-institution feed in December 2026 when Empower retired `home.personalcapital.com` and placed `pc-api.empower-retirement.com` behind Cloudflare Bot Management (`HTTP 403`, `cf-mitigated: challenge`) for standard Python `requests` clients. Empower offers no public developer API and no CSV/JSON export for balances, net-worth history, or consolidated holdings. Users need a **reliable, ToS-compliant, automated extractor** that writes clean, hand-edit-safe Beancount ledgers without scraping, MFA churn, or closed SaaS lock-in.

## 2. Target user & JTBD

- **Who:** Primary — `Beancount`/`Fava` households and self-hosters managing 3–25+ banking, credit, loan, 529, and retirement accounts; Secondary — `SpendComb`/CSV analysts and non-self-hosting Git-backed Beancount users willing to pay for managed nightly commits.
- **Job to be done:** When *I keep my financial history in a Git-versioned Beancount ledger*, I want *an official-API, Bring-Your-Own-Token extractor that preserves my hand edits, books investments truthfully without fake `$0` cost lots, and gates every write with `bean-check` rollback safety*, so I can *stay current every morning without broken scrapers, SMS prompts, or surrendering bank passwords*.

## 3. Market & competitive context

Summary from [`market-research.md`](market-research.md):

- Existing OSS SimpleFIN → Beancount tools are tiny and transactions-only (`robcohen/beangulp-simplefin` `2★`, `sfin2beancount` `0★`, `sfin2ledger` `13★` dormant since 2022), while full apps (`hermes-finance` `140★`, `Actual Budget`, `Sure`) lock state in SQLite/app databases.
- Supporting the **SimpleFIN Protocol (`1.0`/`2.0`)** opens **both** US/CA coverage (**SimpleFIN Bridge**, `\$15/yr` for 25 institutions) **and** UK/EU/Global coverage (**Lunch Flow**, `\$34.99/yr+`, SimpleFIN-compatible server) with zero extra protocol code.
- Users already pay `\$15–\$144/yr` for durable financial syncs (`SimpleFIN`, `Lunch Flow`, `Tiller`, `Lunch Money`, `Monarch`/`Copilot`), validating willingness to pay for low-maintenance automation.

## 4. Opportunity → solution

Mapped onto [`ost.md`](ost.md):

- **Desired outcome (metric):** Operators run 30+ consecutive unattended nightly syncs with `0` WAF blocks, `0` quota breaches, `0` lost hand-edited ledger lines, and `100%` `bean-check` pass rate.
- **Opportunity addressed:** Broken scrapers, raw aggregator quirks (clearing-custodian cash-only balances, blank/truncated symbols, `"0.00"` cost bases), and fragile DIY glue scripts with no rollback safety.
- **Proposed solution (locked `D1`–`D5`):** Standalone `*Comb` sister product (**LedgerComb**, `https://ledgercomb.combsmith.com`) with:
  - **MIT open-core local CLI/library:** `SimpleFIN` (`1.0`/`2.0`) + optional `[plaid]` + offline `CSV`/`OFX` → `Decimal`-exact canonical schema → deterministic `beancount_map.yaml`-compatible rules & transfer pairing (optional `smart_importer`/BYO-LLM strictly review-only) → **Tiered Truthful Beancount** (`[beancount]` extra) + **canonical `JSONL`/`CSV`** (with `--run-spendcomb` handoff).
  - **Paid convenience tier:** **Zero-Knowledge Hosted Git-Push Runner (`\$5–\$9/mo`)** for users without a home Linux server (subject to written SimpleFIN ToS verification).

## 5. Value & feasibility (rough)

- **Impact:** **High** — solves a widespread Dec 2026 ecosystem outage (`14` connections / `43` accounts / `89` holdings verified live in multi-institution testing, recovering stale mortgage and charitable fund accounts) and fills a clear open-source gap beside `SpendComb`.
- **Effort:** **Medium (`~3–4 weeks` for `v1.0` Beancount + JSONL/CSV core)** — reuses `spendcomb`'s SSRF-safe SimpleFIN primitives, `empower-personal-dashboard`'s Beancount exporter patterns (fixing `#175`, `#176`, `#197`–`#201`), and a Stage 1/Stage 2 Git-publisher design.
- **RICE prioritization** *(solo early-stage estimate, Reach = projected Year-1 MIT CLI + runner adopters)*:
  - `Reach = 500` · `Impact = 2.0` (high) · `Confidence = 0.85` *(raised from `0.65` after live 43-account POC passed)* · `Effort = 0.75` person-months *(narrowed to `Beancount + JSONL/CSV` in v1.0 per `D2`)*
  - **`RICE = (500 × 2.0 × 0.85) / 0.75 = 1,133`**

## 6. Riskiest assumptions & cheapest test

| # | Assumption | If wrong… | Cheapest test | Result |
| :--- | :--- | :--- | :--- | :--- |
| 1 | SimpleFIN Bridge (MX) covers banks, cards, 529s, 401(k)s, mortgages & brokerages | Keep hybrid Plaid + CSV for gaps | `\$1.50` 1-mo trial + multi-institution POC fetch | **PASS (`14` orgs / `43` accts / `89` holdings; recovered stale loan & DAF accounts)** |
| 2 | SimpleFIN `holdings[]` carries accurate tickers and cost bases | Need Tiered Truthful Booking + CSV lot overlay | Inspect `holdings[]` fields in live snapshot | **MIXED → mitigated (`D3`):** `0/89` `cost_basis`, `14/89` `purchase_price` (retail brokerage), clearing-custodian cash-only + packed symbol |
| 3 | SimpleFIN supports >90d history via backward `<90d` chunking | Rely on CSV/OFX + optional Plaid `730d` for backfills | Live fetch of preceding 89-day window | **PARTIAL (`5/13` orgs returned `108` rows; `8/13` capped at ~90d)** |
| 4 | SimpleFIN `transaction.id` stays stable across pending → posted transitions | Deduplicate via conservative date/amount/payee matching | Diff two snapshots 3–7 days apart during soak | *Open — verify during 14–30 day unattended soak* |
| 5 | SimpleFIN Terms of Use permit a commercial Zero-Knowledge Hosted Runner | Keep monetization focused on optional managed CSV/Plaid/ecosystem tiers rather than SimpleFIN hosted fetch | Review ToS + written inquiry to SimpleFIN operator | *Open — gate before charging for Runner* |
| 6 | MIT CLI users convert to `\$5–\$9/mo` hosted runner | Keep as flagship MIT OSS growth funnel for `SpendComb` | Waitlist / fake-door on `https://ledgercomb.combsmith.com` after v1.0 launch | *Open — post-v1.0* |

## 7. Recommendation (go / no-go)

**GO — graduate to `combsmith/ledgercomb`, finalize the `v1.0` PRD ([`prd.md`](prd.md)), and resolve adversarial review questions before building `v0.1` MIT core.**

**Graduation & compliance gates before public `v1.0` launch:**
1. **Unattended soak:** `14`–`30` consecutive clean nightly runs (`0` WAF blocks, `0` quota breaches, `0` lost hand-edited lines, `bean-check` green), verifying pending → posted ID stability.
2. **Privacy & fixtures:** 100% synthetic multi-institution test suite reproducing all 7 schema quirks with zero PII or household data.
3. **Commercial & software-utility compliance:** Confirm SimpleFIN ToS in writing before charging for the Hosted Runner; keep LedgerComb strictly a deterministic data-transport and plain-text ledger formatting utility (never financial, tax, investment, accounting, assurance, or legal advice).

## 8. Open questions

- Written SimpleFIN Terms-of-Use confirmation for the commercial Zero-Knowledge Hosted Runner.
- Hosted-tier positioning against a free user-owned scheduled GitHub Actions workflow.
- Accounting and immutability edge cases surfaced by adversarial PRD review (Tier 2/3 lot mechanics, late-arriving transfer legs, pending → posted edits).
