---
artifact: prd
status: final
title: "LedgerComb"
created: 2026-12-25
updated: 2026-12-25
---

# PRD — LedgerComb

- **Slug:** `ledgercomb`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/239
- **Seeded from:** `brief.md` · `market-research.md` · `brainstorm.md` · `ost.md` · `_bmad-output/evidence/poc-validation.md`
- **Target Product Repo:** `combsmith/ledgercomb` (`https://ledgercomb.combsmith.com`)
- **Document Purpose:** Defines the `v1.0` product specification, data contract, acceptance criteria, and commercial boundary for LedgerComb — anchored to the Glossary below, backed by anonymized live Phase 1 SimpleFIN Bridge POC evidence (`14` connections, `43` accounts, `1,333` posted + `9` pending transactions, `89` holdings), and ready for adversarial review and story breakdown.

---

## Vision

Every major unofficial Personal Capital / Empower scraper broke in December 2026 when Empower retired `home.personalcapital.com` and gated `pc-api.empower-retirement.com` behind Cloudflare Bot Management (`HTTP 403`, `cf-mitigated: challenge`) for standard Python `requests` clients. Empower offers no public developer API and no native CSV/JSON export for balances, net-worth history, or consolidated holdings — leaving plain-text accounting users stranded between brittle scraping scripts and closed cloud SaaS databases.

**LedgerComb** is a **ToS-compliant, Bring-Your-Own-Token (BYOT) financial-data extractor and Modular Ledger Tree writer** that pulls bank, credit-card, loan, 529, and retirement data over official aggregator APIs (**SimpleFIN Server** protocol `1.0`/`2.0` by default, optional **Plaid BYOT**, and offline **CSV/OFX** files) and writes deterministic, `Decimal`-exact, hand-edit-safe **Beancount** ledgers and canonical **JSONL/CSV** archives.

**Why Now:** Three trends converged in December 2026: (1) Cloudflare permanently closed the last free scraper path (`combsmith/empower-personal-dashboard#243`); (2) **SimpleFIN Bridge** (`\$15/yr`, up to 25 North American institutions) and **Lunch Flow** (`\$34.99/yr+`, global GoCardless/Finicity/MX provider exposing a SimpleFIN-compatible server) converged on one tiny HTTP Basic Auth JSON protocol; and (3) `combsmith/spendcomb` is already live and needs clean, normalized upstream feeds.

**Strategic Thesis:** A **100% MIT open-core local CLI** that handles messy real-world brokerage payloads (clearing-custodian cash-only balances, retail-brokerage `purchase_price` basis, 29-character truncated symbols, `"0.00"` cost bases) better than any `0–2★` pipe script earns developer trust and community adoption; a **paid Zero-Knowledge Runner (`\$5–\$9/mo`)** monetizes managed nightly Git-push convenience for users who do not run a home Linux server `[ASSUMPTION: A-1]`.

---

## Locked Product Decisions & Trade-Offs

| ID | Decision (Locked `2026-12-25`) | What Was Traded Away |
| :--- | :--- | :--- |
| **D1** | **100% MIT open-core local CLI/library + paid Zero-Knowledge Runner (`\$5–\$9/mo`)**, subject to written SimpleFIN Terms-of-Use confirmation `[ASSUMPTION: A-2]`. | Gave up local Pro license-key revenue (`\$39–\$59/yr`) to eliminate activation friction and maximize community trust and `SpendComb` adoption. |
| **D2** | **`v1.0` sinks: `Beancount` (`[beancount]` extra) + canonical `JSONL`/`CSV` only.** `hledger`/`Ledger-CLI` → `v1.1`; `Actual Budget` / `Firefly III` → `v1.2+`. | Gave up day-1 `hledger`/Actual/Firefly users to reach `v1.0` production reliability faster. |
| **D3** | **Tiered Truthful Booking** for `HoldingLot`: use real `cost_basis` or derived `shares × purchase_price` + optional CSV lot overlay; when source reports `"0.00"` for both, book share units + implied daily `price` directives (**never** fake `{0.00 USD}` lots). | Gave up artificially populated Fava cost-basis charts on clearing-custodian, 401(k), and 529 accounts to preserve strict capital-gains and FIFO accounting truthfulness. |
| **D4** | **Standalone `*Comb` sister product** (`combsmith/ledgercomb`, `https://ledgercomb.combsmith.com`) with a clean `--run-spendcomb` post-sync handoff hook. | Gave up single-repo marketing simplicity to keep `SpendComb`'s read-only 8-field anomaly engine small and unbloated. |
| **D5** | **Deterministic YAML/TOML `Mapping Ruleset`** (`beancount_map.yaml`-compatible) + cross-account transfer pairing in core; optional `smart_importer` / BYO-LLM hook restricted to **interactive/draft review mode only**. | Gave up higher unattended auto-categorization rates on unseen merchants to guarantee zero-diff byte idempotency and prevent silent tax-category drift. |

> `[NOTE FOR PM]` **Commercial gate on D1:** Do not turn on paid billing for the Zero-Knowledge Runner until SimpleFIN Bridge confirms in writing that fetching user-supplied Access URLs on users' behalf complies with its Terms of Use.

> `[NOTE FOR PM]` **Hybrid coverage note:** Institutions omitted by MX or requiring manual phone-unlocked codes (e.g., certain corporate cards or employer benefits portals) remain covered via optional `[plaid]` BYOT and offline CSV/OFX imports during `v1.0` soak `[ASSUMPTION: A-6]`.

---

## Target User & JTBD

### Personas

- **P1 — Self-Hosting Beancount Operator (e.g., Maya):** Runs a headless Linux box or Mac mini with a Git-backed Modular Ledger Tree (`20+` bank, card, loan, 529, and retirement accounts), hand-edits retail splits and narrations, and pairs LedgerComb with `SpendComb` and webhook alerts. Drives `FR-1`..`FR-15`.
- **P2 — Cross-Tool Analyst / Migrator (e.g., Devon):** Uses bank CSV/OFX downloads, Plaid Trial keys, or a SimpleFIN Server (`Bridge` or `Lunch Flow`) to keep normalized `JSONL`/`CSV` archives feeding `SpendComb`, custom pandas scripts, or future `hledger`/`Actual` pipelines. Drives `FR-4`, `FR-5`, `FR-6`, `FR-13`, `FR-15`.
- **P3 — Git-Backed Non-Server Subscriber (e.g., Elena):** Keeps a private GitHub Beancount repo and pays `\$15/yr` for SimpleFIN Bridge, but does not maintain a cron box; wants managed nightly `bean-check`-gated commits without surrendering bank passwords. Drives `FR-16`.

### Non-Users (`v1.0`)

- Users seeking a hosted consumer UI replacing Monarch, Copilot, or Fava (`[NON-GOAL for v1.0]`).
- Users wanting direct bank-credential scraping or Cloudflare/MFA evasion (`[NON-GOAL for v1.0]`).
- Users expecting `hledger`, `Actual Budget`, or `Firefly III` native writers in `v1.0` (`v1.1`–`v1.2+` roadmap).
- Users seeking automated tax filing, investment recommendations, or CPA/accounting advice (**Software Utility Only**).

### Jobs To Be Done

- **Functional:** When *I want daily transactions, balances, loans, and investments inside my Git-backed Beancount repo*, I want *an official-API BYOT pipeline that normalizes real-world brokerage quirks, preserves my hand edits, and rolls back broken writes*, so I can *trust my ledger every morning with zero scraping or manual copy-paste*.
- **Contextual (global & multi-broker):** When *I hold accounts across US credit unions, clearing-custodian/retail brokerages, or UK/EU banks (via Lunch Flow)*, I want *one SimpleFIN-protocol client with optional Plaid and CSV overlays*, so I can *cover every institution without writing bespoke scrapers*.
- **Operational:** When *a bank link drops or hits a rate limit*, I want *zero-dollar `status.json` alerts and a hard quota guard*, so I can *fix expired bank consents before missing days without burning my Access URL token*.

### Key User Journeys

- **UJ-1. Maya replaces her broken Empower cron job in 10 minutes.**
  - *Entry state:* Maya owns a SimpleFIN Bridge subscription and a working Modular Ledger Tree (`main.bean`, `accounts.bean`, `manual_accounts.bean`, `manual_assets.bean`, `beancount_map.yaml`).
  - *Path:* She pipes her Setup Token into `ledgercomb claim` (hidden prompt), runs `ledgercomb fetch --days 89` to capture an initial `0o600` snapshot (optionally running `--backfill-chunks` for older 89-day windows), runs `ledgercomb sync --dry-run` to inspect new postings and `HoldingLot` tiers, then runs `ledgercomb sync --write --run-spendcomb`.
  - *Climax:* `bean-check` passes with `0` errors, all `43` accounts update (including previously stale mortgage/charitable funds), and zero hand-edited splits or `manual_assets.bean` entries are touched.
  - *Resolution:* Maya schedules nightly `ledgercomb sync --days 30 --write` (`<= 45d` recommended window) and receives zero-dollar `status.json` health telemetry.
  - *Edge case:* If her Setup Token returns Cloudflare `Error 1010` or `HTTP 403`, the CLI sends its explicit `User-Agent`, redacts `/claim/<REDACTED>`, prints the actionable HTTP status, and leaves prior secrets intact.

- **UJ-2. Maya reconciles retail-brokerage & clearing-custodian investments without fake `\$0` cost lots.**
  - *Entry state:* Nightly snapshot includes retail-brokerage equities (`cost_basis="0.00"`, `purchase_price="250.1250"`), a clearing-custodian IRA (`account.balance="50.00"` cash-only, synthetic holdings summing to `market_value="125,000.00"`, `symbol="ACME ACME CORP COM"`), and a state 529 fund (29-char truncated `symbol="Target Enrollment 2030 Portfo"`).
  - *Path:* Normalizer splits the clearing custodian's leading ticker, derives retail-brokerage `cost_basis = shares × purchase_price`, maps blank/truncated symbols via stable `holding_id` rules, and assigns each position a `Truthful Lot Tier` (Tier 1/2/3).
  - *Climax:* Retail equities keep truthful unit costs; clearing-custodian, 401(k), and 529 positions record exact share units, daily implied `price` directives, and cash + unit `balance` assertions with **zero** fabricated `{0.00 USD}` lots.
  - *Resolution:* Optional brokerage CSV lot overlay can later upgrade any Tier 3 position to Tier 1 without editing code.

- **UJ-3. Devon runs a multi-source archive feeding `SpendComb`.**
  - *Entry state:* Devon pulls checking/cards via Plaid BYOT (`730d` history), global bank via Lunch Flow SimpleFIN Server, and one niche credit union via CSV drop-in.
  - *Path:* All three sources normalize into one `Decimal`-exact canonical `JSONL`/`CSV` archive (`--format jsonl`), deduplicating overlapping pending → posted rows, and trigger `spendcomb scan`.
  - *Climax:* `SpendComb` ingests the canonical archive cleanly with zero duplicate-charge false positives from pending replacements.
  - *Edge case:* A malformed CSV row fails closed with exit `1` without touching the prior archive.

- **UJ-4. Elena subscribes to the Zero-Knowledge Runner (post-`v1.0` commercial tier).**
  - *Entry state:* Elena has a SimpleFIN Access URL and a private GitHub ledger repo with a fine-grained write token scoped only to that repo.
  - *Path:* She supplies her encrypted BYOT tokens; each night a stateless container runs `ledgercomb sync --write`, executes the Atomic Rollback Gate, and pushes a single validated commit to `main` (or opens a PR if configured).
  - *Climax:* Elena wakes up to an updated Git ledger; if a bank re-auth fails, her runner commits nothing and emails/webhooks the `Connection` alert code without dollar amounts.

---

## Glossary

*Use these exact terms across all requirements, journeys, and success metrics — no synonyms.*

- **SimpleFIN Server** — Any HTTPS endpoint implementing SimpleFIN Protocol `1.0` or `2.0` (`GET /info`, `POST /claim/<token>`, `GET /accounts`), including **SimpleFIN Bridge** and **Lunch Flow**.
- **Setup Token** — Single-use Base64-encoded claim URL generated by a SimpleFIN Server and exchanged once via `POST` (`Content-Length: 0`) for an **Access URL**.
- **Access URL** — Long-lived HTTPS URL with embedded HTTP Basic Auth credentials (`user:pass@`), stored strictly `0o600` outside Git and stripped into an `Authorization: Basic` header on every request.
- **Connection** — One authenticated login at one financial institution (from SimpleFIN `connections[]` in v2, or grouped `org.id`/`org.domain` in v1, or one Plaid Item).
- **Canonical Account** — Normalized `Decimal`-exact account record `(id, conn_id, name, institution, account_type, currency, cash_balance, total_value, available_balance, balance_date)`.
- **BalanceSnapshot** — Dated assertion record `(account_id, as_of_date, balance: Decimal, currency, unit_type: cash|share|total)`.
- **Canonical Transaction** — Normalized record `(tx_id, account_id, posted_date, transacted_date, amount: Decimal, currency, status: posted|pending, payee, memo, raw_description, pending_ref, source)`.
- **HoldingLot** — Normalized investment position `(account_id, holding_id, commodity, raw_symbol, description, shares: Decimal, cost_basis: Decimal|None, purchase_price: Decimal|None, market_value: Decimal|None, implied_price: Decimal|None, currency, lot_tier, as_of_date)`.
- **Truthful Lot Tier** — Exact lot-accuracy classification on a `HoldingLot`: **Tier 1** (explicit non-zero `cost_basis` or CSV lot overlay), **Tier 2** (derived `shares × purchase_price` when `cost_basis` is `0`/absent and `purchase_price > 0`), or **Tier 3** (no truthful basis; share units + implied daily `price` directive only, never `{0.00 USD}`).
- **Mapping Ruleset** — User-authored deterministic YAML/TOML configuration (`beancount_map.yaml`-compatible) mapping source account IDs, payee regexes, commodity aliases, and cross-account transfer rules.
- **Modular Ledger Tree** — Multi-file Beancount directory containing `main.bean`, regenerated feed files (`accounts.bean`, `balances.bean`, `holdings.bean`, `prices.bean`), idempotently merged `transactions.bean`, and user-owned untouched files (`manual_accounts.bean`, `manual_assets.bean`, `*_split.bean`).
- **Atomic Rollback Gate** — Write sequence that stages updates to temp files, runs uncached `beancount.loader.load_file()`, rejects any introduced syntax/open/balance error by restoring pre-write snapshots byte-for-byte, and only swaps atomically on `0` new errors.
- **Zero-Knowledge Runner** — Optional managed stateless container executing Stage 1 isolated fetch/export and Stage 2 validated Git push using encrypted per-user BYOT tokens with zero bank passwords or persistent ledger database.

---

## Architecture & Data Contract

Four concentric rings enforce clean licensing, security, and testability:

1. **Ring 0 — Core Engine (MIT, Python `>= 3.12` stdlib + `PyYAML`):** `Decimal`-exact canonical models (`Connection`, `Canonical Account`, `BalanceSnapshot`, `Canonical Transaction`, `HoldingLot`), protocol/SSRF guards, rolling-24h quota guard, schema normalizer, and public `Protocol` seams (`SourceConnector`, `Enricher`, `LedgerSink`, `Notifier`).
2. **Ring 1 — BYOT Connectors:** Built-in `simplefin` (`1.0`/`2.0` + snapshot cache) and `files` (`CSV`/`OFX`/`QFX`), plus optional `[plaid]` extra (`/transactions/sync` cursor + `investments`/`liabilities`).
3. **Ring 2 — Deterministic Rules & Review-Only Hooks:** `Mapping Ruleset` loader (`beancount_map.yaml`-compatible), cross-account transfer pairer, pending → posted deduplicator, and optional review-only `smart_importer` / BYO-LLM suggestion hook (`--suggest` draft output; never invoked silently during `--write`).
4. **Ring 3 — Sinks, Handoffs & Operations:** Optional `[beancount]` writer (`GPL-2.0-only` isolated runtime extra `[ASSUMPTION: A-5]`) with `Atomic Rollback Gate`, built-in `JSONL`/`CSV` canonical archive, optional `--run-spendcomb` hook, zero-dollar `status.json` + webhook alerts, and stateless `Zero-Knowledge Runner` CLI contract. Reusing `combsmith/spendcomb` and `combsmith/empower-personal-dashboard` primitives compresses `v1.0` build time `[ASSUMPTION: A-4]`.

---

## Functional Requirements

### Feature Group A — Secure BYOT Ingestion (`UJ-1`, `UJ-3`)

#### FR-1: SimpleFIN Setup Token Claim
A user can exchange a **Setup Token** for an **Access URL** via stdin pipe or hidden `getpass` prompt (never CLI argv). Realizes `UJ-1`.
- **Testable consequences:**
  - Sends `POST` with `Content-Length: 0` and an explicit application `User-Agent` (avoiding Cloudflare `Error 1010` observed on `Python-urllib`).
  - Refuses non-`https://` schemes, RFC1918/loopback/link-local/CGNAT/multicast IPs, and HTTP redirects (`301`/`302`/`307`/`308`).
  - Persists the validated Access URL atomically at mode `0o600` and never echoes credentials or raw `/claim/<token>` segments in stdout/stderr/exceptions (masks to `/claim/<REDACTED>`).

#### FR-2: SimpleFIN `1.0`/`2.0` Fetch & Snapshot Cache
The connector fetches accounts, transactions, and holdings from any **SimpleFIN Server** (`SimpleFIN Bridge` or `Lunch Flow`) and caches raw JSON at `0o600` for zero-quota replay. Realizes `UJ-1`, `UJ-3`.
- **Testable consequences:**
  - Strips `user:pass@` into `Authorization: Basic` header and includes `User-Agent` and `pending=1` (required by SimpleFIN `1.0`).
  - Parses both v1 (`org`, `errors`) and v2 (`connections`, `conn_id`, `errlist`) payloads seamlessly into canonical models.
  - Default unattended sync requests `<= 45` days (suppressing SimpleFIN's `> 45d` warning); explicit `--start-date` / `--end-date` validates `end > start` and `<= 90` days per chunk.
  - Offline `inspect <snapshot.json>` and `sync --from-snapshot <path>` perform `0` outbound network calls.

#### FR-3: Persistent Rolling-24h Quota Guard
The SimpleFIN connector enforces a hard rolling-24-hour request ceiling before SimpleFIN's `24/day` token-disable threshold. Realizes `UJ-1`.
- **Testable consequences:**
  - Tracks UTC timestamps in `quota.json` (`0o600`) and fails closed (exit `1`, `0` HTTP call) when rolling-24h count reaches the configured cap (default `20`).
  - Releases slots automatically once timestamps age past `86,400` seconds.

#### FR-4: Optional Plaid BYOT Connector (`[plaid]` extra)
Users with Plaid keys can sync Plaid Items into the exact same canonical schema to cover gaps (e.g., `730d` backfills or accounts omitted by MX). Realizes `UJ-3`.
- **Testable consequences:**
  - Uses `/transactions/sync` cursors, applies authoritative `removed[]` deletions *before* deduplication, and maps `investments`/`liabilities` when enabled.
  - Core install works cleanly with `0` Plaid packages installed.

#### FR-5: Offline CSV / OFX / QFX Import
Users can import bank or brokerage `CSV`, `OFX`, and `QFX` files with zero network traffic. Realizes `UJ-3`.
- **Testable consequences:**
  - Supports configurable column/sign presets and rejects malformed rows with line-level diagnostics and exit `1` without corrupting prior archives.

---

### Feature Group B — Canonical Normalization & Investment Truth (`UJ-2`, `UJ-3`)

#### FR-6: `Decimal`-Exact Canonical Schema & Real-World Normalizer
All upstream payloads normalize strictly into `Decimal`-exact canonical objects handling every quirk verified in `_bmad-output/evidence/poc-validation.md` (the Phase 1 POC evidence file; it is not committed to this repo because it derives from live account data — the quirks it verified are enumerated in the bullets below, and a sanitized copy ships in `combsmith/ledgercomb` before story breakdown). Realizes `UJ-2`, `UJ-3`.
- **Testable consequences:**
  - Zero binary `float` arithmetic on any balance, amount, share count, price, or cost basis.
  - Splits packed clearing-custodian `symbol` strings (`"<TICKER> <SECURITY NAME>"` with empty `description`, e.g., `"ACME ACME CORP COM"`) into clean `commodity` ticker + `description`.
  - Computes `total_value = cash_balance + sum(holding.market_value)` when an institution reports cash-only `balance` (e.g., synthetic IRA reporting `balance="50.00"` alongside `holdings market_value="125,000.00"`), first excluding cash-equivalent holdings (sweep/money-market funds or synthetic cash positions mapped via the `Mapping Ruleset`) already reflected in `cash_balance`, so cash is never double-counted.
  - Resolves blank (`symbol=""`) and 29-character truncated symbols (e.g., `"Target Enrollment 2030 Portfo"`) stably via `Mapping Ruleset` commodity map keyed by `holding_id` or full `description`.
  - Treats `"0.00"` `cost_basis` as *missing* (not zero-cost basis).

#### FR-7: Tiered Truthful Booking (`HoldingLot`) & CSV Lot Overlay
Each `HoldingLot` is assigned its exact **Truthful Lot Tier** and exported without ever fabricating fake cost basis. Realizes `UJ-2`.
- **Testable consequences:**
  - **Tier 1:** Requires actual lot-level data (a matched brokerage CSV lot overlay, or a source that reports individual lots with acquisition dates) to emit explicit `{per_unit_cost USD}` lots. A non-zero aggregate position `cost_basis` with no lot detail does not identify individual lots (e.g., 1 share at `10` + 1 share at `30` = 2 shares / `40` basis), so it is retained as an aggregate-basis position (metadata `basis_source: "aggregate_cost_basis"`, average-cost unit price only) until a lot overlay is available.
  - **Tier 2:** `cost_basis` is `0`/absent and `purchase_price > 0` (retail brokerage equities/funds) derives `cost_basis = shares × purchase_price` and tags metadata `basis_source: "purchase_price"`.
  - **Tier 3:** Both `cost_basis` and `purchase_price` are `0`/absent (clearing custodians, workplace 401(k) trusts, state 529 plans) emits share-unit postings/assertions + daily implied `price` directive (`market_value / shares`, rounded to 6 decimals; skipped when `shares` is zero or near-zero, e.g., a liquidated holding or aggregator lag, so no division by zero occurs), **never** `{0.00 USD}`.

#### FR-8: Pending → Posted Reconciliation & Cross-Source Dedup
Repeated fetches and overlapping sources (e.g., SimpleFIN + Plaid cutover) never double-book transactions `[ASSUMPTION: A-3]`. Realizes `UJ-1`, `UJ-3`.
- **Testable consequences:**
  - Exact source-ID matches (`tx_id`) are skipped idempotently only when the incoming record is unchanged from the stored transaction; if `status`, `amount`, or `posted_date` differ (e.g., pending → posted under the same `tx_id`), the stored transaction is updated in place rather than skipped.
  - Authoritative pending removals (Plaid `removed[]`) execute before matching.
  - Pending → posted transitions match explicitly via `pending_ref` when present, or unambiguously via `(account_id, currency, amount_within_tip_tolerance, date_window=7d, normalized_payee)` (`amount_within_tip_tolerance` defaults to `0` but is configurable per account or payee category, e.g., up to `20%` for restaurants/taxis or a fixed hold amount for fuel pre-authorizations) when absent; ambiguous multi-candidate matches retain both flagged for review rather than silently dropping real spend. Tipped or hold-adjusted amounts therefore need a configured tolerance for `SM-5` to be met.

---

### Feature Group C — Deterministic Categorization & Transfer Pairing (`UJ-1`, `UJ-3`)

#### FR-9: Deterministic `Mapping Ruleset` (`beancount_map.yaml`-compatible)
Users configure account mappings, commodity symbols, payee aliases, and regex categorization rules in YAML/TOML. Realizes `UJ-1`.
- **Testable consequences:**
  - Loads legacy `beancount_map.yaml` rules cleanly without breaking existing keys.
  - Identical inputs + identical `Mapping Ruleset` produce byte-identical category assignments on every run.
  - Unmatched transactions fall back cleanly to `Expenses:Uncategorized` / `Income:Uncategorized` (configurable).

#### FR-10: Cross-Account Transfer Pairing
Internal transfers (e.g., checking → credit-card payment, brokerage sweep) pair deterministically without inflating income or expenses. Realizes `UJ-1`.
- **Testable consequences:**
  - Opposite-sign postings across two distinct `Canonical Account`s within a configurable date window (`default: 5d`) route through a clearing account (`Equity:Transfers` default) and tag paired `link` IDs, preserving balance integrity across split-source syncs.
  - Pairing is deterministic: candidates are processed chronologically (ties broken by stable source ID) and each transaction is consumed by at most one pair; a posting with more than one equally valid counterpart (e.g., two identical `$100` transfers inside the window) is left unpaired and flagged for review rather than cross-matched.

#### FR-11: Optional Review-Only ML / BYO-LLM Suggestion Hook
Power users may run `ledgercomb suggest` invoking optional `smart_importer` or a BYO-LLM endpoint to propose rules for uncategorized merchants. Realizes `UJ-1`.
- **Testable consequences:**
  - Outputs human-reviewable YAML rule diffs only; **never** executes during unattended `sync --write` runs and sends zero ledger data outbound unless explicitly invoked by the user.

---

### Feature Group D — Atomic Beancount, Archive, Health & Runner (`UJ-1`–`UJ-4`)

#### FR-12: Modular Idempotent Beancount Writer (`[beancount]` extra)
Decouples and upgrades `empower_personal_dashboard/beancount.py` patterns to manage a **Modular Ledger Tree** without destroying manual work. Realizes `UJ-1`, `UJ-2`.
- **Testable consequences:**
  - Regenerates only feed-owned entries inside `accounts.bean`, `balances.bean`, `holdings.bean`, and `prices.bean` — **never** touches `manual_accounts.bean`, `manual_assets.bean`, or third-party `*.bean` files.
  - Preserves existing hand-edited narrations, categories, split postings, comments, and `Removed on purpose` blocks in `transactions.bean`.
  - Fixes all seven known exporter defects from `combsmith/empower-personal-dashboard`: cost-less lot sweep (`#175`), 6-decimal rounding assertions (`#176`), non-sweep share transfers (`#197`), stock dividends/splits (`#198`), missing trailing blank line (`#199`), symlinked ancestor paths (`#200`), and 401(k) Cash/ticker-less unit booking (`#201`).
  - Re-exporting an unchanged snapshot yields a `0`-byte diff.

#### FR-13: `Atomic Rollback Gate`
Every ledger write validates integrity before replacing live files. Realizes `UJ-1`, `UJ-2`.
- **Testable consequences:**
  - Stages output to temp files, runs uncached `beancount.loader.load_file()`, and compares staged errors against the pre-write baseline by stable identity (error type + source file + normalized message, not line number), so a write that fixes one existing error but introduces another is still rejected.
  - If any syntax, duplicate-`open`, or balance error is introduced, rolls back byte-for-byte, leaves the live Modular Ledger Tree untouched, and exits `2` with account/line diagnostics.
  - Persistent sync state (Plaid cursors, SimpleFIN snapshot caches) is staged with the ledger write and committed only after validation succeeds; a rollback discards it, so the next run refetches the same transactions and none are silently lost. The `quota.json` request timestamps are the exception: they are recorded at request time, independent of rollback, because the upstream quota is consumed even when validation fails.

#### FR-14: Canonical `JSONL`/`CSV` Archive & `SpendComb` Handoff
Every sync can emit deterministic normalized archives consumable by `SpendComb` and external tools. Realizes `UJ-3`.
- **Testable consequences:**
  - Writes `transactions.jsonl`, `balances.jsonl`, `holdings.jsonl` (and optional `.csv`), passing `spendcomb scan <path> --format auto` with `0` parser errors.
  - `--run-spendcomb` triggers `SpendComb` read-only after a clean write and forwards exit codes cleanly.

#### FR-15: Zero-Dollar Health Telemetry (`status.json`) & `Notifier`
Operators receive timely alerts on stale connections, `errlist`/`errors` failures, and quota headroom without exposing dollar figures. Realizes `UJ-1`, `UJ-4`.
- **Testable consequences:**
  - Writes `status.json` containing state (`Healthy`, `Attention needed`, `Degraded`), counts, oldest `balance-date`, stale accounts (`> 7d`), and rolling quota used — **zero dollar amounts or account numbers** (`regex`-verified in tests).
  - Filters expected informational warnings (e.g., SimpleFIN `> 45d` notice) from error alerts.
  - Supports pluggable webhook (`ntfy`/Discord/Slack/Home Assistant) delivery with explicit HTTP timeouts.

#### FR-16: Stateless `Zero-Knowledge Runner` Contract & CLI Defaults
The CLI runs identically on a laptop, cron box, or stateless managed container. Realizes `UJ-1`, `UJ-4`.
- **Testable consequences:**
  - Defaults strictly to `--dry-run` (writes require explicit `--write`).
  - Exits `0` (clean), `2` (review / rollback / stale / `Connection` error), or `1` (fatal config/network/quota error).
  - Supports `--json` machine output and Stage 1 (no Git token, read-only code) / Stage 2 (external validated Git push) separation via `publish_ready.json`.

---

## Non-Functional Requirements

- **Zero Scraping / Anti-Bot Compliance:** Official APIs (`SimpleFIN`, `Plaid`) and user-supplied files only; `0` browser stealth, TLS impersonation, or password storage.
- **Security & Privacy:** Secrets strictly `0o600` outside Git; zero secrets/tokens/claim-URL hex segments in logs, argv, or exceptions; SSRF IP blocklist + redirect refusal on every outbound request; `status.json` verified free of dollar amounts and account numbers.
- **Financial Precision:** `100%` `decimal.Decimal` arithmetic (`0` binary `float` operations in money/share/price paths).
- **Performance:** Normalize + export `25,000` transactions / `400+` balance assertions in `< 3.0s` (excluding `beancount.loader` cold parse) and stay under `256 MiB` RSS.
- **Idempotency & Reliability:** `0`-byte diff on re-running identical inputs; atomic temp-file writes with `os.replace` and `fsync`.
- **Minimal Core & Licensing:** Core requires Python `>= 3.12` stdlib + `PyYAML` only (MIT License). `beancount` (`GPL-2.0-only`) and `plaid-python` are strictly optional runtime extras (`[beancount]`, `[plaid]`).
- **Software-Utility Boundary:** Deterministic data-transport and plain-text ledger formatting utility only — never provides tax, investment, accounting, assurance, or legal advice.

---

## Success Metrics

| ID | Metric | Target (`v1.0` Graduation) |
| :--- | :--- | :--- |
| **SM-1** | Unattended soak reliability | `30` consecutive nightly runs (`0` WAF blocks, `0` quota breaches, `100%` `bean-check` pass) |
| **SM-2** | Multi-institution coverage | `>= 43` live SimpleFIN accounts + optional Plaid fallback; `15` manual assets preserved untouched |
| **SM-3** | Byte-level idempotency & hand-edit safety | `0`-byte diff on re-exported identical snapshot; `0` lost hand-edited lines across `1,000+` property-based tests |
| **SM-4** | Truthful lot accuracy | `0` fabricated `{0.00 USD}` cost lots across clearing-custodian/retail/401(k)/529 fixtures |
| **SM-5** | `SpendComb` interoperability | `100%` clean ingestion of canonical `JSONL` export in `spendcomb scan --format auto` with `0` duplicate-pending false positives |
| **SM-6** | Clean install & CI bar | `pip install . && ledgercomb sync --from-snapshot ...` passes in clean `python:3.12-slim` container (`PyYAML` only); `>= 85%` coverage, `ruff`, `mypy --strict`, `gitleaks` clean |

### Counter-Metrics (Guardrails Against Gaming)

- **CM-1 — Zero Silent Data Drops:** `0` transactions silently dropped during ambiguous pending → posted deduplication (must surface for review).
- **CM-2 — Zero False Basis Fabrication:** `0` synthetic `{0.00 USD}` or invented market-price cost lots written as Tier 1/2.
- **CM-3 — Zero Quota Burn:** `0` SimpleFIN token-disable events (`24/day` limit never hit).
- **CM-4 — Zero Secret/Balance Leakage:** `0` dollar figures, account numbers, Access URLs, or claim tokens in `status.json`, logs, or error strings.

---

## Scope & Non-Goals

**In Scope (`v1.0`):** `SimpleFIN` (`1.0`/`2.0` — Bridge + Lunch Flow), optional `[plaid]`, offline `CSV`/`OFX`/`QFX`, `20/24h` quota guard, real-world schema normalizer (clearing-custodian/retail-brokerage/401(k)/529 quirks), **Tiered Truthful Booking** + CSV lot overlay, deterministic `beancount_map.yaml`-compatible `Mapping Ruleset` + transfer pairing + review-only ML/LLM suggestion hook, modular idempotent `Beancount` writer (`#175`/`#176`/`#197`–`#201` fixed), `Atomic Rollback Gate`, canonical `JSONL`/`CSV` + `--run-spendcomb`, zero-dollar `status.json` + webhooks, and stateless runner contract.

**Explicit Non-Goals:**
- `[NON-GOAL for v1.0]` `hledger` / `Ledger-CLI` exporter (`v1.1`).
- `[NON-GOAL for v1.0]` `Actual Budget` / `Firefly III` native writers (`v1.2+`).
- `[NON-GOAL for v1.0]` Managed `Zero-Knowledge Runner` SaaS billing/hosting deployment (contract ships in `v1.0`; SaaS launch is `v1.1` gated on SimpleFIN ToS `[ASSUMPTION: A-2]`).
- `[NON-GOAL for v1.0]` Screen scraping, Playwright/Selenium bank login automation, TLS impersonation, or Cloudflare/CAPTCHA bypasses.
- `[NON-GOAL for v1.0]` Tax preparation, investment advice, accounting opinions, or legal advice.

---

## Open Questions

1. **SimpleFIN Bridge Terms of Use (`D1` commercial gate):** Does SimpleFIN allow a commercial Zero-Knowledge Runner to fetch user-supplied Access URLs on behalf of paying subscribers? *(Obtain written confirmation before charging for the hosted tier.)*
2. **Hosted-tier positioning:** How should the `\$5–\$9/mo` Zero-Knowledge Runner differentiate against a free user-owned scheduled GitHub Actions workflow?
3. **Adversarial accounting/security review:** Validate Tier 2/3 Beancount posting semantics, late-arriving transfer legs, pending → posted mutation boundaries, and directive-injection protections before writing Ring 0/3 code.

---

## Assumptions

- **A-1:** Users who already pay `\$15/yr` for SimpleFIN Bridge or `\$34.99+/yr` for Lunch Flow and value Git-backed Beancount repos will convert at a non-zero rate to a `\$5–\$9/mo` Zero-Knowledge Runner `[ASSUMPTION: A-1]`. *(Validate post-`v1.0` via waitlist.)*
- **A-2:** SimpleFIN Bridge's Terms of Use permit a commercial hosted runner to fetch user-supplied Access URLs without credential resale `[ASSUMPTION: A-2]`. *(Validate in writing before launching billing.)*
- **A-3:** SimpleFIN `transaction.id` remains stable across pending → posted transitions for most MX-backed institutions, with fallback date/amount/payee matching handling exceptions `[ASSUMPTION: A-3]`. *(Measure during 14–30 day unattended soak.)*
- **A-4:** Reusing `combsmith/spendcomb`'s SimpleFIN/SSRF primitives and `combsmith/empower-personal-dashboard`'s Beancount exporter patterns cuts `v1.0` engineering effort to ~3–4 weeks `[ASSUMPTION: A-4]`.
- **A-5:** Isolating `beancount` (`GPL-2.0-only`) behind an optional runtime extra (`[beancount]`) keeps the MIT core license cleanly enforceable `[ASSUMPTION: A-5]`. *(Standard pattern matching `fava` and `spendcomb`.)*
- **A-6:** Combining SimpleFIN with optional Plaid BYOT and CSV/OFX covers institutions omitted by any single aggregator `[ASSUMPTION: A-6]`.

---

## Post-v1.0 Roadmap & Backlog

- **`v1.1` — `hledger` / `Ledger-CLI` Sink + Zero-Knowledge Runner Alpha:** Emit journal entries, `P` price directives, and balance assertions; pilot stateless Git-push runner *(gated on SimpleFIN ToS written clearance)*.
- **`v1.2` — `Actual Budget` & `Firefly III` Writers:** Add native REST/bridge sinks reading the same canonical archive.
- **Backlog — Periodic Real-Estate Valuation Updater (`manual_assets.bean`):** Fetch estimated market values for configured residential properties on a configurable weekly/monthly cadence and append dated `pad` + `balance` (or unrealized appreciation) directives to `manual_assets.bean` behind the `Atomic Rollback Gate` — evaluating **official/licensed property-valuation APIs** (Bridge Interactive Zestimate API, RentCast, Parcl Labs, ATTOM, county tax-assessor open data) plus user-supplied Zillow/Redfin snapshots so updates remain 100% ToS- and anti-bot-compliant (zero CAPTCHA/WAF scraping).
