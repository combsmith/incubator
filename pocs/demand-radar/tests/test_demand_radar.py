"""
Unit tests for the DemandRadar pipeline's PURE logic (no network).

Every stage's fetch layer is I/O; its scoring/classification/synthesis is pure and is
where the behavior we tuned lives (gap classification, the disruption thresholds, review
resentment scoring, relevance, wedges). These lock that behavior in.

    cd pocs/demand-radar && python -m pytest tests/ -q
"""

import json
from datetime import UTC, datetime, timedelta

import pytest

import broad_pass
import deep_dive
import enrich_community as enrich
import export_dashboard as dash
import extract
import rank_starter_list as rank
import resented_giants as rg


def iso_days_ago(n):
    return (datetime.now(UTC) - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


def app(name, rating=None, count=0, days=15, desc=""):
    return {
        "trackName": name,
        "description": desc,
        "averageUserRating": rating,
        "userRatingCount": count,
        "currentVersionReleaseDate": iso_days_ago(days),
        "trackId": 1,
        "sellerName": "Acme",
        "formattedPrice": "Free",
    }


# ───────────────────────── extract.py ─────────────────────────


class TestRelevance:
    def test_content_tokens_drops_stopwords_and_short(self):
        assert extract.content_tokens("the best mood tracker app") == ["mood", "tracker"]

    def test_both_tokens_in_name_is_relevant(self):
        assert extract.relevance_score("mood tracker", app("Mood Tracker Pro")) == 1.0
        assert extract.is_relevant("mood tracker", app("Mood Tracker Pro"))

    def test_single_token_match_below_threshold(self):
        # "Workout Trainer" matches only 'trainer' of {combo,trainer} -> 0.5 < 0.6
        assert not extract.is_relevant("combo trainer", app("Workout Trainer AI"))

    def test_token_collision_excluded(self):
        # a decibel meter matches only 'meter' of {raid, dps, meter}
        assert not extract.is_relevant("raid dps meter", app("Decibel Meter Pro"))

    def test_description_carries_relevance(self):
        a = app("Zap", desc="the best reference / citation manager for students")
        assert extract.relevance_score("citation manager", a) >= 0.6
        assert extract.is_relevant("citation manager", a)

    def test_word_boundary_not_substring(self):
        # 'counter' must NOT match inside 'encounter' (word-boundary, not substring)
        assert extract.relevance_score("rep counter", app("Encounter Log")) == 0.0
        assert not extract.is_relevant("rep counter", app("Encounter Log"))


class TestSubjectMatching:
    @pytest.mark.parametrize(
        ("term", "subject"),
        [
            ("cbt calculator", ["cbt"]),
            ("mod timer", ["mod"]),
            ("tip app", ["tip"]),
            ("reading log planner", ["reading", "log"]),  # only the trailing tool word goes
            ("youtube thumbnail maker", ["youtube", "thumbnail"]),
            ("mood", ["mood"]),
            ("timer", ["timer"]),
        ],
    )
    def test_subject_is_the_keyword_without_its_tool_word(self, term, subject):
        assert extract.subject_tokens(term) == subject

    @pytest.mark.parametrize(
        ("term", "name", "desc"),
        [
            ("cbt calculator", "Calculator Plus", "a calculator"),
            ("mod timer", "Interval Timer", "tabata timer"),
            ("subscription calculator", "Calculator", "a calculator " + "x " * 120 + "subscription terms"),
        ],
    )
    def test_sharing_only_the_tool_word_is_not_relevant(self, term, name, desc):
        assert not extract.is_relevant(term, app(name, desc=desc))

    def test_word_endings_match_but_word_middles_do_not(self):
        assert extract.subject_in_name("recipe manager", "Family Recipes")
        assert extract.subject_in_name("screen mirror log", "Screen Mirroring App")
        assert not extract.subject_in_name("rep counter", "Report Encounter")
        assert not extract.is_relevant("water tracker", app("Watermark Tracker"))
        assert not extract.subject_in_name("app", "Any App")

    def test_records_are_stamped_with_the_match_rule(self):
        rec = extract.to_record({"name": "pets"}, "dog log", extract.analyze("dog log", []), "2026-12-28T00:00:00Z")
        assert rec["supply"]["match_rule"] == extract.MATCH_RULE

    def test_labelled_store_results(self):
        """104 real results: nothing off-subject gets in; the only misses use a synonym for the
        subject ("focus" for study, "feel" for mood)."""
        with open(f"{extract.HERE}/labels/app-relevance.json", encoding="utf-8") as f:
            rows = json.load(f)["rows"]
        wrongly_in, missed = [], []
        for r in rows:
            desc = ["x"] * r["words"]
            for word, n in r["counts"].items():
                if n:
                    desc[r["first"][word]] = word
                    desc += [word] * (n - 1)
            got = extract.about_subject(r["query"], {"trackName": r["app"], "description": " ".join(desc)})
            if got and not r["about"]:
                wrongly_in.append(r["app"])
            elif r["about"] and not got:
                missed.append(r["app"])
        assert wrongly_in == []
        assert len(missed) <= 4


class TestAnalyze:
    def test_absent_in_store_when_nothing_relevant(self):
        sig = extract.analyze("mood tracker", [app("Tiny Tower"), app("Land Builder")])
        assert sig["gap_type"] == "absent-in-store"
        assert sig["relevant_incumbents"] == 0
        assert sig["disruption"] is False
        assert sig["verdict"] == "CANDIDATE*"  # unverified-absent on default (non-community) channel

    def test_served_market_rejects(self):
        res = [
            app("Mood Tracker Plus", rating=4.8, count=5000, days=10),
            app("Daily Mood Tracker", rating=4.7, count=3000, days=20),
        ]
        sig = extract.analyze("mood tracker", res)
        assert sig["gap_type"] == "served"
        assert sig["verdict"] == "REJECT"
        assert sig["disruption"] is False  # market_size 5000 < 8000

    def test_nascent_when_relevant_but_tiny(self):
        # word-boundary relevance: use an exact-token name (not "Moodly", which no longer
        # matches "mood" now that matching is whole-token, not substring)
        sig = extract.analyze("mood tracker", [app("Mood Tracker", rating=5.0, count=8, days=10)])
        assert sig["gap_type"] == "nascent"
        assert sig["credible_incumbents"] == 0

    def test_disruption_flag_on_big_mediocre_leader(self):
        sig = extract.analyze("mood tracker", [app("Mood Tracker Pro", rating=4.1, count=50000, days=10)])
        assert sig["market_size"] == 50000
        assert sig["leader_rating"] == 4.1
        assert sig["disruption"] is True
        assert sig["verdict"] == "DISRUPT"

    def test_well_rated_giant_is_NOT_star_disruption(self):
        # The documented finding: stars can't see the resented giant (4.7 > 4.2 gate).
        sig = extract.analyze("mood tracker", [app("Mood Tracker", rating=4.7, count=100000, days=10)])
        assert sig["market_size"] == 100000
        assert sig["disruption"] is False

    def test_community_channel_absent_is_candidate_star(self):
        sig = extract.analyze("valheim base builder", [app("Random Game")], discovery_channel="community")
        assert sig["supply_confidence"] == "low"
        assert sig["verdict"] == "CANDIDATE*"


# ───────────────────────── resented_giants.py ─────────────────────────


class TestResentScan:
    def test_scores_pricing_and_ads_gripes(self):
        reviews = [
            (1, "Paywall", "everything is behind a paywall now, have to pay for basics"),
            (1, "Ads", "so many ads, an ad every entry"),
            (2, "meh", "it is fine i guess"),
            (1, "Greedy", "cash grab subscription, used to be free"),
        ]
        out = rg.scan(reviews)
        assert out["n_low"] == 4
        assert out["cat_hits"]["pricing"] >= 2
        assert out["cat_hits"]["ads"] >= 1
        assert out["switch_hits"] == 3  # 3 of 4 reviews carry a switch-driving gripe
        assert out["resent_frac"] == 0.75
        assert len(out["gripes"]) >= 1

    def test_empty_reviews(self):
        out = rg.scan([])
        assert out["resent_frac"] == 0.0
        assert out["gripes"] == []

    def test_gripe_terms_match_at_word_boundaries(self):
        # 'ads' must not match 'heads'; 'charge' must not match 'discharge'
        out = rg.scan([(1, "great", "nodding my heads while I discharge the battery")])
        assert out["cat_hits"]["ads"] == 0
        assert out["cat_hits"]["pricing"] == 0
        assert out["switch_hits"] == 0


# ───────────────────────── broad_pass.py ─────────────────────────


class TestBroadScore:
    def test_app_intent_and_on_topic(self):
        s = broad_pass.score("mood tracker", ["mood tracker app", "mood tracker free", "mood tracker online"])
        assert s["app_intent"] == 1
        assert s["on_topic"] == 3
        assert s["broad_interest"] == 3 + 4 * 1

    def test_word_boundary_not_substring(self):
        # 'counter' must not match inside 'counterargument'
        s = broad_pass.score("counter widget", ["counterargument essays", "counterculture"])
        assert s["on_topic"] == 0
        assert s["app_intent"] == 0


# ───────────────────────── export_dashboard.py ─────────────────────────


class TestExportPure:
    def test_old_record_drops_a_leader_that_only_shares_the_tool_word(self):
        """The live board scored "cbt calculator" against a plain calculator with 409,948 ratings."""
        rec = {
            "canonical_query": "cbt calculator",
            "supply": {
                "market_size": 409948,
                "leader_rating": 4.1,
                "disruption": True,
                "solutions": [{"app": "Calculator‰", "rating": 4.1, "rating_count": 409948}],
            },
        }
        assert dash.disruption(rec) == (0, None, None, False)
        rec.update(verdict_heuristic="DISRUPT", gap={"gap_type": "served"})
        rec["supply"]["best_existing_satisfaction"] = "high"
        assert dash.effective_verdict(rec) == "REJECT"  # not a leftover DISRUPT
        rec["supply"]["best_existing_satisfaction"] = "medium"
        assert dash.effective_verdict(rec) == "WATCH"
        rec["supply"]["solutions"].append({"app": "CBT Diary", "rating": 4.0, "rating_count": 9000})
        assert dash.disruption(rec) == (9000, 4.0, "CBT Diary", True)
        assert dash.effective_verdict(rec) == "DISRUPT"

    def test_subject_matched_record_keeps_a_leader_found_by_description(self):
        rec = {
            "canonical_query": "mood tracker",
            "supply": {
                "match_rule": extract.MATCH_RULE,
                "market_size": 69967,
                "leader_rating": 4.81,
                "disruption": False,
                "solutions": [
                    {"app": "DailyBean", "rating": 4.81, "rating_count": 69967},
                    {"app": "Daylio Mood Tracker", "rating": 4.77, "rating_count": 60703},
                ],
            },
        }
        assert dash.disruption(rec) == (69967, 4.81, "DailyBean", False)
        del rec["supply"]["match_rule"]
        assert dash.disruption(rec)[2] == "Daylio Mood Tracker"  # unverifiable by name until rechecked

    def test_cbonus_thresholds(self):
        assert (dash.cbonus(None), dash.cbonus(9), dash.cbonus(30), dash.cbonus(500)) == (0, 0, 1, 2)

    @pytest.mark.parametrize(
        ("mentions", "verdict", "bonus"), [(10, "WATCH", 1), (49, "WATCH", 1), (50, "CANDIDATE", 2)]
    )
    def test_hacker_news_cutoffs_are_inclusive(self, mentions, verdict, bonus):
        cm = {"source": "hackernews", "mentions": mentions}
        rec = {
            "discovery_channel": "community",
            "verdict_heuristic": "CANDIDATE",
            "demand": {"community_metric": cm},
        }
        assert enrich.recompute(rec, cm)[0] == verdict
        assert dash.cbonus(mentions, "hackernews") == bonus
        assert rank.community_bonus(rec) == (bonus, mentions)

    def test_cbonus_normalized_by_source(self):
        # units differ by source: 300 YouTube views is nothing, 25 StackExchange posts is strong
        assert dash.cbonus(300, "youtube") == 0
        assert dash.cbonus(3000, "youtube") == 1
        assert dash.cbonus(60000, "youtube") == 2
        assert dash.cbonus(25, "stackexchange") == 2

    def test_disruption_uses_detector_fields(self):
        rec = {
            "canonical_query": "mood",
            "supply": {
                "market_size": 50000,
                "leader_rating": 4.1,
                "disruption": True,
                "solutions": [{"app": "Mood Tracker", "rating": 4.1, "rating_count": 50000}],
            },
        }
        assert dash.disruption(rec) == (50000, 4.1, "Mood Tracker", True)

    def test_disruption_legacy_derivation(self):
        rec = {
            "canonical_query": "mood tracker",
            "supply": {
                "solutions": [
                    {"app": "Mood Tracker Pro", "rating": 4.1, "rating_count": 50000},
                    {"app": "Unrelated", "rating": 5.0, "rating_count": 999999},
                ]
            },
        }
        ms, lr, lapp, tgt = dash.disruption(rec)
        assert ms == 50000
        assert lapp == "Mood Tracker Pro"
        assert tgt is True

    def test_wedge_from(self):
        assert dash.wedge_from(None) is None
        assert dash.wedge_from({"cat_hits": {}}) is None
        w = dash.wedge_from({"cat_hits": {"pricing": 5, "ads": 2}})
        assert len(w) == 2
        assert "money model" in w[0]  # pricing ranked first


# ───────────────────────── enrich_community.py ─────────────────────────


class TestRecompute:
    def _rec(self, verdict="CANDIDATE", ch="community"):
        return {"discovery_channel": ch, "verdict_heuristic": verdict}

    def test_corroborated(self):
        assert enrich.recompute(self._rec(), {"source": "hackernews", "mentions": 500}) == (
            "CANDIDATE",
            "community-corroborated",
        )

    def test_too_thin(self):
        assert enrich.recompute(self._rec(), {"source": "hackernews", "mentions": 9})[0] == "REJECT"

    def test_weak(self):
        assert enrich.recompute(self._rec(), {"source": "hackernews", "mentions": 30})[0] == "WATCH"

    def test_non_community_untouched(self):
        assert enrich.recompute(self._rec(ch="app-store"), {"source": "hackernews", "mentions": 5})[0] == "CANDIDATE"

    def test_youtube_uses_view_thresholds(self):
        # youtube corroborate = 50k views; 40k is only 'weak'
        assert enrich.recompute(self._rec(), {"source": "youtube", "mentions": 40000})[0] == "WATCH"
        assert enrich.recompute(self._rec(), {"source": "youtube", "mentions": 60000})[0] == "CANDIDATE"


# ───────────────────────── rank_starter_list.py ─────────────────────────


class TestCommunityBonus:
    def _rec(self, m):
        return {"demand": {"community_metric": {"mentions": m}}}

    def test_bonus_tiers(self):
        assert rank.community_bonus(self._rec(500)) == (2, 500)
        assert rank.community_bonus(self._rec(30)) == (1, 30)
        assert rank.community_bonus(self._rec(9)) == (0, 9)
        assert rank.community_bonus({}) == (0, None)

    def test_bonus_normalized_by_source(self):
        # 40k YouTube views is only weak (1); 500 HN or 25 StackExchange posts corroborate (2)
        yt = {"demand": {"community_metric": {"source": "youtube", "mentions": 40000}}}
        hn = {"demand": {"community_metric": {"source": "hackernews", "mentions": 500}}}
        se = {"demand": {"community_metric": {"source": "stackexchange", "mentions": 25}}}
        assert rank.community_bonus(yt) == (1, 40000)
        assert rank.community_bonus(hn) == (2, 500)
        assert rank.community_bonus(se) == (2, 25)


# ───────────────────────── deep_dive.py ─────────────────────────


class TestSynthWedge:
    def test_magnitude_ordered_and_thresholded(self):
        w = deep_dive.synth_wedge({"pricing / paywall": 10, "ads": 5, "missing / limited": 1}, {"simple": 3})
        assert "money model" in w[0]  # pricing dominant -> first
        assert "ad-free" in w[1].lower()  # ads second
        assert not any("feature gaps" in b for b in w)  # missing=1 below threshold
        assert "Keep what they love" in w[-1]

    def test_no_gripes_no_loves(self):
        assert deep_dive.synth_wedge({"missing / limited": 1}, {}) == []


class TestDeepDiveResentFrac:
    def test_counts_each_low_review_at_most_once(self):
        # one review hitting pricing+ads+enshittification must count once, so resent_frac
        # can't exceed 1.0 (the old sum-of-category-hits bug returned 1.5/… here)
        revs = [(1, "bad", "paywall and ads and it got worse"), (2, "meh", "just fine")]
        out = deep_dive.analyze_reviews(revs)
        assert out["resent_frac"] == 0.5

    def test_resent_frac_zero_when_no_low(self):
        assert deep_dive.analyze_reviews([(5, "love", "great")])["resent_frac"] == 0

    def test_gripe_terms_match_at_word_boundaries(self):
        # 'ads' must not match 'heads'; 'charge' must not match 'discharge' — no false gripes
        out = deep_dive.analyze_reviews([(1, "great", "nodding my heads while I discharge the battery")])
        assert out["gripes"].get("ads", 0) == 0
        assert out["gripes"].get("pricing / paywall", 0) == 0
        assert out["resent_frac"] == 0.0


# ───────────────────────── pipeline.py ─────────────────────────


class TestPipelineBuild:
    def test_build_injects_and_escapes_script(self, tmp_path):
        import pipeline

        tmpl = tmp_path / "t.html"
        tmpl.write_text("<head></head><script>const D=__DATA__;</script>")
        data = tmp_path / "d.json"
        data.write_text('[{"x":"a</script>b"}]')
        html = tmp_path / "o.html"
        pipeline.build_dashboard(str(tmpl), str(data), str(html))
        s = html.read_text()
        assert "__DATA__" not in s
        assert "\\u003c/script>" in s  # the data's '<' (of </script>) was neutralized
        assert s.count("</script>") == 1  # only the real (template) closing tag remains

    def test_build_escapes_mixed_case_script_delimiter(self, tmp_path):
        import pipeline

        tmpl = tmp_path / "t.html"
        tmpl.write_text("<script>const D=__DATA__;</script>")
        data = tmp_path / "d.json"
        data.write_text('[{"x":"a</ScRiPt><script>alert(1)</script>b"}]')
        html = tmp_path / "o.html"
        pipeline.build_dashboard(str(tmpl), str(data), str(html))
        s = html.read_text()
        # every '<' from the data is neutralized regardless of tag casing/spacing
        assert "</ScRiPt>" not in s
        assert s.count("<script>") == 1  # only the template's real opening tag
        assert s.count("</script>") == 1  # only the template's real closing tag

    def test_build_requires_placeholder(self, tmp_path):
        import pytest

        import pipeline

        tmpl = tmp_path / "t.html"
        tmpl.write_text("<script>no placeholder</script>")
        data = tmp_path / "d.json"
        data.write_text("[]")
        with pytest.raises(ValueError):
            pipeline.build_dashboard(str(tmpl), str(data), str(tmp_path / "o.html"))


class TestBroadPassScoring:
    def test_app_intent_premium_over_generic(self):
        # app intent keywords score higher
        s1 = broad_pass.score("tracker app", ["tracker app", "mood tracking app"])
        s2 = broad_pass.score("tracker", ["tracker", "mood tracker"])
        assert s1["app_intent"] > s2.get("app_intent", 0)

    def test_no_matches_zero_score(self):
        s = broad_pass.score("mood tracker", ["health fitness", "workout planner"])
        assert s["on_topic"] == 0
        assert s["broad_interest"] == 0


class TestRankingLogic:
    def test_community_bonus_scales_by_mentions(self):
        rec_high = {"demand": {"community_metric": {"mentions": 1000}}}
        rec_low = {"demand": {"community_metric": {"mentions": 30}}}
        bonus_high, _ = rank.community_bonus(rec_high)
        bonus_low, _ = rank.community_bonus(rec_low)
        assert bonus_high > bonus_low


class TestAnalyzeComprehensive:
    def test_credible_leader_requires_rating_count(self):
        # High rating but low count should not be credible
        sig = extract.analyze("mood tracker", [app("Mood Tracker", rating=5.0, count=10, days=5)])
        assert sig["credible_incumbents"] == 0

    def test_low_supply_confidence_when_old(self):
        sig = extract.analyze("mood tracker", [app("Mood Tracker", rating=4.5, count=1000, days=200)])
        assert sig["supply_confidence"] in ("low", "medium")

    def test_empty_list_absent_in_store(self):
        sig = extract.analyze("mood tracker", [])
        assert sig["gap_type"] == "absent-in-store"
        assert sig["verdict"] == "CANDIDATE"  # medium confidence when no results on app-store channel


class TestResentGiantsEdgeCases:
    def test_empty_categories_returns_empty_gripes(self):
        out = rg.scan([(1, "bad", "some complaint with no keywords")])
        assert out["n_low"] == 1
        assert out["switch_hits"] == 0
        assert out["gripes"] == []

    def test_phrase_gripe_matching(self):
        # "no longer free" is a pricing phrase (and "no longer" a missing-feature one)
        out = rg.scan([(1, "paid", "no longer free")])
        assert out["n_low"] == 1
        assert out["cat_hits"]["pricing"] == 1
        assert out["switch_hits"] == 1
