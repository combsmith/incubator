---
artifact: prd
status: final
---

# PRD — Mood tracker you own

- **Slug:** `mood-tracker`
- **Source Discussion:** none; see [`brief.md`](brief.md)
- **Seeded from:** `brief.md`
- **Last updated:** 2026-12-28

**This PRD is conditional.** It defines the first version to build *if* the evidence test in
[`brief.md` §7](brief.md#7-recommendation-go--no-go) passes. Approving the package does not start this build.

## Vision

Your mood history belongs to you. You log a day in two taps, see your patterns over years, move in
from another app without losing anything, and never wonder whether the record is safe. You pay once.

## Target User & JTBD

Adults with three months or more of mood history on an iPhone who want to know it is safe, private
and theirs. People starting their first mood diary can use the app, but it is not designed around them.

## Functional Requirements

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-1 | Log a mood on a five-step scale in at most two taps from opening the app; add activities and a note if wanted | must |
| FR-2 | Add, edit or delete an entry for any past date; deleted entries can be recovered for 30 days | must |
| FR-3 | Show a calendar, a trend line, and how mood differs on days with each activity; hide a comparison with fewer than 10 days on either side | must |
| FR-4 | Import a Daylio export, show a preview, and report every row that could not be read; never drop a row silently | must |
| FR-5 | Write a backup to a place the user chooses, then read it back and compare it with the live data before showing "Backed up" | must |
| FR-6 | Show the date of the last verified backup, and warn when it is more than 7 days old | must |
| FR-7 | Restore a backup on a new phone without an account, with a preview before anything is replaced | must |
| FR-8 | Export everything as CSV and JSON in a documented format, free of charge | must |
| FR-9 | Lock the app with Face ID, Touch ID or the device passcode | must |
| FR-10 | Sell one non-renewing unlock, with the price shown before setup starts; reading, exporting and restoring existing entries never requires payment | must |
| FR-11 | Offer one optional daily reminder, off by default, with no streak or guilt messages | should |
| FR-12 | Read and write Apple Health State of Mind entries, only with permission (iOS 18 or later) | should |
| FR-13 | Create a plain PDF summary for a date range, to share with a therapist or doctor | should |
| FR-14 | Offer a Home Screen widget for logging | could |
| FR-15 | Import from a second app, chosen from interview results | could |

FR-10 leaves one choice open: what the free version limits. It must not be the user's own history.

## Non-Functional Requirements

- **Privacy:** no account, ads, analytics or third-party tracking code. Entries leave the phone only when the user exports, backs up or shares them.
- **Store rules:** the backup design must follow Apple's guideline 5.1.3 on health data and iCloud. Get Apple's answer before building FR-5.
- **Data safety:** app updates must migrate existing data without loss. Every released data format stays readable by later versions.
- **Encryption:** backup files are encrypted by default with a passphrase the user sets. The app explains that a lost passphrase cannot be recovered.
- **User safety:** no diagnosis, treatment claims or advice. A help page links to crisis support for the user's region, and the app never infers a crisis from entries.
- **Accessibility:** full VoiceOver and Dynamic Type support; mood is never shown by color alone.
- **Performance:** opens and shows the last year within 1 second with 10 years of daily entries, on the oldest supported iPhone.

## Success Metrics

The app collects no analytics, so usage is measured with a volunteer test group of at least 30 people who agree to report.

| Metric | Target |
|---|---|
| Testers who imported history and still log at day 30 | at least 40% [ASSUMPTION — set by judgment] |
| Imported rows that match the source file, or are reported as unreadable | 100% |
| Backups that restore to an identical record in automated tests, across every released format | 100% |
| Testers with a verified backup by day 7 | at least 80% [ASSUMPTION] |
| Reports of lost history in the first 90 days | 0 |

## Scope & Non-Goals

**In scope for the first version:** iPhone, English, and FR-1 to FR-10. FR-11 to FR-13 if time allows.

**Non-Goals:**

- AI chat, coaching or generated insights
- Accounts, cloud sync, friends or social sharing
- Pets, points, streaks or other game features
- Diagnosis, treatment or features for a specific condition
- Android, iPad, Mac or web versions
- Subscriptions or advertising

## Open Questions

1. Which backup locations does Apple allow for mood entries?
2. What does the free version limit, if not history?
3. Does a fully local app have duties under the FTC Health Breach Notification Rule? This needs legal review.
4. Does the Daylio export contain everything, including photos and custom moods?
5. What minimum age should apply, given the subject?

## Assumptions

1. People will switch for ownership and safety, not only after losing data. Untested.
2. One payment can fund upkeep. The estimate in the brief suggests this needs steady new users.
3. Import can be reliable without help from the other app's maker. Untested.
4. A local-only app is acceptable to people who also use an iPad or a second phone. Untested.
