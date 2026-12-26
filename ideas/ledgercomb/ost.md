---
artifact: ost
status: final
---

# Opportunity–Solution Tree — LedgerComb

- **Slug:** `ledgercomb`
- **Last updated:** 2026-12-26 *(updated after adversarial PRD review decisions `1A`–`8A`)*

```mermaid
flowchart TD
    O["Outcome: 30+ consecutive unattended nightly Beancount syncs, 0 WAF blocks, 0 quota breaches, 100% isolated bean-check pass"]

    O --> OPP1["Opportunity: Reliable bank and card sync without scraping or Cloudflare blocks"]
    O --> OPP2["Opportunity: Truthful investment, 401(k), and 529 booking despite incomplete aggregator basis"]
    O --> OPP3["Opportunity: Safe, injection-hardened, idempotent writes preserving hand edits"]
    O --> OPP4["Opportunity: Shareable 100% MIT open-source utility with zero-custody automation"]

    OPP1 --> S1["Solution: SimpleFIN 1.0 Bridge GA + CSV/OFX (44d default, pre-reserved 12/24h guard, DNS-pinned SSRF)"]
    OPP1 --> S2["Solution: Experimental SimpleFIN 2.0, Lunch Flow global (multi-currency schema) & optional Plaid BYOT"]
    OPP2 --> S3["Solution: Schema normalizer (balance_mode, sweep exclusion, outage quarantine, ticker overrides) + Tier 1/opt-in Tier 2/Tier 3"]
    OPP3 --> S4["Solution: Pending isolation + escaped .bean writer + ledgercomb_auto pairing + secret-free bean-check subprocess"]
    OPP4 --> S5["Solution: Canonical JSONL/CSV + --run-spendcomb handoff (hledger v1.1, Actual/Firefly v1.2+)"]
    OPP4 --> S6["Solution: 100% MIT CLI + turnkey $0/mo GitHub Actions PR workflow template"]

    S1 --> A1["PASS: $1.50 POC returned 14 orgs, 43 accts, 1,333 posted + 9 pending tx (5/20 quota)"]
    S2 --> A2["Next test: Capture live v2, non-USD Lunch Flow & Plaid fixtures for GA promotion"]
    S3 --> A3["VERIFIED QUIRKS: 0/89 cost_basis, 14/89 purchase_price, cash-only clearing balance + packed symbols"]
    S4 --> A4["Next test: Replay snapshot twice (0-byte diff), inject evil memos, kill mid-swap & recover"]
    S5 --> A5["Next test: Load transactions.csv into spendcomb scan --format csv --csv-amount-sign outflow_negative"]
    S6 --> A6["Next test: Run nightly workflow template in a private GitHub repo for 30 consecutive nights"]
```

## Notes

- **Solved in Phase 1 POC (`A1`, `A3`):** SimpleFIN Protocol compatibility, Cloudflare `Error 1010` `User-Agent` requirement, `pending=1`, 45d/90d range limits, retail-brokerage `purchase_price`, and clearing-custodian cash-only `balance` + packed `symbol` quirks are measured facts (uncommitted local POC evidence: `combsmith/ledgercomb` `_bmad-output/evidence/poc-validation.md`).
- **Resolved by adversarial review (`1A`–`8A`):** Isolated pending rows (`1A`), opt-in Tier 2 / uncosted Tier 3 tracking (`2A`), dropped paid hosted runner in favor of turnkey `$0/mo` GitHub Actions (`3A`), secret-free `bean-check` subprocess + multiset error diff (`4A`), `ledgercomb_auto: TRUE` transfer-pairing guard (`5A`), multi-currency schema + honest GA/experimental labeling (`6A`), synthetic `SM-2` + clean `README.md` (`7A`), and DNS-pinned SSRF guard with `--allow-private-webhook-host` (`8A`).
- **Next disconfirming checks (`A2`, `A4`–`A6`):** Directive-injection fuzz suite, crash-safe staging recovery, pending → posted `tx_id` stability over the 30-consecutive-night soak, clean `SpendComb` `transactions.csv` handoff (canonical `JSONL` remains the primary archive), and live non-USD/v2/Plaid soak.
- **Scope discipline (`D2`, `D4`):** Keep `hledger` in `v1.1`, `Actual`/`Firefly` in `v1.2+`, and read-only anomaly/subscription detection inside `combsmith/spendcomb`.
