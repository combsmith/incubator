---
artifact: market-research
status: final
---

# Market Research — LedgerComb

- **Slug:** `ledgercomb`
- **Last updated:** 2026-12-25 *(verified via live GitHub API & public pricing checks `2026-12-25`)*

## How it's solved today

Users wanting automated bank, credit-card, loan, and investment data inside plain-text accounting (`Beancount`, `hledger`, `Ledger-CLI`) or self-hosted finance stacks choose among fragmented scripts, broken scrapers, web dashboards, or closed SaaS silos:

| Alternative | Measured Traction / Freshness | What it does well | Where it falls short | Pricing / model |
| :--- | :--- | :--- | :--- | :--- |
| **Unofficial Empower / Personal Capital wrappers** (`haochi/personalcapital`, `combsmith/empower-personal-dashboard`, `personalcapital2`, `empower_personal_capital`) | `haochi` `194★` (last commit `2020-08`); `personalcapital2` `13★` (`2026-11-23`); `pedropaulovc/personal-capital` (`2026-12-25`) | Previously free consolidated balances, holdings, and transactions | `home.personalcapital.com` retired (`301`); Cloudflare `HTTP 403` (`cf-mitigated: challenge`) blocks standard `requests` clients as of `2026-12-25` (cross-tracked in `combsmith/empower-personal-dashboard#243`); ToS/anti-bot risk | Free OSS (broken for unattended `requests` runs) |
| **`robcohen/beangulp-simplefin`** | `2★`, MIT, pushed `2026-11-15` (PyPI) | Clean `beangulp` importer wrapping `simplefin` CLI JSON (`account_mapping`, dedup, `smart_importer`-friendly) | Transactions-focused wrapper; does **not** solve clearing-custodian/401(k)/529 `holdings[]` quirks, tiered truthful cost-basis booking, modular idempotent `.bean` preservation, quota guards, or hosted automation | Free OSS (MIT) |
| **`robcohen/sfin2beancount` & `simplefin/sfin2ledger`** | `0★` (`2025-12-17`, MIT) & `13★` (`2022-09-27`, MIT) | Minimal zero-dependency stdin → stdout Unix pipe (`Expenses:Uncategorized`) | Emits bare uncategorized postings; no investments/holdings, no rules/transfers, no rollback safety, no quota guard; `sfin2ledger` dormant >4 years | Free OSS (MIT) |
| **`beancount/smart_importer`** | `313★`, MIT, pushed `2026-07-26` | ML payee/account suggestions layered onto `beangulp` importers | Suggestion hook only — does not fetch feeds, manage tokens, reconcile investments, or guarantee unattended determinism | Free OSS (MIT) |
| **`apelabs-dev/hermes-finance`** / **`gillespiejameson/personal-finance-tracker`** / **`shrestha-bishal/sure-sync`** | `140★` AGPLv3 (`2026-12-24`) / `61★` MIT (`2026-12-01`) / `17★` (`2026-12-17`) | Self-hosted web dashboards with SimpleFIN/Plaid sync, budgets, and MCP tools | Store state in SQLite/app databases — **not** Git-backed plain-text Beancount ledgers with hand-edit preservation and `bean-check` gating | Free OSS (AGPLv3 / MIT) |
| **Lunch Flow (`lunchflow.app`)** | Commercial service (companion `lunchflow/actual-flow` `62★`, `2026-10-06`) | Global bank sync (MX, GoCardless, Finicity) **exposing a SimpleFIN-compatible server**, plus CSV/OFX/REST/MCP | Sync transport layer only — does not provide modular idempotent Beancount exports, investment lot reconciliation, or `bean-check`-gated Git commits | `\$34.99/yr` (2 conns, `+\$10/yr` each) or `\$5.49/mo` (4 conns, `+\$1/mo` each) |
| **Tiller** | Established commercial SaaS | Reliable Yodlee bank feeds into Google Sheets & Excel | Spreadsheet-first (no Git/Beancount/investment lot workflow) | `\$79/yr` SaaS |
| **Lunch Money** | Established indie SaaS | Developer-friendly REST API, multi-currency, clean UI | Cloud SaaS database; no native Git-versioned plain-text `.bean` output | `\$50–\$100/yr` SaaS |
| **Monarch / Copilot / Quicken Simplifi** | Established consumer SaaS | Polished mobile/web net-worth dashboards with multi-aggregator fallbacks | Closed cloud silos; no Beancount/Git workflows or programmatic ledger control | `\$60–\$144/yr` SaaS *(typical consumer pricing)* |

## The gap

Every existing open-source SimpleFIN → Beancount tool stops at `Expenses:Uncategorized` transaction piping (`0–2★`), while active self-hosted apps (`hermes-finance`, `Actual Budget`, `Sure`) lock data inside app databases. Nobody ships a **battle-tested, MIT-licensed, BYOT plain-text extractor** with:

1. **SimpleFIN Protocol (`1.0`/`2.0`) interoperability:** Supporting SimpleFIN natively unlocks **both** North American coverage via **SimpleFIN Bridge** (`\$15/yr`, up to 25 institutions — empirically verified across **14 connections / 43 accounts / 89 holdings** in our live multi-institution validation) **and** global UK/EU coverage via **Lunch Flow** (`lunchflow.app`, a SimpleFIN-compatible server) at **zero extra protocol code**.
2. **Real-world investment & brokerage normalization:** Solving the messy payload bugs caught during live validation — clearing-custodian cash-only `balance` + packed `"<TICKER> <SECURITY NAME>"` symbols, retail-brokerage `"0.00"` `cost_basis` with valid `purchase_price`, workplace 401(k) blank `symbol=""`, state 529 29-character truncated symbols, and **Tiered Truthful Booking** (never fabricating `{0.00 USD}` cost lots).
3. **Production-grade modular Beancount safety:** Preserving hand-edited splits, comments, `manual_accounts.bean`, and `manual_assets.bean`; fixing `combsmith/empower-personal-dashboard` exporter defects `#175`, `#176`, and `#197`–`#201`; gating every write behind atomic temp-file swap + `beancount.loader.load_file()` rollback; and handing clean JSONL/CSV directly to **`combsmith/spendcomb`**.
4. **Clear non-coercive monetization seam:** 100% MIT local CLI builds trust and adoption, while users who do not run a home Linux box pay `\$5–\$9/mo` for a **Zero-Knowledge Hosted Git-Push Runner** (productizing a Stage 1/Stage 2 `bean-check`-gated publisher).

## Market signal

- **Live ecosystem disruption (Dec 2026):** All four active/legacy Empower Python clients hit the same Cloudflare `HTTP 403` block (`combsmith/empower-personal-dashboard#243`, `wpwilson10/personalcapital2#9`, `pedropaulovc/personal-capital#19`, `ChocoTonic/empower_personal_capital#18`, `haochi/personalcapital#28`). Even `pedropaulovc/personal-capital` added a Cloudflare circuit breaker and headed browser bootstrap on `2026-12-25` — leaving unattended headless plain-text users with zero working Empower scrapers.
- **Proven adjacent demand:** SimpleFIN is rapidly becoming the universal BYOT interchange protocol — adopted by `Actual Budget`, `Sure`/`Maybe` (`sure-sync` `17★`), `hermes-finance` (`140★`), `personal-finance-tracker` (`61★`), and commercial provider `Lunch Flow` (`actual-flow` `62★`). `beancount/smart_importer` (`313★`) confirms strong demand for low-friction Beancount automation.
- **Established willingness to pay:** Consumers already pay `\$15/yr` (SimpleFIN Bridge), `\$34.99+/yr` (Lunch Flow), `\$79/yr` (Tiller), and `\$50–\$144/yr` (Lunch Money / Monarch / Copilot) purely for durable financial data syncs *(published list prices verified Dec 2026; exact conversion rate from MIT CLI users to a `\$5–\$9/mo` hosted runner is an unverified estimate until waitlist/alpha launch)*.

## Risks & unknowns

- **SimpleFIN Bridge Terms-of-Use check *(critical before charging for Hosted Runner)*:** Confirm in writing whether SimpleFIN allows a commercial hosted runner to fetch user-supplied Access URLs on users' behalf (zero credential resale, zero scraping, strictly acting as the user's configured app within the 25-app / `24 req/day` limits).
- **MX upstream dependency & security:** SimpleFIN Bridge relies on MX as its primary aggregation backend. Multi-backend abstraction (SimpleFIN + optional Plaid BYOT + CSV/OFX) mitigates single-vendor lock-in and outage blast radius.
- **Tightening date-window policy:** Live validation captured SimpleFIN's explicit warning that `> 45`-day ranges *"may be capped"* in the future. Nightly syncs must default to `<= 45` days (with `<= 89`-day chunked backfills only on initial onboarding where institutions retain history — `5/13` did in our multi-institution test).
- **Missing cost basis on aggregators:** Live validation confirmed `0/89` holdings carried non-zero `cost_basis` (only `14/89` carried non-zero `purchase_price`). Tiered Truthful Booking + brokerage CSV lot overlay is essential so users understand exact lot accuracy.
- **Beancount `GPL-2.0-only` boundary:** Isolate `beancount` in an optional runtime extra (`[beancount]`) so core `ledgercomb` stays cleanly MIT-licensed.
- **Software-utility boundary:** LedgerComb must remain strictly a deterministic data-transport and plain-text ledger formatting utility — never providing tax, investment, accounting, assurance, or legal advice.
- **CFPB §1033 volatility:** US open-banking rulemaking remains unsettled; aggregator fees and institution support can change.
