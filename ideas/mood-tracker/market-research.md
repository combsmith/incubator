---
artifact: market-research
status: final
---

# Market Research — Mood tracker you own

- **Slug:** `mood-tracker`
- **Last updated:** 2026-12-28

Scope: US App Store, iPhone. Desk research only: store listings, public reviews, published studies
and DemandRadar data. No interviews, surveys, download figures or revenue data were available.
Android was not researched.

## How it's solved today

Ratings come from Apple's public lookup service on 2026-12-28. Prices are the in-app purchases on
each US listing; Apple does not say which are current offers.

| Alternative | Ratings | What it does well | Where it falls short | Pricing / model |
|---|--:|---|---|---|
| [Finch](https://apps.apple.com/us/app/id1528595748) | 789,281 (4.95★) | Self-care through a pet; by far the largest | Not mainly a mood record | Free; Finch Plus items from $5.99 to $69.99 |
| [Apple Journal](https://apps.apple.com/us/app/id6447391597) | 358,082 (4.77★) | From Apple; logs state of mind to Health | A journal first | Free |
| [DailyBean](https://apps.apple.com/us/app/id1553223828) | 71,787 (4.81★) | Cute, quick, simple | Ads; health data linked to identity | Annual passes from $19.99 to $49.99 |
| [Daylio](https://apps.apple.com/us/app/id1194023242) | 63,327 (4.77★) | Two-tap logging; the category standard | Subscription push; some reports of lost entries | $35.99 item; lifetime items at $59.99 and $69.99 |
| [How We Feel](https://apps.apple.com/us/app/id1562706384) | 30,791 (4.87★) | Free, no purchases listed, well designed | Some reports of lost check-ins | Free, from a non-profit project |
| [EMMO](https://apps.apple.com/us/app/id1508326506) | 29,670 (4.84★) | Drawing and customization | The most lost-data reports in the sample, though it spans almost five years | Free with paid features |
| [Bearable](https://apps.apple.com/us/app/id1482581097) | 6,996 (4.77★) | Symptoms and correlations | Complex; paywall complaints | Subscription |

## The gap / wedge

**"No paywall" is not a gap by itself.** Two strong apps are free. Small apps have made a
no-subscription offer for years without growing:

| App | On sale since | Ratings | Offer |
|---|---|--:|---|
| [MoodWell](https://apps.apple.com/us/app/id1443436795) | December 2018 (last updated June 2021) | 253 | One-time purchase, listed at $12.99; no data collected |
| [Quiet MoodLog](https://apps.apple.com/us/app/id6761081993) | March 2026 | 3 | One-time unlock at $6.99 |

These are only two examples, and neither appears to have been marketed. They show the promise does
not spread by itself, not that it cannot work.

**The possible gap is trust in the record.** The value of a mood diary grows with its length, and
so does the cost of losing it. Reviewers describe losing 1,300 days of entries in Daylio and a year
and a half in DailyBean. No app reviewed here leads with proven backup and easy transfer.

## Market signal

### Reviews: complaints are real, but a small share of the sample

We read the latest reviews Apple publishes (up to 500 per app) for six apps on 2026-12-28:
Daylio, DailyBean, Finch, How We Feel, EMMO and Bearable. That is 2,999 reviews, 386 of them with
three stars or fewer.

| Finding | Count | Share of all reviews | Share of low reviews |
|---|--:|--:|--:|
| Low reviews that mention price, payment or subscription (keyword count, not checked by hand) | 121 | 4% [record: App Store review feed, 2026-12-28] | 31% |
| Low reviews about lost history, or failing to restore it (read by hand) | 27 | 0.9% [record: App Store review feed, 2026-12-28] | 7% |

- DemandRadar's "73% resentment" for DailyBean is a share of its **low-star reviews**, not of its
  users. In our sample, 85% of DailyBean reviews had four or five stars [record: App Store review feed, 2026-12-28].
- The sample covers different periods: one month for Finch, one year for Daylio, almost five years
  for EMMO. Shares should not be compared closely between apps.
- We also sampled Moodnotes but left it out: it was last updated in October 2024 and its reviews go back to 2019.
  It has the highest share of low reviews of the seven, so leaving it out makes complaints look rarer, not more common.
- Reviews with four or five stars were not checked for these complaints, and people who lose data may leave without
  a review. Both counts are therefore minimums. They do not show how common the problems are among users.

### Demand

- App Store search volume for "mood tracker" is 48 and difficulty 32, on MobileAction's own index
  [record: pocs/demand-radar/labels/mobileaction-labels.json]. This is an index, not a number of searches.
- Hacker News has 86 posts with the exact phrase [record: DemandRadar board, 2026-12-28]. That audience builds
  apps as well as using them, so it is weak evidence of consumer demand.
- The category is active: Daylio, DailyBean and Finch all shipped updates in the past week.
- New apps can still grow. Mood Tracker by Foxtale launched in December 2025 and has
  [3,418 ratings](https://apps.apple.com/us/app/id6742490968). It comes from the makers of Bearable,
  who already had an audience.
- Total market size and revenue: unknown — needs discovery.

### Keeping users is hard

A 2019 study of 93 Android mental-health apps found a median 30-day retention of 3.3%, and 6.1% for trackers ([JMIR](https://www.jmir.org/2019/9/e14567)).
The spread among trackers was wide. The data is old and does not cover iPhone.

## Risks & unknowns

- **Apple can absorb the category.** Journal is free and already logs state of mind.
- **Backup rules.** Apple's guideline 5.1.3 says apps
  ["may not store personal health information in iCloud"](https://developer.apple.com/app-store/review/guidelines/#health-and-health-research).
  Whether a mood diary counts, and whether a user saving a file to their own iCloud Drive is
  allowed, needs an answer from Apple before the backup design is fixed.
- **Privacy law.** The FTC's Health Breach Notification Rule
  [applies to most health apps](https://www.ftc.gov/business-guidance/resources/health-breach-notification-rule-basics-business)
  outside HIPAA. Whether a fully local app falls under it needs legal review.
- **User safety.** Mood tracking is not proven treatment. A
  [2026 review of trials](https://mental.jmir.org/2026/1/e84020) found no robust evidence that it changes symptoms in people with depression or bipolar disorder.
  A [2025 review](https://mental.jmir.org/2025/1/e79500) found that a small number of users in studies had negative effects, though it could not show the cause. The product must not claim to treat anything.
- **Import formats.** Daylio and DailyBean files were not tested. One DailyBean reviewer says it has no export.
