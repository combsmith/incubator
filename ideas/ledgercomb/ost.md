---
artifact: ost
status: final
---

# Opportunity–Solution Tree — LedgerComb

- **Slug:** `ledgercomb`
- **Last updated:** 2026-12-25

```mermaid
flowchart TD
    O["Outcome: 30+ consecutive unattended nightly Beancount syncs, 0 WAF blocks, 0 quota breaches, 100% bean-check pass"]

    O --> OPP1["Opportunity: Reliable bank and card sync without scraping or Cloudflare blocks"]
    O --> OPP2["Opportunity: Truthful investment, 401(k), and 529 booking despite incomplete aggregator basis"]
    O --> OPP3["Opportunity: Safe, idempotent writes preserving hand edits and deterministic rules"]
    O --> OPP4["Opportunity: Shareable MIT open-core plus sustainable hosted convenience"]

    OPP1 --> S1["Solution: SimpleFIN 1.0/2.0 BYOT (Bridge US/CA + Lunch Flow Global) with <=45d sync & 20/24h guard"]
    OPP1 --> S2["Solution: Optional Plaid BYOT (730d backfill, institutional gap coverage) + offline CSV/OFX"]
    OPP2 --> S3["Solution: Schema normalizer (cash-only balance, packed symbol, purchase_price, 29-char truncation) + Tiered Truthful Booking"]
    OPP3 --> S4["Solution: Modular Beancount writer + Mapping Ruleset + post-write bean-check rollback"]
    OPP4 --> S5["Solution: Canonical JSONL/CSV + --run-spendcomb handoff (hledger v1.1, Actual/Firefly v1.2+)"]
    OPP4 --> S6["Solution: 100% MIT local CLI + optional \$5-\$9/mo Zero-Knowledge Hosted Git-Push Runner"]

    S1 --> A1["PASS: \$1.50 POC returned 14 orgs, 43 accts, 1,333 posted + 9 pending tx (5/20 quota)"]
    S2 --> A2["PARTIAL: Pre-90d chunking returned 108 rows on 5/13 orgs; Plaid/CSV cover deep backfills"]
    S3 --> A3["VERIFIED QUIRKS: 0/89 cost_basis, 14/89 purchase_price, cash-only clearing balance + packed symbols"]
    S4 --> A4["Next test: Replay identical snapshot twice -> 0-byte diff + bean-check PASS"]
    S5 --> A5["Next test: Load exported JSONL cleanly into spendcomb scan --format auto"]
    S6 --> A6["Gate: Written SimpleFIN ToS check + post-v1.0 waitlist conversion test"]
```

## Notes

- **Solved in Phase 1 POC (`A1`–`A3`):** SimpleFIN Protocol compatibility, Cloudflare `Error 1010` `User-Agent` requirement, `pending=1`, 45d/90d range limits, retail-brokerage `purchase_price`, and clearing-custodian cash-only `balance` + packed `symbol` quirks are all measured facts in `_bmad-output/evidence/poc-validation.md`.
- **Next disconfirming checks (`A4`–`A6`):** Byte-idempotent modular Beancount export, clean `SpendComb` JSONL handoff, pending → posted `transaction.id` stability across the 30-consecutive-night unattended soak, and written SimpleFIN ToS review prior to monetizing the Hosted Runner.
- **Scope discipline (`D2`, `D4`):** Keep `hledger` in `v1.1`, `Actual`/`Firefly` in `v1.2+`, and read-only anomaly/subscription detection inside `combsmith/spendcomb`.
