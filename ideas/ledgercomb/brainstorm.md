---
artifact: brainstorm
status: final
---

# Brainstorm — LedgerComb

- **Slug:** `ledgercomb`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/239
- **Last updated:** 2026-12-25

## Problem space

In December 2026, Empower retired `home.personalcapital.com` (`HTTP 301` → `www.empower.com`) and gated `pc-api.empower-retirement.com` bootstrap, authentication, and session verification behind Cloudflare Bot Management (`HTTP 403`, `cf-mitigated: challenge`) for standard Python `requests` clients — breaking every unofficial wrapper (`combsmith/empower-personal-dashboard`, `wpwilson10/personalcapital2`, `ChocoTonic/empower_personal_capital`, `haochi/personalcapital`). Empower offers no public developer API and no native CSV/JSON export for balances, net-worth history, or consolidated holdings.

Plain-text accounting (`Beancount`, `hledger`, `Ledger-CLI`) and self-hosted finance users need a **durable, ToS-safe, automated extractor** that pulls bank, card, loan, and investment data into Git-backed local files without fragile screen scraping, anti-bot arms races, or closed SaaS lock-in. For **CombSmith**, this replaces an unmonetizable scraper with a **supportable, shareable, potentially monetizable software utility** strictly confined to deterministic data transport and plain-text ledger formatting (never tax, investment, accounting, assurance, or legal advice).

## Ideas explored

Real options explored and resolved during ideation (discards kept as evidence):

| Idea | Promise | Why kept / dropped |
| :--- | :--- | :--- |
| **A. Maintain Empower scraper (`curl_cffi` / stealth Playwright)** | Keeps existing free Empower feed temporarily | **Dropped.** Violates anti-bot/WAF compliance policy, trips Cloudflare challenges on rule updates, risks Empower ToS account restrictions, and cannot be commercialized responsibly. |
| **B. Hosted Plaid SaaS reseller (platform owns Plaid keys)** | Turnkey OAuth Link UX for end users | **Dropped for v1.** Enterprise minimums, per-Item per-product monthly fees, SOC 2 / OAuth audits, and bank-token custody liability are prohibitive for a bootstrapped launch. |
| **C. User-owned Plaid Developer keys only** | 730-day history, peer-to-peer payment detail, liability APRs | **Kept as optional connector (`[plaid]` extra).** Developer signup friction, 10-Item lifetime Trial cap, and Production approval gates make Plaid unsuitable as the default onboarding path. |
| **D. SimpleFIN BYOT + optional Plaid BYOT + CSV/OFX (MIT open-core local + paid Zero-Knowledge Hosted Runner)** | User pays `\$1.50/mo` or `\$15/yr` directly to SimpleFIN (up to 25 institutions) or connects a SimpleFIN-compatible server (e.g., Lunch Flow); local CLI is 100% MIT, while non-self-hosters can subscribe (`\$5–\$9/mo`) to a stateless Git-push runner | **Selected (`D1`).** Zero scraping, zero bank-credential custody, maximally lowers OSS adoption friction, and aligns revenue cleanly with managed convenience. |
| **E. Local-first paid Pro plugin/license key (`\$39–\$59/yr`)** | Monetizes tax-lot reconciler, transfer pairing, and rules directly on local installs | **Dropped for v1 (`D1`).** Introduces license-key friction and splits the OSS community before proving organic adoption; local CLI stays 100% MIT. |
| **F. Fold ingestion directly into `combsmith/spendcomb` (`spendcomb sync`)** | Single repo and brand to market | **Dropped (`D4`).** `SpendComb` is deliberately read-only-by-default over a minimal 8-field `Transaction` contract; adding stateful holdings, cost-basis rules, and modular `.bean` writing would bloat its core. Keep as a standalone `*Comb` sister product with a clean `--run-spendcomb` handoff hook. |
| **G. Full multi-ledger parity in v1.0 (`Beancount`, `hledger`, `Actual`, `Firefly`)** | Widest day-1 audience | **Deferred (`D2`).** Delays `v1.0` production readiness and multiplies test surface. Ship **`Beancount` + canonical `JSONL`/`CSV` in `v1.0`**; `hledger` moves to `v1.1`, `Actual`/`Firefly` to `v1.2+`. |
| **H. Fabricate `{0.00 USD}` or synthetic market-price cost lots when SimpleFIN returns `"0.00"`** | Makes Fava cost-basis charts populate immediately | **Dropped (`D3`).** Live multi-institution validation proved clearing-custodian (`61/61`), workplace 401(k) (`2/2`), and state 529 (`6/6`) holdings emit `"0.00"` for both `cost_basis` and `purchase_price`; fake lots corrupt FIFO capital-gains history. Adopted **Tiered Truthful Booking** instead. |
| **I. Unattended LLM categorization on nightly runs** | Higher auto-categorization rate for unknown payees | **Dropped for unattended mode (`D5`).** Non-deterministic edits break zero-diff idempotency and risk silently misclassifying tax-sensitive entries. Deterministic YAML/TOML rules run unattended; optional `smart_importer` / BYO-LLM runs strictly in interactive/draft review mode. |

## Selected direction

Build **LedgerComb** (`https://ledgercomb.combsmith.com`, standalone `*Comb` sister product to `combsmith/spendcomb`) with five locked pillars (`D1`–`D5`):

1. **SimpleFIN Protocol (`1.0`/`2.0`) BYOT as default** — unlocks US/CA institutions via **SimpleFIN Bridge** *and* UK/EU/Global banks via **Lunch Flow** (`lunchflow.app`, a SimpleFIN-compatible server) with zero extra protocol code — plus optional **`[plaid]` BYOT** and offline **`CSV`/`OFX`**.
2. **100% MIT open-core local CLI/library + paid Zero-Knowledge Hosted Git-Push Runner (`\$5–\$9/mo`)**, pending written SimpleFIN Terms-of-Use confirmation.
3. **`v1.0` sink wedge: `Beancount` (`[beancount]` extra) + canonical `JSONL`/`CSV`** (immediate Beancount cutover + `SpendComb` feed); `hledger` in `v1.1`, `Actual`/`Firefly` in `v1.2+`.
4. **Tiered Truthful Booking for investments:** real `cost_basis` or derived `shares × purchase_price` (retail brokerage format) + optional brokerage CSV lot overlay; share units + implied daily `price` directives (`market_value / shares`) when source basis is `"0.00"` (clearing custodians, workplace 401(k), state 529) — **never** fake `{0.00 USD}` lots.
5. **Deterministic YAML/TOML `Mapping Ruleset` (`beancount_map.yaml`-compatible) + cross-account transfer pairing** for unattended runs; optional `smart_importer` / BYO-LLM suggestions strictly in review mode.

## Open questions

- Do SimpleFIN Bridge's Terms of Use allow a commercial zero-knowledge hosted Git-push runner fetching user-supplied Access URLs?
- Should the hosted runner differentiate explicitly against a free user-owned scheduled GitHub Actions workflow?
- How cleanly can `empower-personal-dashboard`'s Beancount exporter logic be extracted and refactored for Modular Ledger Tree ownership before archiving `combsmith/empower-personal-dashboard`?
