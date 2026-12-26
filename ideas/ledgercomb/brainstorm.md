---
artifact: brainstorm
status: final
---

# Brainstorm — LedgerComb

- **Slug:** `ledgercomb`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/239
- **Last updated:** 2026-12-26 *(updated after adversarial PRD review decisions `1A`–`8A`)*

## Problem space

In December 2026, Empower retired `home.personalcapital.com` (`HTTP 301` → `www.empower.com`) and gated `pc-api.empower-retirement.com` behind Cloudflare Bot Management (`HTTP 403`, `cf-mitigated: challenge`) for standard Python `requests` clients — breaking every unofficial wrapper (`combsmith/empower-personal-dashboard`, `wpwilson10/personalcapital2`, `ChocoTonic/empower_personal_capital`, `haochi/personalcapital`). Empower offers no public developer API and no native CSV/JSON export for balances, net-worth history, or consolidated holdings.

Plain-text accounting (`Beancount`, `hledger`, `Ledger-CLI`) and self-hosted finance users need a **durable, ToS-safe, automated extractor** that pulls bank, card, loan, and investment data into Git-backed local files without fragile screen scraping, anti-bot arms races, or closed SaaS lock-in. For **CombSmith**, this replaces an unmonetizable scraper with a **supportable, shareable open-source software utility** strictly confined to deterministic data transport and plain-text ledger formatting (never tax, investment, accounting, assurance, or legal advice).

## Ideas explored

Real options explored and resolved across ideation and adversarial review (discards kept as evidence):

| Idea | Promise | Why kept / dropped |
| :--- | :--- | :--- |
| **A. Maintain Empower scraper (`curl_cffi` / stealth Playwright)** | Keeps existing free Empower feed temporarily | **Dropped.** Violates anti-bot/WAF compliance policy, trips Cloudflare challenges on rule updates, risks Empower ToS account restrictions, and cannot be supported responsibly. |
| **B. Hosted Plaid SaaS reseller (platform owns Plaid keys)** | Turnkey OAuth Link UX for end users | **Dropped.** Enterprise minimums, per-Item per-product monthly fees, SOC 2 / OAuth audits, and bank-token custody liability are disproportionate for a bootstrapped launch. |
| **C. User-owned Plaid Developer keys only** | 730-day history, peer-to-peer payment detail, liability APRs | **Kept as optional experimental connector (`[plaid]` extra).** Developer signup friction, 10-Item lifetime Trial cap, and Production approval gates make Plaid unsuitable as the default onboarding path. |
| **D. Paid `$5–$9/mo` hosted "Zero-Knowledge Runner"** | Managed nightly Git-push service for non-self-hosters | **Dropped after adversarial review (`3A`).** Server-side plaintext `.bean` + token execution is ephemeral, not cryptographically zero-knowledge; loses on trust and price to a `$0` user-owned GitHub Actions cron and carries unverified SimpleFIN/MX B2B2C proxy & GLBA custody risk. |
| **E. Local-first paid Pro plugin/license key (`$39–$59/yr`)** | Monetizes tax-lot reconciler, transfer pairing, and rules on local installs | **Dropped (`D1`).** Introduces license-key friction and splits the OSS community before proving organic adoption; local CLI stays 100% MIT. |
| **F. 100% MIT local CLI + turnkey free GitHub Actions workflow** | User pays `$1.50/mo` or `$15/yr` directly to SimpleFIN (or connects Lunch Flow) and runs LedgerComb locally or in their own private repo via free scheduled GitHub Actions | **Selected (`D1` / `3A`).** Zero scraping, zero third-party token/ledger custody, zero SaaS hosting cost, maximal developer trust, and clean PR-based automation. |
| **G. Fold ingestion directly into `combsmith/spendcomb` (`spendcomb sync`)** | Single repo and brand to market | **Dropped (`D4`).** `SpendComb` is deliberately read-only-by-default over a minimal 8-field `Transaction` contract; adding stateful holdings, cost-basis rules, and modular `.bean` writing would bloat its core. Keep as a standalone `*Comb` sister product with a clean `--run-spendcomb` handoff hook. |
| **H. Full multi-ledger parity in v1.0 (`Beancount`, `hledger`, `Actual`, `Firefly`)** | Widest day-1 audience | **Deferred (`D2`).** Delays `v1.0` production readiness and multiplies test surface. Ship **`Beancount` + canonical `JSONL`/`CSV` in `v1.0`**; `hledger` moves to `v1.1`, `Actual`/`Firefly` to `v1.2+`. |
| **I. Fabricate `{0.00 USD}` or default to blended `purchase_price` cost lots** | Makes Fava cost-basis charts populate immediately | **Dropped (`D3` / `2A`).** Live validation showed clearing-custodian (`61/61`), workplace 401(k) (`2/2`), and state 529 (`6/6`) holdings emit `"0.00"` for both `cost_basis` and `purchase_price`, and blended `purchase_price` shifts on DRIPs/sales. Default to uncosted Tier 3 tracking; make Tier 2 opt-in only on `"NONE"`-booked accounts. |
| **J. Write pending rows into `transactions.bean` or run unattended LLM categorization** | Earlier visibility and auto-categorization for unseen merchants | **Dropped (`1A` / `D5`).** Pending edits collide with tip/hold/FX settlement, and non-deterministic LLM writes break zero-diff idempotency. Pending rows stay isolated in `pending.jsonl` / optional regenerated `pending.bean`; deterministic YAML/TOML rules run unattended; optional `smart_importer` / BYO-LLM runs strictly in review-only `--suggest` mode. |

## Selected direction

Build **LedgerComb** (`https://ledgercomb.combsmith.com`, standalone `*Comb` sister product to `combsmith/spendcomb`) with five locked pillars (`D1`–`D5`, hardened via adversarial review `1A`–`8A`):

1. **SimpleFIN Protocol (`1.0` GA via Bridge; `2.0` / Lunch Flow / `[plaid]` experimental in `v1.0`) + offline `CSV`/`OFX`/`QFX`** — multi-currency canonical schema from day one, strict DNS-pinned global-IP SSRF guard (with explicit `--allow-private-webhook-host` opt-in for LAN notifiers), and pre-reserved `12/24h` quota guard.
2. **100% MIT open-source local CLI/library + turnkey free GitHub Actions workflow template** (`examples/github-actions/ledgercomb-nightly.yml`, PR-by-default output) — zero paid hosted runner, zero credential custody.
3. **`v1.0` sink wedge: `Beancount` (isolated `bean-check` subprocess) + canonical `JSONL`/`CSV`** (clean `SpendComb` feed; `pending.bean` isolated from `transactions.bean`); `hledger` in `v1.1`, `Actual`/`Firefly` in `v1.2+`.
4. **Tiered Truthful Booking for investments (`2A`):** Tier 1 exact per-lot records with acquisition dates only (CSV overlay or lot records); Tier 2 (position-level aggregate `cost_basis` or `purchase_price > 0` without lot dates) **opt-in** on `"NONE"`-booked accounts (`{<per_unit_cost> <cost_currency>}`, upgradeable to Tier 1 via CSV lot overlay); Tier 3 (both `0`/absent, or default when Tier 2 opt-in is `false`) uncosted unit tracking in dedicated `holdings_units.bean` (`open ... "NONE"`, synthetic equity adjustment, no `pad`) + daily `price` directives — **never** fake `{0.00}` lots.
5. **Deterministic YAML/TOML `Mapping Ruleset` (`beancount_map.yaml`-compatible) + immutability-safe transfer pairing (`ledgercomb_auto: TRUE` digest guard)** for unattended runs; optional redacted `smart_importer` / BYO-LLM suggestions strictly in review-only `--suggest` mode.

## Open questions

- Live soak measurement of SimpleFIN `transaction.id` stability across pending → posted transitions over the 30-consecutive-night unattended soak.
- Live non-USD and protocol `2.0` fixture validation to promote SimpleFIN `2.0`, Lunch Flow, and `[plaid]` from `experimental` to GA.
- Clean extraction of `empower-personal-dashboard`'s Beancount exporter patterns (`#175`, `#176`, `#197`–`#201`) before archiving `combsmith/empower-personal-dashboard`.
