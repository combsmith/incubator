---
artifact: ost
status: final
---

# Opportunity–Solution Tree — Mood tracker you own

- **Slug:** `mood-tracker`
- **Last updated:** 2026-12-28

```mermaid
flowchart TD
    O["Outcome: people who import their mood history still log 30 days later"]

    O --> P1["Opportunity: I could lose years of entries"]
    O --> P2["Opportunity: my history is stuck in one app"]
    O --> P3["Opportunity: I am tired of paying rent on my own diary"]

    P1 --> S1["Solution: backups checked by restoring them"]
    P2 --> S2["Solution: import from Daylio, open export"]
    P3 --> S3["Solution: one fixed price, no ads"]

    S1 --> A1["Test: 8 interviews about past losses"]
    S1 --> A2["Test: ask Apple which backup routes are allowed"]
    S2 --> A3["Test: two-day import spike"]
    S3 --> A4["Test: price page with 200 relevant visitors"]
    S3 --> A5["Test: record what it costs to reach each visitor"]
```

## Notes

- No opportunity has been confirmed with users. All three come from public reviews.
- The interviews come first: if nobody cares about the record, the other tests do not matter.
