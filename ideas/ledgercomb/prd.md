---
artifact: prd
status: final
title: "LedgerComb"
created: 2026-12-25
updated: 2026-12-26
---

# PRD — LedgerComb

- **Slug:** `ledgercomb`
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/239
- **Seeded from:** `brief.md` · `market-research.md` · `brainstorm.md` · `ost.md` · `_bmad-output/evidence/poc-validation.md` *(uncommitted local POC evidence)*
- **Target Product Repo:** `combsmith/ledgercomb` (`https://ledgercomb.combsmith.com`)
- **Document Purpose:** Adversarial-review-hardened `v1.0` product specification incorporating founder decisions `1A`–`8A`, defining the data contract, security/accounting invariants, acceptance criteria, and software-utility boundary for LedgerComb — anchored to the Glossary below, backed by anonymized Phase 1 SimpleFIN Bridge POC evidence (`14` connections, `43` accounts, `1,333` posted + `9` pending transactions, `89` holdings), and ready for Ring 0–3 story breakdown and implementation.

---

## Vision

Every major unofficial Personal Capital / Empower scraper broke in December 2026 when Empower retired `home.personalcapital.com` and gated `pc-api.empower-retirement.com` behind Cloudflare Bot Management (`HTTP 403`, `cf-mitigated: challenge`) for standard Python `requests` clients. Empower offers no public developer API and no native CSV/JSON export for balances, net-worth history, or consolidated holdings — leaving plain-text accounting users stranded between brittle scraping scripts and closed cloud SaaS databases.

**LedgerComb** is a **100% MIT open-source, ToS-compliant, Bring-Your-Own-Token (BYOT) financial-data extractor and Modular Ledger Tree writer** that pulls bank, credit-card, loan, 529, and retirement data over official aggregator APIs (**SimpleFIN Protocol `1.0`** via SimpleFIN Bridge **GA**, offline **CSV/OFX/QFX** **GA**, and **SimpleFIN `2.0` / Lunch Flow / `[plaid]` BYOT** marked **experimental** in `v1.0`) and writes deterministic, `Decimal`-exact, hand-edit-safe **Beancount** ledgers and canonical **JSONL/CSV** archives.

**Why Now:** Three trends converged in December 2026: (1) Cloudflare closed the last free scraper path (`combsmith/empower-personal-dashboard#243`); (2) **SimpleFIN Bridge** (`$15/yr`, up to 25 North American institutions) and **Lunch Flow** (`$34.99/yr+`, global GoCardless/Finicity/MX provider exposing a SimpleFIN-compatible server) converged on one tiny HTTP Basic Auth JSON protocol; and (3) `combsmith/spendcomb` is already live and needs clean, normalized upstream feeds.

**Strategic Thesis:** A **100% MIT local CLI plus a turnkey `$0/mo` GitHub Actions workflow template** that handles messy real-world brokerage payloads (clearing-custodian cash-only balances, retail-brokerage `purchase_price` quirks, 29-character truncated symbols, `"0.00"` cost bases) and directive-injection hazards better than any `0–2★` pipe script earns developer trust without custodying anyone's tokens or plaintext ledgers `[ASSUMPTION: A-1]`.

---

## Locked Product Decisions & Trade-Offs

| ID | Decision (Locked `2026-12-25` / Hardened `2026-12-26`) | What Was Traded Away |
| :--- | :--- | :--- |
| **D1 (`3A`)** | **100% MIT open-source local CLI/library + turnkey free GitHub Actions workflow template** (`examples/github-actions/ledgercomb-nightly.yml`). Paid hosted runner deferred indefinitely (`[NON-GOAL]`). | Gave up speculative `$5–$9/mo` SaaS hosting revenue to avoid custodying plaintext ledgers/tokens, eliminate "zero-knowledge" overclaims, and beat free GitHub Actions on trust and cost. |
| **D2** | **`v1.0` sinks: `Beancount` (isolated `bean-check` subprocess via `[beancount]` extra) + canonical `JSONL`/`CSV` only.** `hledger`/`Ledger-CLI` → `v1.1`; `Actual Budget` / `Firefly III` → `v1.2+`. | Gave up day-1 `hledger`/Actual/Firefly users to reach `v1.0` production reliability faster. |
| **D3 (`2A`)** | **Tiered Truthful Booking (`HoldingLot`):** Tier 1 requires exact per-lot records with acquisition dates (CSV lot overlay or upstream lot records); Tier 2 (position-level aggregate basis without lot dates — covering both non-zero `cost_basis` and `purchase_price > 0` via `{<per_unit_cost> <cost_currency>}`) is **opt-in** on `"NONE"`-booked accounts and upgradeable to Tier 1 via CSV lot overlay; Tier 3 (both `0`/absent, or default when Tier 2 opt-in is `false`) writes uncosted units in dedicated regenerated `holdings_units.bean` (`open ... "NONE"`, synthetic equity adjustment, **no `pad`**) + daily `price` directives (**never** fake `{0.00}` lots). | Gave up populated Fava cost-basis charts on accounts lacking per-lot records to preserve strict FIFO/capital-gains truthfulness and `STRICT` booking stability. |
| **D4** | **Standalone `*Comb` sister product** (`combsmith/ledgercomb`, `https://ledgercomb.combsmith.com`) with a clean `--run-spendcomb` post-sync handoff hook. | Gave up single-repo marketing simplicity to keep `SpendComb`'s read-only 8-field anomaly engine small and unbloated. |
| **D5 (`1A`, `5A`)** | **Deterministic YAML/TOML `Mapping Ruleset`** (`beancount_map.yaml`-compatible) + pending isolation (`pending.bean`/`pending.jsonl` only) + `ledgercomb_auto: TRUE`-guarded transfer pairing; optional redacted `smart_importer` / BYO-LLM hook restricted to **review-only `--suggest` mode**. | Gave up pending entries inside `transactions.bean`, retroactive mutation of edited transfers, and unattended LLM guesses to guarantee zero-diff byte idempotency and strict hand-edit preservation. |

> **v1.0 Connector Maturity (`6A`):** **GA** = SimpleFIN Protocol `1.0` (SimpleFIN Bridge US/USD) + offline `CSV`/`OFX`/`QFX`. **Experimental / Beta** = SimpleFIN Protocol `2.0`, Lunch Flow (UK/EU multi-currency & 90-day PSD2 re-consent), and `[plaid]` BYOT (schema-fixture-tested in `v1.0`; promoted to GA only after live non-USD, v2, and Plaid soak passes).

---

## Target User & JTBD

### Personas

- **P1 — Self-Hosting Beancount Operator (e.g., Maya):** Runs a headless Linux box or Mac mini with a Git-backed Modular Ledger Tree (`bank`, `card`, `loan`, `529`, and `retirement` accounts), hand-edits retail splits and narrations, and pairs LedgerComb with `SpendComb` and LAN/cloud webhook alerts. Drives `FR-1`..`FR-16`.
- **P2 — Cross-Tool Analyst / Migrator (e.g., Devon):** Uses bank CSV/OFX downloads, experimental Plaid Trial keys, or a SimpleFIN Server (`Bridge` GA or `Lunch Flow` experimental) to keep normalized `JSONL`/`CSV` archives feeding `SpendComb`, custom pandas scripts, or future `hledger`/`Actual` pipelines. Drives `FR-2`, `FR-4`, `FR-5`, `FR-6`, `FR-8`, `FR-14`.
- **P3 — Git-Backed Non-Server Operator (e.g., Elena):** Keeps a private GitHub Beancount repo and pays `$15/yr` for SimpleFIN Bridge, but does not maintain a cron box; runs the turnkey **`$0/mo` GitHub Actions workflow template** inside her own repo with her own Secrets and PR-gated updates. Drives `FR-15`, `FR-16`.

### Non-Users (`v1.0`)

- Users seeking a hosted SaaS ledger runner or consumer UI replacing Monarch, Copilot, or Fava (`[NON-GOAL]`).
- Users wanting direct bank-credential scraping or Cloudflare/MFA evasion (`[NON-GOAL]`).
- Users expecting `hledger`, `Actual Budget`, or `Firefly III` native writers in `v1.0` (`v1.1`–`v1.2+` roadmap).
- Users seeking automated tax filing, investment recommendations, security audits, or CPA/accounting advice (**Software Utility Only**).

### Jobs To Be Done

- **Functional:** When *I want daily transactions, balances, loans, and investments inside my Git-backed Beancount repo*, I want *an official-API BYOT pipeline that normalizes real-world brokerage quirks, isolates pending rows, escapes untrusted strings, preserves my hand edits, and rolls back broken writes*, so I can *trust my ledger every morning with zero scraping or manual copy-paste*.
- **Contextual (multi-currency & multi-broker):** When *I hold accounts across US credit unions, clearing-custodian/retail brokerages, or UK/EU banks (experimental via Lunch Flow)*, I want *one multi-currency SimpleFIN-protocol client with optional Plaid and CSV overlays*, so I can *cover every institution without writing bespoke scrapers*.
- **Operational:** When *a bank link drops or nears a rate limit*, I want *allowlist-schema `status.json` alerts (zero dollar amounts or raw error strings) and a pre-reserved quota guard*, so I can *fix expired bank consents before missing days without burning my Access URL token*.

### Key User Journeys

- **UJ-1. Maya replaces her broken Empower cron job in 10 minutes.**
  - *Entry state:* Maya owns a SimpleFIN Bridge subscription (dedicated Setup Token for this host) and a working Modular Ledger Tree (`main.bean`, `accounts.bean`, `manual_accounts.bean`, `manual_assets.bean`, `beancount_map.yaml`).
  - *Path:* She pipes her Setup Token into `ledgercomb claim` (hidden prompt, after pre-flight writable-dir check), runs `ledgercomb fetch --days 45` (or opt-in `--days 89 --backfill-chunks` for best-effort history) to capture a `0o600` snapshot, runs `ledgercomb sync --dry-run` to inspect new settled postings, `pending.bean`, and `HoldingLot` tiers, then runs `ledgercomb sync --write --run-spendcomb`.
  - *Climax:* The secret-free `bean-check` subprocess passes on the staged tree with an empty multiset error diff (`Counter(staged) - Counter(baseline) == empty`), all configured institution accounts update, pending charges stay cleanly outside `transactions.bean`, and zero hand-edited splits or `manual_assets.bean` entries are touched.
  - *Resolution:* Maya schedules nightly `ledgercomb sync --days 45 --write` (`44d` UTC span) and receives allowlist-schema `status.json` health telemetry.
  - *Edge case:* If her Setup Token returns Cloudflare `Error 1010` or `HTTP 403`, the CLI sends its explicit `User-Agent`, redacts `/claim/<REDACTED>` and `user:pass@`, prints the actionable HTTP status, and leaves prior secrets intact.

- **UJ-2. Maya reconciles retail-brokerage & clearing-custodian investments without fake `$0` or mutating cost lots.**
  - *Entry state:* Nightly snapshot includes retail-brokerage equities (`cost_basis="0.00"`, `purchase_price="250.1250"`), a clearing-custodian IRA (`balance_mode: cash_only`, `account.balance="50.00"` alongside non-sweep holdings summing to `market_value="125,000.00"`, `symbol="ACME ACME CORP COM"`), and a state 529 fund (29-char truncated `symbol="Target Enrollment 2030 Portfo"`).
  - *Path:* Normalizer applies explicit `balance_mode` (excluding mapped cash sweeps), applies ticker overrides before space-splitting, maps blank/truncated symbols via `(conn_id, account_id, holding_id)` + full `description`, and assigns each position its `Truthful Lot Tier` (Tier 3 when both `cost_basis` and `purchase_price` are `0`/absent or when Tier 2 opt-in is `false`; Tier 2 opt-in for position-level aggregate basis without lot dates).
  - *Climax:* Clearing-custodian, 401(k), 529, and default retail positions write cleanly to regenerated `holdings_units.bean` (`open ... "NONE"`, synthetic equity adjustment, no `pad`) plus daily `price` directives — with **zero** fabricated `{0.00}` lots and **zero** silent `STRICT` booking failures on DRIPs.
  - *Resolution:* Upgrading a Tier 2 or Tier 3 account later with a brokerage CSV lot overlay transitions it cleanly to Tier 1 via a dedicated costed account or date-bounded cutover transaction.

- **UJ-3. Devon runs a multi-source archive feeding `SpendComb`.**
  - *Entry state:* Devon pulls checking/cards via experimental Plaid BYOT, global bank via experimental Lunch Flow SimpleFIN Server (`EUR`/`GBP`), and one niche credit union via CSV drop-in.
  - *Path:* All three sources normalize using compound `(source, conn_id, account_id, id)` keys into `Decimal`-exact multi-currency canonical `transactions.jsonl` + `pending.jsonl` (primary archive), correlating pending → posted replacements without mutating settled entries, plus a `SpendComb`-compatible `transactions.csv` (`account`/`pending_tx_id` headers, inflow-positive / outflow-negative sign) passed to `spendcomb scan <transactions.csv> --format csv --csv-amount-sign outflow_negative`.
  - *Climax:* `SpendComb` ingests `transactions.csv` cleanly with `0` parser errors and `0` duplicate-pending false positives.
  - *Edge case:* A malformed CSV row fails closed with exit `1` without touching the prior archive.

- **UJ-4. Elena automates nightly PRs in her own private GitHub repo (`$0/mo`).**
  - *Entry state:* Elena stores her Beancount repo privately on GitHub, creates a dedicated SimpleFIN Setup Token exclusively for CI, and copies `examples/github-actions/ledgercomb-nightly.yml` with `SIMPLEFIN_ACCESS_URL` in GitHub Actions Secrets.
  - *Path:* Each night, the workflow runs Stage 1 (`ledgercomb sync --write` with cached encrypted/restored `quota.json` + sync cursors, no Git push token), runs the secret-free `bean-check` subprocess, and hands `publish_ready.json` to Stage 2, which validates a strict file allowlist (feed-owned `.bean`/archive paths only; rejects `.github/**`, symlinks, `..`) and opens/updates a PR against `main`.
  - *Climax:* Elena wakes up to a clean, reviewable PR (or skips merges on bank re-auth errors); no LedgerComb-operated or other vendor server ever sees her tokens or ledgers. GitHub is a trusted third party in this setup: it hosts her private repo (the ledger) and exposes the Access URL secret to the workflow run, so she accepts GitHub's trust boundary.

---

## Glossary

*Use these exact terms across all requirements, journeys, and success metrics — no synonyms.*

- **SimpleFIN Server** — Any HTTPS endpoint implementing SimpleFIN Protocol `1.0` (`GA` via SimpleFIN Bridge) or `2.0` (`experimental`, including Lunch Flow): `GET /info`, `POST /claim/<token>`, `GET /accounts`.
- **Setup Token** — Single-use Base64-encoded claim URL generated by a SimpleFIN Server and exchanged once via `POST` (`Content-Length: 0`) for an **Access URL**. Issue one dedicated Setup Token per host or app.
- **Access URL** — Long-lived HTTPS URL with embedded HTTP Basic Auth credentials (`user:pass@`), stored strictly `0o600` outside Git (or in the user's own GitHub Actions Secrets) and stripped into an `Authorization: Basic` header on every request.
- **Connection** — One authenticated login at one financial institution (from SimpleFIN `connections[]` in v2, or grouped `org.id`/`org.domain` in v1, or one Plaid Item).
- **Canonical Account** — Normalized `Decimal`-exact account record `(source, conn_id, id, name, institution, account_type, currency, balance_mode, cash_balance, total_value, available_balance, balance_date)`.
- **BalanceSnapshot** — Dated assertion record `(source, conn_id, account_id, as_of_date, balance: Decimal, currency, unit_type: cash|share|total)`.
- **Canonical Transaction** — Normalized record `(source, conn_id, tx_id, account_id, posted_date, transacted_date, amount: Decimal, currency, status: posted|pending, payee, memo, raw_description, pending_ref)`.
- **HoldingLot** — Normalized investment position `(source, conn_id, account_id, holding_id, commodity, raw_symbol, description, shares: Decimal, cost_basis: Decimal|None, purchase_price: Decimal|None, market_value: Decimal|None, market_value_currency, cost_currency: str|None, fx_rate: Decimal|None, implied_price: Decimal|None, lot_tier, as_of_date, lots: list[LotDetail])`. A **LotDetail** `(lot_id, acquired_date, shares: Decimal, per_unit_cost: Decimal, cost_currency)` is populated only for Tier 1 (CSV lot overlay or upstream lot records) and is retained in `holdings.jsonl` so dated lots can be emitted and replayed from the archive.
- **Truthful Lot Tier** — Exact lot-accuracy classification on a `HoldingLot`: **Tier 1** (exact per-lot records with acquisition dates — CSV lot overlay or lot-level upstream records, emitted as `{per_unit_cost <cost_currency>, YYYY-MM-DD}`), **Tier 2** (position-level aggregate basis without lot dates — covering both non-zero `cost_basis` when `shares > 0` and `purchase_price > 0`, **opt-in** via `allow_estimated_avg_basis: true` on `"NONE"`-booked accounts as `{<per_unit_cost> <cost_currency>}`, tagged `aggregate_cost_basis` or `estimated_avg_purchase_price`, not FIFO accurate, upgradeable to Tier 1 via CSV lot overlay), or **Tier 3** (both `cost_basis` and `purchase_price` are `0`/absent, or default uncosted unit tracking when Tier 2 opt-in is `false`, in `holdings_units.bean` + daily `price` directives; never `{0.00}` lots).
- **Mapping Ruleset** — User-authored deterministic YAML/TOML configuration (`beancount_map.yaml`-compatible) mapping source account IDs, `balance_mode`, cash-sweep exclusions, ticker overrides, payee regexes, commodity aliases, and transfer rules.
- **Modular Ledger Tree** — Multi-file Beancount directory containing `main.bean`, regenerated feed files (`accounts.bean`, `balances.bean`, `holdings_units.bean`, `prices.bean`, optional `pending.bean`), idempotently merged settled-only `transactions.bean`, and user-owned untouched files (`manual_accounts.bean`, `manual_assets.bean`, `*_split.bean`).
- **Atomic Rollback Gate** — Pre-swap temp-tree validation and staging sequence using same-filesystem `.ledgercomb-staging/`, strict `plugin` refusal (unless explicitly opted in), secret-free `bean-check` subprocess validation of the staged tree **before** swapping live files, multiset error-count diff (`Counter(staged) - Counter(baseline) == empty`) keyed by `(error_type, ledger_root_relative_path, entry_date_if_present, line_number_stripped_message)`, atomic swap only on empty diff, and `fsync` + backup-manifest restore strictly for startup crash recovery if a multi-file swap is interrupted mid-flight.

---

## Architecture & Data Contract

Four concentric rings enforce clean licensing, security, and testability:

1. **Ring 0 — Core Engine (MIT, Python `>= 3.12` stdlib + `PyYAML`):** `Decimal`-exact multi-currency canonical models, DNS-pinned SSRF/TLS/redaction guards, pre-reserved rolling-24h quota guard, schema normalizer, safe Beancount string escaper, and public `Protocol` seams (`SourceConnector`, `Enricher`, `LedgerSink`, `Notifier`).
2. **Ring 1 — BYOT Connectors:** Built-in `simplefin` (`1.0` GA via Bridge; `2.0` / Lunch Flow `experimental`) + snapshot cache, built-in `files` (`CSV`/`OFX`/`QFX` GA), and optional `[plaid]` extra (`experimental`).
3. **Ring 2 — Deterministic Rules & Review-Only Hooks:** `Mapping Ruleset` loader (`yaml.safe_load` / `tomllib.loads` with size/depth/ReDoS guards), pending isolation + correlation engine, `ledgercomb_auto: TRUE`-guarded cross-account transfer pairer, and optional PII-redacted review-only `smart_importer` / BYO-LLM suggestion hook (`--suggest` draft output; never invoked during `--write`).
4. **Ring 3 — Sinks, Handoffs & Automation:** Optional `[beancount]` writer (`GPL-2.0-only` isolated runtime extra, validated via **secret-free `bean-check` subprocess** `[ASSUMPTION: A-5]`), built-in primary canonical `JSONL` archive (`transactions.jsonl`, `pending.jsonl`, `balances.jsonl`, `holdings.jsonl`) plus `SpendComb`-compatible `transactions.csv` (and optional companion `.csv` exports), optional `--run-spendcomb` hook, allowlist-schema zero-dollar `status.json` + webhook notifier, and turnkey GitHub Actions Stage 1/Stage 2 PR workflow template. Reusing `combsmith/spendcomb` and `combsmith/empower-personal-dashboard` primitives compresses `v1.0` build time `[ASSUMPTION: A-4]`.

---

## Functional Requirements

### Feature Group A — Secure BYOT Ingestion (`UJ-1`, `UJ-3`)

#### FR-1: SimpleFIN Setup Token Claim
A user can exchange a **Setup Token** for an **Access URL** via stdin pipe or hidden `getpass` prompt (never CLI argv). Realizes `UJ-1`.
- **Testable consequences:**
  - Runs a pre-flight writable-directory + `fsync` check *before* sending `POST /claim/<token>` so a single-use token is never burned on local disk/permission failure.
  - Sends `POST` with `Content-Length: 0` and an explicit application `User-Agent` (avoiding Cloudflare `Error 1010` observed on `Python-urllib`).
  - Uses the DNS-pinned global-IP-only SSRF guard (see NFRs), refusing non-`https://` schemes, non-443 ports, all non-global IPv4/IPv6 ranges (including IPv4-mapped IPv6), and **all `3xx` redirects**.
  - Persists the validated Access URL atomically at mode `0o600` and redacts `user:pass@`, `Authorization`, and `/claim/<REDACTED>` across stdout/stderr/logs/exceptions.

#### FR-2: SimpleFIN `1.0` (GA) / `2.0` (Experimental) Fetch & Snapshot Cache
The connector fetches accounts, transactions, and holdings from any **SimpleFIN Server** and caches raw JSON at `0o600` for zero-quota replay. Realizes `UJ-1`, `UJ-3`.
- **Testable consequences:**
  - Strips `user:pass@` into `Authorization: Basic` header and includes `User-Agent` and `pending=1` (required by SimpleFIN `1.0`).
  - Parses v1 (`org`, `errors` — **GA**) and v2 (`connections`, `conn_id`, `errlist` — **experimental**) payloads into multi-currency canonical models.
  - Default unattended sync requests a **`44`-day UTC span** (`--days 45`, preventing DST transitions from overflowing SimpleFIN's `45d` recommended limit) and converts Unix timestamps to local calendar dates using an explicit configurable IANA `--timezone` (defaulting to UTC with a warning if omitted).
  - Explicit `--start-date` / `--end-date` validates `end > start` and `<= 90` days per chunk; `--days 89 --backfill-chunks` is explicitly opt-in best-effort and capped at `3` chunks per invocation.
  - Offline `inspect <snapshot.json>` and `sync --from-snapshot <path>` perform `0` outbound network calls.

#### FR-3: Pre-Reserved Rolling-24h Quota Guard & Circuit Breaker
The SimpleFIN connector enforces a hard rolling-24-hour request ceiling before SimpleFIN's `24/day` token-disable threshold. Realizes `UJ-1`, `UJ-4`.
- **Testable consequences:**
  - Pre-reserves and `fsync`s the UTC timestamp in `quota.json` (`0o600`) *before* sending every HTTP request (including timeouts/5xx) and **never** rolls back consumed quota entries when `Atomic Rollback Gate` rejects a ledger write.
  - Fails closed (exit `1`, `0` HTTP call) when rolling-24h count reaches the configured cap (default **`12`**, configurable up to **`20`**); slots release automatically after `86,400` seconds.
  - Trips an immediate circuit breaker on HTTP `429` or upstream rate-limit error codes/warnings, and documents issuing a **separate Setup Token per host/app**.

#### FR-4: Optional Plaid BYOT Connector (`[plaid]` extra — Experimental)
Users with Plaid keys can sync Plaid Items into the exact same canonical schema (`experimental` in `v1.0` until live soak passes). Realizes `UJ-3`.
- **Testable consequences:**
  - Buffers full paginated `/transactions/sync` responses (`added[]`, `modified[]`, and `removed[]`) before applying, restarts cleanly on `TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION`, persists cursors alongside staged ledger writes (discarded on rollback), and documents Plaid's 10-Item lifetime Trial cap.
  - Inverts Plaid debit/credit signs explicitly to match canonical inflow-positive / outflow-negative convention.
  - Applies pending `removed[]` deletions before correlation; **quarantines** retroactive `removed[]` deletions of already-posted `transactions.bean` entries for review rather than silently deleting committed rows.
  - Maps `ITEM_LOGIN_REQUIRED` to an allowlisted `status.json` error code. Core install works cleanly with `0` Plaid packages installed.

#### FR-5: Offline CSV / OFX / QFX Import (GA)
Users can import bank or brokerage `CSV`, `OFX`, and `QFX` files with zero network traffic. Realizes `UJ-3`.
- **Testable consequences:**
  - Supports configurable column/sign/currency presets, rejects XML/SGML `DTD`/`ENTITY` declarations in OFX/QFX, and fails closed on malformed rows with line-level diagnostics and exit `1` without corrupting prior archives.

---

### Feature Group B — Canonical Normalization & Investment Truth (`UJ-2`, `UJ-3`)

#### FR-6: Multi-Currency `Decimal`-Exact Canonical Schema & Real-World Normalizer
All upstream payloads normalize strictly into `Decimal`-exact canonical objects handling all **7** protocol and schema quirks verified in the Phase 1 SimpleFIN Bridge POC across `FR-1`, `FR-2`, `FR-6`, and `FR-7` — (1) Cloudflare `Error 1010` blocking default `Python-urllib` `User-Agent` (`FR-1`, `FR-2`), (2) `pending=1` query requirement and `45d`/`90d` date-window caps (`FR-2`), (3) clearing-custodian `cash_only` `account.balance` vs. holdings `market_value` and sweep double-counting (`FR-6`), (4) sudden `holdings: []` outage responses (`FR-6`), (5) packed `"<TICKER> <SECURITY NAME>"` symbols and multi-token tickers (`FR-6`), (6) blank and 29-character truncated workplace 401(k)/529 symbols (`FR-6`), and (7) `"0.00"` `cost_basis` plus blended `purchase_price` without per-lot dates (`FR-6`, `FR-7`). Sanitized aggregate evidence lives in uncommitted local POC evidence (`combsmith/ledgercomb` `_bmad-output/evidence/poc-validation.md`). Realizes `UJ-2`, `UJ-3`.
- **Testable consequences:**
  - Zero binary `float` arithmetic on any balance, amount, share count, price, cost basis, or FX rate.
  - Namespaces every `Canonical Account` and `Canonical Transaction` with compound `(source, conn_id, account_id, id)` keys (SimpleFIN permits `tx_id` reuse across accounts) so cross-backend imports never collide.
  - Requires explicit per-account `balance_mode: cash_only | total_value | holdings_only` in `Mapping Ruleset` (flagging large `account.balance` vs. `holdings` discrepancies for review rather than guessing). In `cash_only` mode, excludes mapped cash-equivalent/money-market sweep holdings before computing `total_value = cash_balance + sum(non_sweep_holding.market_value)`.
  - Quarantines sudden `holdings: []` responses on previously populated investment accounts (preserving prior `balances.bean` / `holdings_units.bean` and marking `Attention needed` in `status.json`).
  - Applies `Mapping Ruleset` ticker overrides (handling multi-token tickers like `BRK.B` / `BRK B`) before splitting packed clearing-custodian `symbol` strings (`"<TICKER> <SECURITY NAME>"`, e.g., `"ACME ACME CORP COM"`).
  - Resolves blank (`symbol=""`) and 29-character truncated symbols (e.g., `"Target Enrollment 2030 Portfo"`) stably via `Mapping Ruleset` commodity map keyed by `(conn_id, account_id, holding_id)` and full `description`.
  - Uses explicit `market_value_currency`, `cost_currency: str | None`, and optional `fx_rate: Decimal | None` on `HoldingLot` (zero hardcoded `USD`).
  - Treats `"0.00"` `cost_basis` as *missing* (not zero-cost basis).

#### FR-7: Tiered Truthful Booking (`HoldingLot`) & Upgrade Path (`2A`)
Each `HoldingLot` is assigned its exact **Truthful Lot Tier** and exported without ever fabricating fake cost basis or breaking `STRICT` booking. Realizes `UJ-2`.
- **Testable consequences:**
  - **Tier 1 (Exact Per-Lot Basis):** Emits `{per_unit_cost <cost_currency>, YYYY-MM-DD}` lots **only** when exact per-lot records with acquisition dates exist (matched brokerage CSV lot overlay or explicit upstream lot records).
  - **Tier 2 (Opt-In Position-Level Aggregate Basis Without Lot Dates):** **Disabled by default.** Covers both non-zero aggregate `cost_basis` (when `shares > 0`, computing `per_unit_cost = cost_basis / shares`, `basis_source: "aggregate_cost_basis"`, taking precedence if both fields are populated) and `purchase_price > 0` (`per_unit_cost = purchase_price`, `basis_source: "estimated_avg_purchase_price"`). Without opt-in, these positions default to **Tier 3** (retaining aggregate `cost_basis` as metadata only). When opted in per account (`allow_estimated_avg_basis: true` on an account opened with `"NONE"` booking), emits **one** unambiguous Beancount representation — `{<per_unit_cost> <cost_currency>}` (no acquisition date) — with an explicit warning that position-level basis is non-FIFO and can shift on DRIPs/sales. Upgradeable to Tier 1 via CSV lot overlay.
  - **Tier 3 (Uncosted Unit Tracking — Both `0`/Absent or Default Opt-Out):** Assigned when both `cost_basis` and `purchase_price` are `0`/absent (or `shares <= 0` with aggregate basis), and used as the default when Tier 2 opt-in is `false`. Emits holdings into a dedicated regenerated **`holdings_units.bean`** (`<date> open <Account> <Commodity> "NONE"`, explicit balanced synthetic unit adjustments against `Equity:Opening-Balances:Holdings` — **never** `pad` on investment commodities or fake cash flows), unit `balance` assertions, and daily `<date> price <commodity> <implied_price> <market_value_currency>` directives (`market_value / shares`, rounded to 6 decimals; skipped when `shares <= 0`; negative/short positions flagged for review). Never emits `{0.00 <currency>}` lots.
  - **Tier 2/3 → Tier 1 Upgrade Path:** Upgrading an account via CSV lot overlay uses either a dedicated costed account or a date-bounded cutover (dropping the account from regenerated `holdings_units.bean` / Tier 2 position output and opening full Tier 1 lots from the CSV overlay) so uncosted, aggregate-basis, and dated `{cost, date}` lots never mix in one `STRICT` inventory.

#### FR-8: Pending Isolation, Correlation & Cross-Source Dedup (`1A`)
Pending rows never pollute `transactions.bean`, and repeated fetches or overlapping sources never silently double-book or drop transactions `[ASSUMPTION: A-3]`. Realizes `UJ-1`, `UJ-3`.
- **Testable consequences:**
  - `transactions.bean` accepts **only settled (`status == "posted"`) transactions**. Pending rows emit strictly to `pending.jsonl` and an optional regenerated `pending.bean` (`!` flag, `AUTO-GENERATED — DO NOT HAND-EDIT`, omitted from `main.bean` unless explicitly included).
  - Exact compound-key matches `(source, conn_id, account_id, tx_id)` skip idempotently when unchanged and update in place inside `pending.jsonl` / canonical archive when `status`, `amount`, or `posted_date` change (promoting to `transactions.bean` only upon settlement).
  - Upstream change detection diffs incoming fields strictly against **last-ingested upstream metadata** stored in the canonical archive — never against user-edited `transactions.bean` fields — so hand-edited narrations, categories, splits, and `Removed on purpose` tombstones (`FR-12`) are never clobbered or resurrected. When an upstream amount change (e.g., a `pending -> posted` tip/FX adjustment or post-settlement revision) hits an existing hand-split multi-posting transaction in `transactions.bean`, LedgerComb updates the primary account leg and **appends a residual `Expenses:Uncategorized` (configurable) + `!` flag delta leg** rather than overwriting or unbalancing the user's splits.
  - Cross-source / changed-`tx_id` correlation uses `pending_ref` when present, or unambiguous `(canonical_account, currency, amount_within_tolerance, date_window=14d, normalized_payee)` (`amount_tolerance` defaults to `0`, configurable per account/category `%` or fixed hold cap for tips/fuel/FX pre-auths); `canonical_account` is a user-mapped identity in the `Mapping Ruleset` linking each source's `account_id` (e.g., SimpleFIN and Plaid IDs for one bank account), with source IDs retained for provenance; unmapped accounts match only within their own source. Ambiguous multi-candidate matches retain both flagged for review (`CM-1`).

---

### Feature Group C — Deterministic Categorization & Transfer Pairing (`UJ-1`, `UJ-3`)

#### FR-9: Hardened Deterministic `Mapping Ruleset` (`beancount_map.yaml`-compatible)
Users configure account mappings, `balance_mode`, sweep exclusions, ticker overrides, payee aliases, and regex categorization rules in YAML/TOML. Realizes `UJ-1`.
- **Testable consequences:**
  - Loads YAML strictly with `yaml.safe_load` (never `yaml.load`) and TOML with `tomllib.loads`, enforcing a `1 MiB` file cap, nesting/alias limits, and top-to-bottom first-match precedence (documented explicitly).
  - Validates user regexes against catastrophic backtracking / ReDoS limits (preferring literal/glob patterns by default and rejecting unsafe nested quantifiers).
  - Loads legacy `beancount_map.yaml` keys cleanly, produces byte-identical assignments for identical inputs, and routes unmatched postings to `Expenses:Uncategorized` / `Income:Uncategorized` (configurable).

#### FR-10: Immutability-Safe Cross-Account Transfer Pairing (`5A`)
Same-currency internal transfers pair deterministically without inflating income/expenses or mutating hand-edited ledger entries. Realizes `UJ-1`.
- **Testable consequences:**
  - Feed-authored entries in `transactions.bean` carry `ledgercomb_auto: TRUE` metadata and a deterministic content digest.
  - When opposite-sign Leg 2 arrives within the configurable date window (`default: 5d`) in the **same currency**, LedgerComb upgrades prior Leg 1 to route both through `Equity:Transfers` (default) with a shared `^xfer-<id>` link **only** if Leg 1 is still an unmodified auto-fallback (`ledgercomb_auto: TRUE` and unmodified content digest). If Leg 1 was hand-edited, LedgerComb **never** mutates it — leaving both entries unpaired and emitting a review diagnostic / `--suggest` proposal instead.
  - Candidates are ordered chronologically (tie-broken by compound source ID); ambiguous multi-candidate matches (e.g., two identical `$100` transfers inside `5d`) and single-leg transfer candidates orphaned `> 7d` remain unpaired and flagged for review. Cross-currency transfer pairing is out of scope for `v1.0`.

#### FR-11: Optional Redacted Review-Only ML / BYO-LLM Suggestion Hook
Power users may run `ledgercomb suggest` invoking optional `smart_importer` or a BYO-LLM endpoint to propose rules for uncategorized merchants. Realizes `UJ-1`.
- **Testable consequences:**
  - Never executes during unattended `sync --write` runs; sends zero outbound data unless explicitly invoked.
  - Redacts account numbers, balances, tokens, and IDs before calling any BYO-LLM endpoint, treats bank memos strictly as untrusted data (not instructions), validates proposed rules against `FR-9` schema/regex safety checks, and emits human-reviewable YAML diffs only.

---

### Feature Group D — Injection-Safe Beancount, Archive, Health & GitHub Actions (`UJ-1`–`UJ-4`)

#### FR-12: Modular Idempotent Beancount Writer & Directive-Injection Escaping (`1A`, `4A`)
Decouples and upgrades `empower_personal_dashboard/beancount.py` patterns to manage a **Modular Ledger Tree** safely. Realizes `UJ-1`, `UJ-2`.
- **Testable consequences:**
  - **Strict serialization:** Strips ASCII control chars (`\x00`–`\x1f`, `\x7f`, including `\r`, `\n`, `\t`), escapes `\` and `"` inside all quoted string literals, and validates generated account names and commodity tickers against strict lexical grammars so untrusted bank strings can never inject `plugin`, `include`, comments (`;`), or forged directives.
  - Regenerates only feed-owned entries inside `accounts.bean`, `balances.bean`, `holdings_units.bean`, `prices.bean`, and optional `pending.bean` — **never** touches `manual_accounts.bean`, `manual_assets.bean`, or user-owned `*.bean` files.
  - Preserves existing hand-edited narrations, categories, split postings, comments, and explicit `Removed on purpose` tombstones keyed by `; ledgercomb-ignore-tx: <source>:<conn_id>:<account_id>:<tx_id>` or `; ledgercomb-ignore-fingerprint: <account_id>:<posted_date>:<amount>:<currency>` inside settled-only `transactions.bean` — diffing strictly against last-ingested upstream metadata (never resurrecting tombstones) and appending a residual `Expenses:Uncategorized` + `!` delta leg if an upstream amount change hits a hand-split multi-posting entry (per `FR-8`).
  - Resolves all seven legacy exporter defects from `combsmith/empower-personal-dashboard` inline:

    | Legacy Issue | Required Behavior in LedgerComb `v1.0` |
    | :--- | :--- |
    | `#175` Cost-less lot sweep | Do not attach empty/zero cost `{}` to cash-sweep or money-market transfers; keep sweep currency units plain. |
    | `#176` 6-decimal rounding | Quantize shares/prices deterministically to 6 decimals with `Decimal` rounding and post sub-cent rounding residuals (within configurable epsilon) to `Equity:Rounding` rather than failing balance assertions. |
    | `#197` Non-sweep share transfers | Book internal share movements between investment accounts without converting to cash income/expense legs. |
    | `#198` Stock dividends / splits | Support explicit reinvested-dividend and split-ratio unit adjustments against configured income/adjustment accounts (flagged for review if ratio/basis is absent). |
    | `#199` Trailing blank line | Terminate every generated `.bean` file and merged entry block with canonical `\n` trailing newline separation so diffs stay minimal. |
    | `#200` Symlinked ancestor paths | Resolve the configured ledger root once via `realpath` (allowing symlinked ledger root ancestors intentionally configured by the user), while strictly confining every read/write/temp target inside that resolved root via `O_NOFOLLOW` / `dir_fd` (refusing symlinked files inside the tree). |
    | `#201` 401(k) cash / ticker-less units | Map blank-symbol workplace funds/cash trusts stably via `(conn_id, account_id, holding_id)` + `description` to configured Beancount commodities inside `holdings_units.bean`. |
  - Re-exporting an unchanged snapshot yields a `0`-byte diff.

#### FR-13: Isolated Subprocess `Atomic Rollback Gate` (`4A`)
Every ledger write validates integrity in a secret-free subprocess before swapping multi-file output. Realizes `UJ-1`, `UJ-2`.
- **Testable consequences:**
  - Stages output inside a same-filesystem dot-prefixed journal directory (`.ledgercomb-staging/`, excluded from `*.bean` globs) with a pre-write backup manifest and `fsync` on both files and parent directory; backup-manifest restoration runs strictly for startup crash recovery if a multi-file swap is interrupted mid-flight.
  - Refuses `plugin` directives detected in staged/ledger files unless a local operator explicitly passes `--allow-beancount-plugins`.
  - Runs **`bean-check`** in a **secret-free subprocess** (`env` stripped of tokens/credentials, bounded timeout) against the staged `.ledgercomb-staging/` tree **before** swapping into live files, rather than in-process `beancount.loader.load_file()` — isolating execution, reclaiming memory, and maintaining a clean process boundary against `GPL-2.0-only` `beancount` `[ASSUMPTION: A-5]`.
  - Compares **multiset counts** (`Counter(staged) - Counter(baseline) == empty`) keyed by `(error_type, ledger_root_relative_path, entry_date_if_present, line_number_stripped_message)` — preserving account names, dates, and amounts so distinct errors never collapse, stripping line numbers and normalizing paths to ledger-root-relative so `.ledgercomb-staging/` temp paths never cause false-positive rollbacks on untouched baseline errors, and catching duplicate/multiplicity increases. If any new error count appears, aborts before swapping (leaving live files untouched; discarding `.ledgercomb-staging/`), rolls back staged sync cursors/watermarks (e.g., Plaid cursors) and canonical archives (`transactions.jsonl`, `pending.jsonl`, `balances.jsonl`, `holdings.jsonl`, `transactions.csv`), while **persisting** raw `0o600` SimpleFIN fetched snapshot files alongside pre-reserved `quota.json` timestamps for zero-quota offline `--from-snapshot` / `inspect` replay, and exits `2`.

#### FR-14: Canonical `JSONL`/`CSV` Archive & `SpendComb` Handoff
Every sync can emit deterministic normalized archives consumable by external tools and `SpendComb`. Realizes `UJ-3`.
- **Testable consequences:**
  - Writes canonical `transactions.jsonl`, `pending.jsonl`, `balances.jsonl`, and `holdings.jsonl` as the primary archive (plus optional companion `.csv` exports).
  - Emits a **`SpendComb`-compatible `transactions.csv`** matching `combsmith/spendcomb`'s CSV adapter headers (`account` ← canonical account, `pending_tx_id` ← `pending_ref`, `tx_id`, `posted_date`, `payee`, `narration`, `amount` in inflow-positive / outflow-negative convention, `currency`, `status`, including both posted and pending rows for dedup), passing `spendcomb scan <transactions.csv> --format csv --csv-amount-sign outflow_negative` with `0` parser errors. *(Optional future direct `.jsonl` ingestion in `combsmith/spendcomb` is out of scope / a prerequisite outside `ledgercomb` `v1.0`.)*
  - `--run-spendcomb` triggers `spendcomb scan <transactions.csv> --format csv --csv-amount-sign outflow_negative` read-only after a clean write and forwards exit codes cleanly.

#### FR-15: Allowlist-Schema Zero-Dollar Health Telemetry (`status.json`) & `Notifier`
Operators receive timely alerts on stale connections, upstream errors, and quota headroom without exposing sensitive data. Realizes `UJ-1`, `UJ-4`.
- **Testable consequences:**
  - Emits `status.json` strictly from an **allowlist schema**: `state` (`Healthy` | `Attention needed` | `Degraded`), opaque connection/account IDs, integer counts, ISO dates, stale-account count (`> 7d`), rolling quota used/cap, and mapped enum error codes — **never** dollar amounts, account numbers, raw account display names, or raw upstream `errlist` strings (local `0o600` logs carry only redacted or mapped diagnostics, per `CM-4`).
  - Surfaces SimpleFIN `> 45d` cap/deprecation notices distinctly in `status.json` enum warnings so operators see if upstream tightens range limits.
  - Supports pluggable webhook (`ntfy`/Discord/Slack/Home Assistant) delivery with explicit HTTP timeouts, enforcing the SSRF guard by default and honoring `--allow-private-webhook-host <host>` strictly for user-configured LAN/Tailscale endpoints (`8A`).

#### FR-16: Stateless CLI & Turnkey `$0/mo` GitHub Actions Workflow Contract (`3A`)
The CLI runs identically on a laptop, cron box, or user-owned GitHub Actions runner with no LedgerComb-operated custody of tokens or ledgers (on GitHub Actions, GitHub itself remains a trusted third party that stores the repo and exposes Secrets to the run). Realizes `UJ-1`, `UJ-4`.
- **Testable consequences:**
  - Defaults strictly to `--dry-run` (writes require explicit `--write`).
  - Exits `0` (clean), `2` (review / rollback / stale / `Connection` error / quarantined `holdings: []`), or `1` (fatal config/network/quota error).
  - Ships `examples/github-actions/ledgercomb-nightly.yml` using Stage 1 (no Git push token, persisted encrypted/cached `quota.json` + sync cursors, secret-free `bean-check`) and Stage 2 (`publish_ready.json` path-allowlist check permitting only feed-owned `.bean`/archive paths, rejecting `.github/**`, symlinks, and `..`), **defaulting to branch + Pull Request** instead of direct push to `main`.

---

## Non-Functional Requirements

- **Zero Scraping / Anti-Bot Compliance:** Official APIs (`SimpleFIN`, optional `Plaid`) and user-supplied files only; `0` browser stealth, TLS impersonation, or password storage.
- **SSRF, Redaction & Secret Hygiene (`8A`):** Secrets strictly `0o600` outside Git; pre-flight write check before `POST /claim`; DNS-pinned socket connection enforcing `ipaddress.is_global` (unwrapping `ipv4_mapped`, blocking RFC1918, loopback, link-local, CGNAT `100.64.0.0/10`, ULA `fc00::/7`, NAT64 `64:ff9b::/96`, multicast, unspecified, and non-443 ports); refuse **all `3xx` redirects**; ignore proxy env vars unless `--use-env-proxy`; global log/exception redaction of `user:pass@`, `Authorization`, and `/claim/<REDACTED>`. Explicit `--allow-private-webhook-host <host>` opt-in applies strictly to `FR-15` webhooks.
- **Financial Precision:** `100%` `decimal.Decimal` arithmetic (`0` binary `float` operations in money/share/price/FX paths).
- **Performance:** Normalize + export `25,000` transactions / `400+` balance assertions in `< 3.0s` (`< 8.0s` end-to-end including `bean-check` subprocess cold check), staying under `256 MiB` LedgerComb RSS.
- **Idempotency & Crash Safety:** `0`-byte diff on re-running identical inputs; journaled multi-file `.ledgercomb-staging/` swap with `os.replace`, `fsync` (files + parent dir), and startup crash recovery.
- **Minimal Core & Licensing:** Core requires Python `>= 3.12` stdlib + `PyYAML` only (MIT License). `beancount` (`GPL-2.0-only`, isolated via `bean-check` subprocess) and `plaid-python` are strictly optional runtime extras (`[beancount]`, `[plaid]`).
- **Software-Utility Boundary:** Deterministic data-transport and plain-text ledger formatting utility only — zero tax, investment, accounting, assurance, legal, SLA, or security-audit services.

---

## Success Metrics

| ID | Metric | Target (`v1.0` Graduation) |
| :--- | :--- | :--- |
| **SM-1** | Unattended soak reliability | `30`+ consecutive nightly runs (`0` WAF blocks, `0` quota breaches, `100%` isolated `bean-check` pass) |
| **SM-2** | Reproducible synthetic category coverage (`7A`) | `100%` pass across all `7` synthetic institution-category fixtures reproducing all `7` POC protocol and schema quirks (`FR-1`, `FR-2`, `FR-6`, `FR-7`), plus `100%` byte-for-byte preservation of user-owned `manual_accounts.bean` / `manual_assets.bean` |
| **SM-3** | Byte-level idempotency & hand-edit safety | `0`-byte diff on re-exported identical snapshot; `0` lost hand-edited lines across `1,000+` property-based tests (including directive-injection fuzz strings) |
| **SM-4** | Truthful lot accuracy | `0` fabricated `{0.00 <currency>}` cost lots across clearing-custodian/retail/401(k)/529/multi-currency fixtures |
| **SM-5** | `SpendComb` interoperability | `100%` clean ingestion of `SpendComb`-compatible `transactions.csv` via `spendcomb scan <transactions.csv> --format csv --csv-amount-sign outflow_negative` with `0` parser errors and `0` duplicate-pending false positives (with tip/hold tolerance configured where needed); canonical `JSONL` remains primary archive *(direct `.jsonl` ingestion in `SpendComb` is out of scope for `v1.0`)* |
| **SM-6** | Clean install & CI bar | `pip install . && ledgercomb sync --from-snapshot ...` passes in clean `python:3.12-slim` container (`PyYAML` only); `>= 85%` coverage, `ruff`, `mypy --strict`, `gitleaks`, `check_no_pii.py` clean |

### Counter-Metrics (Guardrails Against Gaming)

- **CM-1 — Zero Silent Data Drops:** `0` transactions silently dropped during ambiguous pending → posted deduplication or sudden empty `holdings: []` responses (must surface for review).
- **CM-2 — Zero False Basis Fabrication:** `0` synthetic `{0.00 <currency>}` lots, and `0` unflagged position-level aggregate-basis entries (`cost_basis` or `purchase_price` without lot dates) written as Tier 1.
- **CM-3 — Zero Quota Burn:** `0` SimpleFIN token-disable events (`24/day` limit never hit).
- **CM-4 — Zero Secret/Balance Leakage:** `0` dollar figures, account numbers, raw account display names, raw `errlist` strings, Access URLs, or claim tokens in `status.json`, logs, or error strings.

---

## Scope & Non-Goals

**In Scope (`v1.0`):** `SimpleFIN 1.0` Bridge (**GA**), offline `CSV`/`OFX`/`QFX` (**GA**), `SimpleFIN 2.0` / Lunch Flow / `[plaid]` (**experimental**), pre-reserved `12/24h` quota guard + circuit breaker, DNS-pinned SSRF guard + `--allow-private-webhook-host`, multi-currency normalizer (`balance_mode`, sweep exclusion, outage quarantine, ticker overrides, `(source, conn_id, id)` keys), **Tiered Truthful Booking** (Tier 1 exact per-lot records with dates, opt-in Tier 2 position-level aggregate `cost_basis` / `purchase_price` without lot dates, Tier 3 uncosted `holdings_units.bean`), pending isolation (`pending.bean`/`pending.jsonl`), hardened `Mapping Ruleset` (`yaml.safe_load`, ReDoS guard), `ledgercomb_auto: TRUE` transfer pairing, redacted review-only `--suggest`, directive-injection-escaped modular `Beancount` writer (`#175`/`#176`/`#197`–`#201`), secret-free `bean-check` subprocess `Atomic Rollback Gate`, canonical `JSONL` archive + `SpendComb`-compatible `transactions.csv` (`--run-spendcomb`), allowlist-schema `status.json` + webhooks, and turnkey `$0/mo` GitHub Actions PR workflow template.

**Explicit Non-Goals:**
- `[NON-GOAL]` Managed hosted runner / SaaS billing (`3A` — dropped in favor of the `$0/mo` user-owned GitHub Actions template; any future paid hosting requires proven non-cron demand plus written SimpleFIN/MX and legal clearance).
- `[NON-GOAL for v1.0]` `hledger` / `Ledger-CLI` exporter (`v1.1`).
- `[NON-GOAL for v1.0]` `Actual Budget` / `Firefly III` native writers (`v1.2+`).
- `[NON-GOAL for v1.0]` Cross-currency transfer pairing.
- `[NON-GOAL for v1.0]` Screen scraping, Playwright/Selenium bank login automation, TLS impersonation, or Cloudflare/CAPTCHA bypasses.
- `[NON-GOAL]` Tax preparation, investment advice, accounting opinions, legal advice, SLA commitments, or security-audit services.

---

## Open Questions

1. **Empirical `tx_id` stability (`A-3`):** Measure how often SimpleFIN/MX changes `tx_id` across pending → posted transitions over the 30-consecutive-night unattended soak to calibrate default `FR-8` tolerances.
2. **GA promotion of experimental connectors (`6A`):** Capture anonymized live SimpleFIN `2.0`, non-USD Lunch Flow (including 90-day PSD2 re-consent), and `[plaid]` fixtures before dropping the `experimental` label.
3. **Exporter extraction:** Extract `combsmith/empower-personal-dashboard`'s Beancount exporter patterns cleanly against the inline `FR-12` 7-issue table prior to archival.

---

## Assumptions

- **A-1:** Plain-text accounting users value a `100%` MIT CLI + turnkey `$0/mo` GitHub Actions PR workflow enough to adopt LedgerComb organically and pair it with `combsmith/spendcomb` `[ASSUMPTION: A-1]`.
- **A-2:** All outbound SimpleFIN requests run strictly under the user's own BYOT Access URL (local host or user-owned private GitHub Actions repo), avoiding third-party commercial proxying `[ASSUMPTION: A-2]`.
- **A-3:** SimpleFIN `transaction.id` remains stable across pending → posted transitions for most MX-backed institutions, with configurable tolerance + `14d` window fallback handling exceptions `[ASSUMPTION: A-3]`. *(Measure during the 30-consecutive-night unattended soak.)*
- **A-4:** Reusing `combsmith/spendcomb`'s SimpleFIN/SSRF primitives and `combsmith/empower-personal-dashboard`'s Beancount exporter patterns keeps `v1.0` engineering effort to ~3–4 weeks `[ASSUMPTION: A-4]`.
- **A-5:** Invoking `bean-check` in a secret-free subprocess alongside the optional `[beancount]` extra keeps the MIT core cleanly separated from `GPL-2.0-only` `beancount` `[ASSUMPTION: A-5]`.
- **A-6:** Combining SimpleFIN with optional experimental Plaid BYOT and offline CSV/OFX covers institutions omitted by any single aggregator `[ASSUMPTION: A-6]`.

---

## Post-v1.0 Roadmap & Backlog

- **`v1.1` — `hledger` / `Ledger-CLI` Sink + Experimental Connector GA Promotion:** Emit journal entries, `P` price directives, and balance assertions; promote SimpleFIN `2.0`, Lunch Flow, and `[plaid]` to GA after live non-USD/v2/Plaid soak.
- **`v1.2` — `Actual Budget` & `Firefly III` Writers:** Add native REST/bridge sinks reading the same canonical archive.
- **Backlog — Periodic Real-Estate Valuation Updater (`manual_assets.bean`):** Fetch estimated market values for configured residential properties on a configurable weekly/monthly cadence and append dated adjustments (explicitly distinguishing `Equity` vs. `Income` unrealized appreciation) to `manual_assets.bean` behind the isolated `bean-check` `Atomic Rollback Gate` — evaluating **official/licensed property-valuation APIs** (with ToS review) plus user-supplied Zillow/Redfin snapshots so updates remain 100% ToS- and anti-bot-compliant (zero CAPTCHA/WAF scraping).
