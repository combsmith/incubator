---
artifact: brief
status: final
---

# Decision Brief — Mood tracker you own

- **Slug:** `mood-tracker`
- **Source Discussion:** none. The idea came from the DemandRadar board (https://incubator.combsmith.com/demand-radar/), picked for a brief on 2026-12-28.
- **Author / owner:** don-petry (owner); AI analyst (draft)
- **Status:** `approved` for the evidence test only
- **Last updated:** 2026-12-28

**In short:** run a two-week evidence test; do not build the app yet. Removing the paywall is not
enough to win, because good free mood trackers exist. The stronger idea is a mood diary people own
and cannot lose, but nobody has yet shown they would pay for that.

## 1. Problem

People who log their mood for months build a personal record that becomes more valuable with time.
The apps holding it often charge by subscription, and sometimes lose it. In 2,999 recent reviews of
six leading apps, 121 low-star reviews mention price and 27 describe lost or unrecoverable history.
Those low-star complaints are a small share of the sample, about 4% and 1% ([method](market-research.md#market-signal)).
Reviews cannot show how many users are affected: happier reviews were not checked for the same
complaints, and people who lose data may leave without a review. That share is unknown — needs discovery.

## 2. Target user & JTBD

- **Who:** adults who have logged their mood for three months or more on an iPhone, and are annoyed
  by a subscription or worried about losing their history. How many there are is unknown — needs discovery.
- **Job to be done:** When _I have months of mood history in an app_, I want to _know it is safe, private and mine_, so I can _keep seeing my patterns for years without paying rent on them_.

## 3. Market & competitive context

Finch, Daylio and DailyBean are large, highly rated and actively updated. How We Feel and Apple
Journal are free. Two small no-subscription apps have 253 and 3 ratings, so that promise does not
spread by itself. The possible gap is **trust in the record**: tested backups, import from other
apps and open export. No app reviewed leads with it. Detail: [`market-research.md`](market-research.md).

## 4. Opportunity → solution

- **Desired outcome (metric):** people who move an existing mood history into the app and still log 30 days later.
- **Opportunity addressed:** a long personal record is locked in, rented or lost.
- **Proposed solution:** a two-tap mood diary for iPhone. Data stays on the phone, backups are
  checked by restoring them, history can be imported, and there is one fixed price. No ads and no
  account. Tree: [`ost.md`](ost.md).

## 5. Value & feasibility (rough)

- **Impact: 3/5.** The loss is painful for those it hits, but few reviewers report it.
- **Confidence: 2/5.** The complaints are real. Willingness to switch or pay is untested.
- **Ease: 3/5.** No server is needed. Import formats and Apple's backup rules are open.
- **ICE = 3 × 2 × 3 = 18 / 125.** RICE was not used because reach is unknown.
- **What the price implies:** at $14.99 once, less a 15% store fee, each sale brings about $12.74 [ASSUMPTION — price and fee tier].
  Earning $10,000 a year would take about 785 sales, or roughly 39,000 downloads if 2% buy [ASSUMPTION — conversion rate].
  There is no repeat income, so new users must keep arriving.

## 6. Riskiest assumptions & cheapest test

| # | Assumption | If wrong… | Cheapest test | Result |
|---|-----------|-----------|---------------|--------|
| 1 | Long-term loggers care about owning their record enough to switch | No reason to exist beside free apps | Interview 8 people with 3+ months of history; ask what happened, not whether they like the idea | — |
| 2 | They will pay once, about $14.99 [ASSUMPTION] | A free utility, not a product | A page showing the price and a "Buy" button that leads to an honest "not built yet" sign-up | — |
| 3 | We can reach them cheaply | The app joins the small apps nobody finds | Record the source and cost of every visitor in test 2 | — |
| 4 | Daylio history can be imported fully | The switching promise fails | Two-day spike on export files from consenting users or our own test data | — |
| 5 | Apple allows the backup design | The main feature must change | Ask Apple Developer Support before designing it | — |

## 7. Recommendation (go / no-go)

**Decision (2026-12-28):** the owner chose to run the evidence test.

**Go for the evidence test only. No-go for building the app today.**

**What approving this package authorizes:** the five tests above, over about two weeks, including
the throwaway import spike under `pocs/mood-tracker/`. It does **not** authorize building the app,
creating a product repository or buying advertising. The PRD describes the first version *if* the
tests pass.

**Build if all of these are true:**

- at least 5 of 8 people interviewed describe a real loss, a near miss or a workaround they use to protect their history;
- at least 5% of 200 or more relevant visitors press "Buy" at the shown price [ASSUMPTION — threshold set by judgment];
- a year of Daylio entries imports with every date, mood, activity and note intact;
- Apple confirms that at least one automatic or one-tap backup route is allowed;
- the cost of reaching visitors, divided by the number who press "Buy", is below the $12.74 a sale would bring in [ASSUMPTION — price and fee tier].
  Pressing a button is easier than paying, so real costs per sale will be higher. If visits came only from free
  posts, the owner must first agree on a repeatable way to reach people.

**Park it if** interviewees are content with their free app, the page falls short, or reaching people
costs more than a sale brings in. The import and backup conditions may change the design rather than end the idea.

**The case for skipping the test:** if the goal is an app the maintainer wants to use, not a
business, a small personal build is reasonable. That is a different decision, and should be made openly.

## 8. Open questions

- Is the goal a business, or a well-made app for personal use and learning?
- Who will find and interview the eight people?
- Is iPhone first right? Android was not researched.
- What is the product name? `mood-tracker` is only a working label.
