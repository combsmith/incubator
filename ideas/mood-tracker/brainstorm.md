---
artifact: brainstorm
status: final
---

# Brainstorm — Mood tracker you own

- **Slug:** `mood-tracker`
- **Source Discussion:** none. The idea came from the DemandRadar board (https://incubator.combsmith.com/demand-radar/), and the maintainer picked it for a brief on 2026-12-28.
- **Last updated:** 2026-12-28

**Provenance.** No live brainstorm was held. This is a desk exercise by an AI analyst, based on the
DemandRadar data and the research in [`market-research.md`](market-research.md). The options and
the reasons for dropping them are the analyst's, not user feedback.

## Problem space

People who log their mood want to see patterns over months and years. The DemandRadar brief said
the opening was pricing: most complaints about the leading apps are about paywalls. So the
starting question was: *can a mood tracker without paywall tricks win?*

Research made that question harder. Free and one-time-purchase mood trackers already exist. The
better question is: *what would make someone who already logs their mood switch, and pay once?*

## Ideas explored

| Idea | Promise | Why kept / dropped |
|------|---------|--------------------|
| A. Same tracker, no paywall | Fixes the most common complaint | **Dropped as the main idea, kept as the pricing rule.** How We Feel and Apple Journal are free, and small no-subscription apps have not grown |
| B. A mood record you own | Local data, tested backups, import from other apps, open export, one price | **Selected.** Lost history is the most severe complaint found, and no app reviewed leads with solving it |
| C. Self-care pet or game | Finch shows strong pull | Dropped. It needs art, content and constant updates, against a leader with 789,281 ratings |
| D. AI journal or coach | Reflection and advice | Dropped. It adds safety risk and running costs, and sends private entries to a server |
| E. Clinical tracker (bipolar, PTSD) | A clear need and a therapist report | Dropped for now. It needs clinical input. A plain printable report stays in B |
| F. Shared mood for couples or families | Connection, word of mouth | Dropped. It needs accounts and a server, and How We Feel already has friend sharing |
| G. Health-data correlations | Explains *why* mood changes | Later. Bearable covers this, and it adds complexity |

## Selected direction

**B, priced like A:** a two-tap mood diary that keeps the record on the phone, proves its backups
can be restored, imports history from other apps, and costs one fixed price.

It suits a small team because it needs no server, content team or advertising. It is also the
direction most likely to fail quietly: people may only care about backups after they lose data.
The brief therefore asks for evidence before a build.

## Open questions

- Do people who have logged for months worry about losing their record *before* it happens?
- Would they pay once for it when free apps exist?
- Can history be imported from Daylio and DailyBean files?
- How would new users find it? A no-subscription promise has not been enough for similar apps.
