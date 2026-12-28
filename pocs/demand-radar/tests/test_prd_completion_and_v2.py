"""Tests for PRD FR-1..FR-7 completion, genre collision guard, resentment delta alerts,
DemandRadar v2 OSS signals, and the Incubator funnel hub."""

import email.message
import json
import urllib.error
from datetime import date

import pytest
from helpers import make_record, read_jsonl

import broad_pass
import build_hub
import digest
import enrich_community as enrich
import errors
import export_dashboard as dash
import extract
import oss_signals
import pipeline
import promote
import promotion_queue as pq
import records
import resented_giants as rg
import weekly

TODAY = date(2026, 12, 26)


def _http_err(code):
    return urllib.error.HTTPError("https://example.test", code, f"HTTP {code}", email.message.Message(), None)


# ───────────────────────── FR-1(b)/(d): immediate ThrottleError breakers ─────────────────────────


class TestImmediateThrottleBreakers:
    @pytest.mark.parametrize("code", [403, 429])
    def test_extract_aborts_on_first_throttle_status(self, tmp_path, write_jsonl, monkeypatch, http, sleeps, code):
        monkeypatch.setattr(extract, "_next_at", [0.0])
        kw = write_jsonl(
            tmp_path / "kw.jsonl",
            [{"keyword": f"term {i}", "vertical": "pets", "discovery_channel": "app-store"} for i in range(10)],
        )
        out = tmp_path / "records.jsonl"
        http.add("itunes.apple.com/search", _http_err(code))
        with pytest.raises(errors.ThrottleError, match=str(code)):
            extract.run(keywords_path=kw, out_path=str(out), workers=1, rate=600)
        assert len(http.calls) == 1
        assert sleeps == []
        assert not out.exists() or out.read_text(encoding="utf-8") == ""

    def test_extract_fetch_result_reports_throttle_flag(self, http, sleeps):
        http.add("itunes.apple.com/search", _http_err(429))
        assert extract.fetch_result("x") == ([], False, True)
        assert sleeps == []

    def test_extract_run_catches_throttle_error_from_fetch(self, tmp_path, write_jsonl, monkeypatch):
        kw = write_jsonl(
            tmp_path / "kw.jsonl",
            [{"keyword": f"term {i}", "vertical": "pets"} for i in range(5)],
        )
        calls = []

        def fake_fetch(term, country="us", limit=20):
            calls.append(term)
            raise errors.ThrottleError("HTTP 429")

        monkeypatch.setattr(extract, "fetch", fake_fetch)
        monkeypatch.setattr(extract, "_next_at", [0.0])
        with pytest.raises(errors.ThrottleError):
            extract.run(keywords_path=kw, out_path=str(tmp_path / "r.jsonl"), workers=1, rate=600)
        assert len(calls) == 1

    @pytest.mark.parametrize("code", [403, 429])
    def test_broad_pass_aborts_on_first_throttle_status(self, tmp_path, write_jsonl, monkeypatch, code):
        inp = write_jsonl(
            tmp_path / "k.jsonl",
            [{"keyword": f"kw {i}", "vertical": "pets"} for i in range(6)],
        )
        out = tmp_path / "broad.jsonl"
        calls = []

        def fake_suggest(term, engine="ddg"):
            calls.append(term)
            raise _http_err(code)

        monkeypatch.setattr(broad_pass, "suggest", fake_suggest)
        monkeypatch.setattr(broad_pass, "_next_at", [0.0])
        with pytest.raises(errors.ThrottleError, match=str(code)):
            broad_pass.run(inp=inp, out=str(out), workers=1)
        assert len(calls) == 1
        assert out.read_text(encoding="utf-8") == ""

    def test_broad_pass_records_non_throttle_http_error(self, tmp_path, write_jsonl, monkeypatch):
        inp = write_jsonl(tmp_path / "k.jsonl", [{"keyword": "kw 0", "vertical": "pets"}])
        out = tmp_path / "broad.jsonl"
        monkeypatch.setattr(broad_pass, "suggest", lambda *a, **k: (_ for _ in ()).throw(_http_err(500)))
        monkeypatch.setattr(broad_pass, "_next_at", [0.0])
        counts = broad_pass.run(inp=inp, out=str(out), workers=1)
        assert counts == {"n": 1, "fail": 1}

    @pytest.mark.parametrize("code", [403, 429])
    def test_resented_giants_persists_partial_and_raises_on_reviews_throttle(self, tmp_path, write_jsonl, http, code):
        r1 = make_record("k1", market=10000, solutions=[{"app": "AppOne", "id": 1, "rating_count": 10000}])
        r2 = make_record("k2", market=10000, solutions=[{"app": "AppTwo", "id": 2, "rating_count": 10000}])
        r3 = make_record("k3", market=10000, solutions=[{"app": "AppThree", "id": 3, "rating_count": 10000}])
        inp = write_jsonl(tmp_path / "records.jsonl", [r1, r2, r3])
        out = tmp_path / "resented.json"
        http.add("id=1", {"feed": {"entry": []}})
        http.add("id=2", _http_err(code))
        with pytest.raises(errors.ThrottleError, match=str(code)):
            rg.run(inp=inp, out_path=str(out), sleep=0)
        saved = json.loads(out.read_text(encoding="utf-8"))
        assert "appone" in saved
        assert "apptwo" not in saved
        assert "appthree" not in saved

    def test_resented_giants_raises_on_resolve_id_throttle(self, tmp_path, write_jsonl, http):
        r1 = make_record("k1", market=10000, solutions=[{"app": "AppOne", "rating_count": 10000}])
        r2 = make_record("k2", market=10000, solutions=[{"app": "AppTwo", "rating_count": 10000}])
        inp = write_jsonl(tmp_path / "records.jsonl", [r1, r2])
        out = tmp_path / "resented.json"
        http.add("itunes.apple.com/search", _http_err(403))
        with pytest.raises(errors.ThrottleError, match="403"):
            rg.run(inp=inp, out_path=str(out), sleep=0)
        assert len(http.calls) == 1
        assert out.exists()

    def test_rescans_alternate_with_leaders_never_scanned(self, tmp_path, write_jsonl, monkeypatch):
        """A big recheck must not fill the capped batch and leave newly proven markets unscanned."""

        def rec(name):
            row = make_record(f"{name} log")
            row["supply"].update(
                market_size=9000, solutions=[{"app": name, "id": name, "rating": 4.8, "rating_count": 9000}]
            )
            return row

        inp = write_jsonl(tmp_path / "records.jsonl", [rec(n) for n in ("old1", "old2", "old3", "new1")])
        out = tmp_path / "resented.json"
        old = {n: {"app": n, "market": 9000, "resented": False} for n in ("old1", "old2", "old3")}
        out.write_text(json.dumps(old), encoding="utf-8")
        scanned = []
        monkeypatch.setattr(rg, "fetch_low_reviews", lambda tid: scanned.append(tid))
        rg.run(inp=str(inp), out_path=str(out), sleep=0, max_n=2, refresh=set(old))
        assert scanned == ["old1", "new1"]

    def test_resented_giants_refresh_preserves_prior_valid_record_on_transient_errors(
        self, tmp_path, write_jsonl, monkeypatch
    ):
        prior_lookup = {
            "app": "LookupFail",
            "id": None,
            "market": 12000,
            "vert": "pets",
            "kw": "k1",
            "leaderR": 4.7,
            "resented": True,
            "resent_frac": 0.55,
            "cat_hits": {"pricing": 6, "ads": 0, "enshittification": 0, "missing": 0},
            "gripes": [{"r": 1, "t": "Paywall", "b": "Too pricey", "c": ["pricing"]}],
        }
        prior_reviews = {
            "app": "ReviewFail",
            "id": 22,
            "market": 15000,
            "vert": "pets",
            "kw": "k2",
            "leaderR": 4.6,
            "resented": True,
            "resent_frac": 0.60,
            "cat_hits": {"pricing": 4, "ads": 2, "enshittification": 0, "missing": 0},
            "gripes": [{"r": 1, "t": "Ads", "b": "Full of ads", "c": ["ads"]}],
        }
        inp = write_jsonl(
            tmp_path / "records.jsonl",
            [
                make_record("k1", market=12000, solutions=[{"app": "LookupFail", "rating_count": 12000}]),
                make_record("k2", market=15000, solutions=[{"app": "ReviewFail", "id": 22, "rating_count": 15000}]),
            ],
        )
        out = tmp_path / "resented.json"
        out.write_text(json.dumps({"lookupfail": prior_lookup, "reviewfail": prior_reviews}), encoding="utf-8")
        monkeypatch.setattr(rg, "resolve_id", lambda name: (_ for _ in ()).throw(OSError("timeout")))
        monkeypatch.setattr(rg, "fetch_low_reviews", lambda tid: None)
        res = rg.run(inp=inp, out_path=str(out), sleep=0, refresh={"lookupfail", "reviewfail"})
        assert res["lookupfail"] == prior_lookup
        assert res["reviewfail"] == prior_reviews
        saved = json.loads(out.read_text(encoding="utf-8"))
        assert saved["lookupfail"] == prior_lookup
        assert saved["reviewfail"] == prior_reviews


# ───────────────────────── Genre-collision guard & digest delta alerts ─────────────────────────


class TestGenreGuardAndDigestSpikes:
    def test_genre_compatible_allows_missing_genre(self):
        assert extract.genre_compatible("mental-wellness", "mood tracker", {"trackName": "Mood Tracker"}) is True

    def test_genre_compatible_blocks_cross_domain_collisions(self):
        calc = {"trackName": "Smart Calculator", "primaryGenreName": "Utilities"}
        assert extract.genre_compatible("mental-wellness", "mood tracker", calc) is False
        assert extract.genre_compatible("everyday-utilities", "tip calculator", calc) is True
        assert extract.genre_compatible("mental-wellness", "stress calculator", calc) is True

        food = {"trackName": "Budget Meal", "primaryGenreName": "Food & Drink"}
        assert extract.genre_compatible("finance-money", "budget tracker", food) is False
        assert extract.genre_compatible("finance-money", "food budget", food) is True

        ticket = {"trackName": "Game Ticket Seat", "primaryGenreName": "Entertainment"}
        assert extract.genre_compatible("tabletop-ttrpg", "game seat", ticket) is False
        assert extract.genre_compatible("tabletop-ttrpg", "game tickets", ticket) is True

    def test_analyze_filters_incompatible_genre_and_stores_genre(self):
        apps = [
            {
                "trackName": "Mood Calculator",
                "description": "mood tracker",
                "primaryGenreName": "Utilities",
                "averageUserRating": 4.9,
                "userRatingCount": 50000,
            },
            {
                "trackName": "Mood Tracker Pro",
                "description": "daily mood tracker",
                "primaryGenreName": "Health & Fitness",
                "averageUserRating": 4.6,
                "userRatingCount": 1000,
            },
        ]
        sig = extract.analyze("mood tracker", apps, vertical="mental-wellness")
        assert sig["relevant_incumbents"] == 1
        assert sig["market_size"] == 1000
        assert sig["top_apps"][0]["genre"] == "Utilities"
        assert sig["top_apps"][1]["genre"] == "Health & Fitness"

    def test_export_disruption_respects_stored_genre(self):
        rec = {
            "canonical_query": "mood tracker",
            "industry": "mental-wellness",
            "supply": {
                "solutions": [
                    {
                        "app": "Mood Tracker Calculator",
                        "genre": "Utilities",
                        "rating": 3.5,
                        "rating_count": 50000,
                    }
                ]
            },
        }
        assert dash.disruption(rec) == (0, None, None, False)

    def test_digest_lists_resentment_spikes_sorted_descending(self):
        md = digest.build(
            today=TODAY,
            rows=[],
            prev_rows=[],
            info={"week": "2026-W52", "scored": 0, "pending_total": 0},
            resented_before={
                "alpha": {"app": "Alpha", "resent_frac": 0.30},
                "beta": {"app": "Beta", "resent_frac": 0.40},
                "steady": {"app": "Steady", "resent_frac": 0.50},
                "missing": {"app": "Missing", "resent_frac": None},
            },
            resented_after={
                "alpha": {"app": "Alpha", "resent_frac": 0.45, "market": 10000, "kw": "a", "vert": "v"},
                "beta": {"app": "Beta", "resent_frac": 0.65, "market": 20000, "kw": "b", "vert": "v"},
                "steady": {"app": "Steady", "resent_frac": 0.55, "market": 10000, "kw": "s", "vert": "v"},
                "missing": {"app": "Missing", "resent_frac": 0.90, "market": 10000, "kw": "m", "vert": "v"},
                "newonly": {"app": "NewOnly", "resent_frac": 0.90, "market": 10000, "kw": "n", "vert": "v"},
            },
            dives=[],
            degraded=[],
        )
        assert "## Resentment spikes (≥ +10pp) (2)" in md
        section = md.split("## Resentment spikes (≥ +10pp) (2)")[1].split("##")[0]
        assert section.index("Beta") < section.index("Alpha")
        assert "40% → 65% (+25pp)" in section
        assert "30% → 45% (+15pp)" in section
        assert "Steady" not in section
        assert "Missing" not in section
        assert "NewOnly" not in section


# ───────────────────────── FR-5, FR-6, FR-7 ─────────────────────────


class TestDecayNormalizationAndLabels:
    def test_recheck_by_and_expiry(self):
        assert records.compute_recheck_by("2026-12-01T00:00:00Z", "stale") == "2026-12-15"
        assert records.compute_recheck_by("2026-12-01", "low-quality") == "2026-12-15"
        assert records.compute_recheck_by("2026-12-01", "served", disruption=True) == "2026-12-22"
        assert records.compute_recheck_by("2026-12-01", "stale", disruption=True) == "2026-12-15"
        assert records.compute_recheck_by("2026-12-01", "nascent") == "2026-12-31"
        assert records.compute_recheck_by("2026-12-01", "absent-in-store") == "2027-01-15"
        assert records.compute_recheck_by("bad-date", "nascent") is None
        assert records.is_expired({"recheck_by": "2026-12-25"}, TODAY) is True
        assert records.is_expired({"recheck_by": "2026-12-26"}, TODAY) is False
        assert records.is_expired({}, TODAY) is False

    def test_upsert_jsonl_preserves_first_seen_and_appends_new(self, tmp_path, write_jsonl):
        path = write_jsonl(
            tmp_path / "records.jsonl",
            [
                {**make_record("old kw", industry="pets"), "first_seen": "2026-07-01", "recheck_by": "2026-07-15"},
                {**make_record("keep kw", industry="pets"), "first_seen": "2026-08-01"},
            ],
        )
        new_old = {**make_record("old kw", industry="pets"), "first_seen": "2026-12-26", "recheck_by": "2027-01-15"}
        brand_new = {**make_record("new kw", industry="pets"), "first_seen": "2026-12-26"}
        records.upsert_jsonl(path, [new_old, brand_new])
        rows = read_jsonl(path)
        assert [r["canonical_query"] for r in rows] == ["old kw", "keep kw", "new kw"]
        assert rows[0]["first_seen"] == "2026-07-01"
        assert rows[0]["recheck_by"] == "2027-01-15"

    def test_upsert_jsonl_legacy_row_keeps_captured_at_first_seen(self, tmp_path, write_jsonl):
        legacy = {**make_record("old kw", industry="pets"), "captured_at": "2026-07-22T10:00:00Z"}
        legacy.pop("first_seen", None)
        path = write_jsonl(tmp_path / "records.jsonl", [legacy])
        new = {**make_record("old kw", industry="pets"), "first_seen": "2026-12-26"}
        records.upsert_jsonl(path, [new])
        assert read_jsonl(path)[0]["first_seen"] == "2026-07-22"

    def test_upsert_jsonl_last_duplicate_wins_on_inserts(self, tmp_path):
        path = tmp_path / "records.jsonl"
        first = {**make_record("dup kw", industry="pets"), "marker": "first"}
        last = {**make_record("dup kw", industry="pets"), "marker": "last"}
        records.upsert_jsonl(str(path), [first, last])
        rows = read_jsonl(path)
        assert len(rows) == 1
        assert rows[0]["marker"] == "last"

    def test_merge_preserves_newer_base_supply_and_overlays_community_evidence(self, tmp_path, write_jsonl):
        base = write_jsonl(
            tmp_path / "records.jsonl",
            [
                {
                    **make_record("comm kw", industry="gaming-companions", channel="community", verdict="CANDIDATE*"),
                    "captured_at": "2026-12-26T04:00:00Z",
                    "recheck_by": "2027-01-25",
                    "gap": {"gap_type": "nascent"},
                    "provenance": [{"mechanism": "itunes-search", "collected_at": "2026-12-26T04:00:00Z"}],
                },
                {
                    **make_record("now served", industry="gaming-companions", channel="community", verdict="REJECT"),
                    "captured_at": "2026-12-26T04:00:00Z",
                    "recheck_by": "2027-02-09",
                },
            ],
        )
        old_cm = {"source": "hackernews", "match": "phrase", "mentions": 30, "collected_at": "2026-07-01T00:00:00Z"}
        old_prov = {"mechanism": "community-sizing", "source": "hackernews", "collected_at": "2026-07-01T00:00:00Z"}
        enriched = write_jsonl(
            tmp_path / "records.enriched.jsonl",
            [
                {
                    **make_record(
                        "comm kw",
                        industry="gaming-companions",
                        channel="community",
                        verdict="WATCH",
                        gap="stale",
                        community=old_cm,
                    ),
                    "captured_at": "2026-07-01T00:00:00Z",
                    "first_seen": "2026-07-01",
                    "recheck_by": "2026-07-15",
                    "community_note": "community-weak",
                    "corroboration_count": 2,
                    "provenance": [old_prov],
                },
                {
                    **make_record("now served", industry="gaming-companions", channel="community", verdict="CANDIDATE"),
                    "captured_at": "2026-07-01T00:00:00Z",
                    "community_note": "community-corroborated",
                    "corroboration_count": 2,
                },
            ],
        )
        merged = {r["canonical_query"]: r for r in records.merge(base, enriched)}
        comm = merged["comm kw"]
        assert comm["captured_at"] == "2026-12-26T04:00:00Z"
        assert comm["recheck_by"] == "2027-01-25"
        assert comm["gap"]["gap_type"] == "nascent"
        assert comm["first_seen"] == "2026-07-01"
        assert comm["demand"]["community_metric"] == old_cm
        assert comm["verdict_heuristic"] == "WATCH"
        assert comm["community_note"] == "community-weak"
        assert comm["corroboration_count"] == 2
        assert [p["mechanism"] for p in comm["provenance"]] == ["itunes-search", "community-sizing"]
        assert merged["now served"]["verdict_heuristic"] == "REJECT"
        assert "community_note" not in merged["now served"]

    def test_enrich_recovers_prior_watch_and_reject_from_base_verdict(self, tmp_path, write_jsonl, monkeypatch):
        inp = write_jsonl(
            tmp_path / "records.jsonl",
            [
                make_record("was watch", industry="unmapped", channel="community", verdict="CANDIDATE*"),
                make_record("was reject", industry="unmapped", channel="community", verdict="CANDIDATE*"),
                make_record("base cand", industry="unmapped", channel="community", verdict="CANDIDATE"),
                make_record("supply reject", industry="unmapped", channel="community", verdict="REJECT"),
            ],
        )
        stale_prov = [{"mechanism": "community-sizing", "source": "hackernews", "collected_at": "2026-07-01T00:00:00Z"}]
        out = write_jsonl(
            tmp_path / "enriched.jsonl",
            [
                {
                    **make_record("was watch", industry="unmapped", channel="community", verdict="WATCH"),
                    "community_note": "community-weak",
                    "corroboration_count": 2,
                    "provenance": stale_prov,
                },
                {
                    **make_record("was reject", industry="unmapped", channel="community", verdict="REJECT"),
                    "community_note": "community-too-thin",
                    "corroboration_count": 2,
                    "provenance": stale_prov,
                },
                {
                    **make_record("base cand", industry="unmapped", channel="community", verdict="WATCH"),
                    "community_note": "community-weak",
                    "corroboration_count": 2,
                },
            ],
        )
        monkeypatch.setattr(enrich, "fetch_for", lambda *a: {"source": "hackernews", "mentions": 400, "query": "q"})
        monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
        changed = enrich.run(inp=inp, out=str(out), sleep=0)
        by_kw = {r["canonical_query"]: r for r in read_jsonl(out)}
        assert {c[0] for c in changed} == {"was watch", "was reject", "base cand"}
        for kw in ("was watch", "was reject", "base cand"):
            assert by_kw[kw]["verdict_heuristic"] == "CANDIDATE"
            assert by_kw[kw]["community_note"] == "community-corroborated"
            assert by_kw[kw]["corroboration_count"] == 2
            cs = [p for p in by_kw[kw]["provenance"] if p["mechanism"] == "community-sizing"]
            assert len(cs) == 1
        assert by_kw["supply reject"]["verdict_heuristic"] == "REJECT"
        assert by_kw["supply reject"]["demand"]["community_metric"] is None

    def test_enrich_failed_fetch_preserves_prior_watch_verdict(self, tmp_path, write_jsonl, monkeypatch):
        inp = write_jsonl(
            tmp_path / "records.jsonl",
            [
                make_record("ok one", industry="unmapped", channel="community", verdict="CANDIDATE*"),
                make_record("fail one", industry="unmapped", channel="community", verdict="CANDIDATE*"),
            ],
        )
        out = write_jsonl(
            tmp_path / "enriched.jsonl",
            [
                {
                    **make_record("fail one", industry="unmapped", channel="community", verdict="WATCH"),
                    "community_note": "community-weak",
                    "corroboration_count": 2,
                }
            ],
        )

        def fake_fetch(rec, *_args):
            if rec["canonical_query"] == "fail one":
                return {"source": "none", "mentions": None}
            return {"source": "hackernews", "mentions": 400, "query": "ok"}

        monkeypatch.setattr(enrich, "fetch_for", fake_fetch)
        monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
        changed = enrich.run(inp=inp, out=str(out), sleep=0)
        by_kw = {r["canonical_query"]: r for r in read_jsonl(out)}
        assert [c[0] for c in changed] == ["ok one"]
        assert by_kw["fail one"]["verdict_heuristic"] == "WATCH"
        assert by_kw["fail one"]["community_note"] == "community-weak"

    def test_extract_recheck_upserts_in_place(self, tmp_path, write_jsonl, monkeypatch):
        path = write_jsonl(
            tmp_path / "records.jsonl",
            [{**make_record("mood tracker", industry="mental-wellness"), "first_seen": "2026-07-01"}],
        )
        monkeypatch.setattr(extract, "fetch", lambda *a, **k: ([], True))
        monkeypatch.setattr(extract, "_next_at", [0.0])
        counts = extract.recheck(
            [{"industry": "mental-wellness", "canonical_query": "mood tracker"}],
            out_path=str(path),
            workers=1,
            rate=600,
        )
        assert counts["ok"] == 1
        rows = read_jsonl(path)
        assert len(rows) == 1
        assert rows[0]["first_seen"] == "2026-07-01"
        assert rows[0]["recheck_by"]

    def test_select_expired_recheck_orders_oldest_first(self, tmp_path, write_jsonl):
        write_jsonl(
            tmp_path / "output" / "records.jsonl",
            [
                {**make_record("newer"), "recheck_by": "2026-12-20"},
                {**make_record("oldest"), "recheck_by": "2026-10-01"},
                {**make_record("live"), "recheck_by": "2027-02-01"},
            ],
        )
        picked = weekly.select_expired_recheck(TODAY, max_n=2, here=str(tmp_path))
        assert [r["canonical_query"] for r in picked] == ["oldest", "newer"]
        assert weekly.select_expired_recheck(TODAY, max_n=0, here=str(tmp_path)) == []

    def test_recheck_takes_the_best_idea_of_every_subject_first(self, tmp_path, write_jsonl):
        def expired(kw, by="2026-10-01"):
            return {**make_record(kw), "recheck_by": by}

        rows = [expired("mood log", "2026-09-01"), expired("mood tracker"), expired("mood journal"), expired("tip log")]
        write_jsonl(tmp_path / "output" / "records.jsonl", rows)
        vert = rows[0]["industry"]
        board = [
            {"vert": vert, "kw": "mood tracker", "score": 9.0},
            {"vert": vert, "kw": "mood journal", "score": 2.0, "dScore": 4.0},  # disruption counts double
            {"vert": vert, "kw": "tip log", "score": 1.0},
        ]
        (tmp_path / "output" / "dashboard-data.json").write_text(json.dumps(board), encoding="utf-8")
        picked = weekly.select_expired_recheck(TODAY, max_n=4, here=str(tmp_path))
        assert [r["canonical_query"] for r in picked] == ["mood tracker", "tip log", "mood journal", "mood log"]

    def test_our_own_ideas_are_rechecked_first(self, tmp_path, write_jsonl, monkeypatch):
        rows = [{**make_record(kw), "recheck_by": "2026-10-01"} for kw in ("tip log", "mood log", "mood tracker")]
        write_jsonl(tmp_path / "output" / "records.jsonl", rows)
        monkeypatch.setattr(weekly, "interest_keys", lambda: {(rows[2]["industry"], "mood tracker")})
        picked = weekly.select_expired_recheck(TODAY, max_n=1, here=str(tmp_path))
        assert [r["canonical_query"] for r in picked] == ["mood tracker"]

    def test_our_own_ideas_are_sized_even_when_rejected(self, tmp_path, write_jsonl, monkeypatch):
        rows = [make_record("tip log"), make_record("baton twirling", verdict="REJECT", gap="served")]
        inp = write_jsonl(tmp_path / "records.jsonl", rows)
        asked = []
        monkeypatch.setattr(enrich, "interest_keys", lambda: {(rows[1]["industry"], "baton twirling")})
        monkeypatch.setattr(
            enrich,
            "fetch_for",
            lambda rec, *_: (
                asked.append(rec["canonical_query"]) or {"source": "hackernews", "match": "phrase", "mentions": 3}
            ),
        )
        enrich.run(inp=str(inp), out=str(tmp_path / "out.jsonl"), sleep=0)
        assert asked == ["baton twirling", "tip log"]

    def test_weekly_pipeline_rechecks_when_expired_exist(self, monkeypatch, argv):
        calls = []
        monkeypatch.setattr(pipeline, "_today", lambda: TODAY)
        monkeypatch.setattr(pipeline.weekly, "snapshot", lambda: {"rows": [], "resented": {}, "records": 1})
        monkeypatch.setattr(pipeline.weekly, "count_records", lambda *a: 1)
        monkeypatch.setattr(pipeline.weekly, "priority_keys", lambda *a: set())
        monkeypatch.setattr(pipeline.generate_keywords, "run", lambda: calls.append("gen"))
        monkeypatch.setattr(pipeline.weekly, "select_slice", lambda *a, **k: {"exhausted": True})
        monkeypatch.setattr(pipeline.broad_pass, "run", lambda **k: calls.append("broad"))
        monkeypatch.setattr(pipeline.weekly, "pick_priority", lambda **k: calls.append("pick"))
        monkeypatch.setattr(pipeline.extract, "run", lambda **k: calls.append("extract"))
        monkeypatch.setattr(
            pipeline.weekly,
            "select_expired_recheck",
            lambda today, max_n=20: [{"industry": "pets", "canonical_query": "old kw"}],
        )
        monkeypatch.setattr(pipeline.extract, "recheck", lambda targets, **k: calls.append(("recheck", len(targets))))
        monkeypatch.setattr(pipeline.records, "stamp_first_seen", lambda *a: calls.append("stamp"))
        monkeypatch.setattr(pipeline.enrich_community, "run", lambda **k: calls.append("enrich"))
        monkeypatch.setattr(pipeline.resented_giants, "run", lambda **k: calls.append("resented"))
        monkeypatch.setattr(pipeline.export_dashboard, "main", lambda: calls.append("export"))
        monkeypatch.setattr(pipeline.weekly, "deep_dives", lambda **k: calls.append("deepdive"))
        monkeypatch.setattr(pipeline.rank_starter_list, "main", lambda: calls.append("rank"))
        monkeypatch.setattr(pipeline.promotion_queue, "main", lambda: calls.append("queue"))
        monkeypatch.setattr(pipeline.digest, "run", lambda **k: calls.append("digest"))
        monkeypatch.setattr(pipeline, "build_dashboard", lambda: calls.append("build"))
        argv("--preset", "weekly", "--recheck-max", "5")
        pipeline.main()
        assert ("recheck", 1) in calls

    def test_weekly_pipeline_derives_refresh_from_rescored_rows_not_expired(self, monkeypatch, argv):
        calls = []
        monkeypatch.setattr(pipeline, "_today", lambda: TODAY)
        monkeypatch.setattr(pipeline.weekly, "snapshot", lambda: {"rows": [], "resented": {}, "records": 1})
        monkeypatch.setattr(pipeline.weekly, "count_records", lambda *a: 1)
        monkeypatch.setattr(pipeline.weekly, "priority_keys", lambda *a: set())
        monkeypatch.setattr(pipeline.generate_keywords, "run", lambda: calls.append("gen"))
        monkeypatch.setattr(pipeline.weekly, "select_slice", lambda *a, **k: {"exhausted": True})
        monkeypatch.setattr(pipeline.broad_pass, "run", lambda **k: calls.append("broad"))
        monkeypatch.setattr(pipeline.weekly, "pick_priority", lambda **k: calls.append("pick"))
        monkeypatch.setattr(pipeline.extract, "run", lambda **k: calls.append("extract"))
        old_rec = make_record(
            "old kw",
            industry="pets",
            market=20000,
            solutions=[{"app": "OldLeader", "rating_count": 20000}],
        )
        new_rec = make_record(
            "old kw",
            industry="pets",
            market=25000,
            solutions=[{"app": "NewLeader", "rating_count": 25000}],
        )
        monkeypatch.setattr(pipeline.weekly, "select_expired_recheck", lambda today, max_n=20: [old_rec])

        def fake_recheck(targets, rescored_out=None, **k):
            assert rescored_out is not None
            rescored_out.append(new_rec)
            calls.append(("recheck", len(targets)))

        monkeypatch.setattr(pipeline.extract, "recheck", fake_recheck)
        monkeypatch.setattr(pipeline.records, "stamp_first_seen", lambda *a: calls.append("stamp"))
        monkeypatch.setattr(pipeline.enrich_community, "run", lambda **k: calls.append("enrich"))
        monkeypatch.setattr(pipeline.resented_giants, "run", lambda **k: calls.append(("resented", k.get("refresh"))))
        monkeypatch.setattr(pipeline.export_dashboard, "main", lambda: calls.append("export"))
        monkeypatch.setattr(pipeline.weekly, "deep_dives", lambda **k: calls.append("deepdive"))
        monkeypatch.setattr(pipeline.rank_starter_list, "main", lambda: calls.append("rank"))
        monkeypatch.setattr(pipeline.promotion_queue, "main", lambda: calls.append("queue"))
        monkeypatch.setattr(pipeline.digest, "run", lambda **k: calls.append("digest"))
        monkeypatch.setattr(pipeline, "build_dashboard", lambda: calls.append("build"))
        argv("--preset", "weekly", "--recheck-max", "5")
        pipeline.main()
        assert ("resented", {"newleader"}) in calls

    def test_extract_recheck_populates_rescored_out(self, tmp_path, write_jsonl, monkeypatch):
        path = write_jsonl(tmp_path / "records.jsonl", [make_record("mood tracker", industry="mental-wellness")])
        monkeypatch.setattr(extract, "fetch", lambda *a, **k: ([], True))
        monkeypatch.setattr(extract, "_next_at", [0.0])
        rescored = []
        extract.recheck(
            [{"industry": "mental-wellness", "canonical_query": "mood tracker"}],
            out_path=str(path),
            workers=1,
            rate=600,
            rescored_out=rescored,
        )
        assert len(rescored) == 1
        assert rescored[0]["canonical_query"] == "mood tracker"

    @pytest.mark.parametrize("throttle_stage", ["supply", "recheck", "resented"])
    def test_weekly_pipeline_skips_downstream_itunes_stages_when_throttled(
        self, monkeypatch, argv, capsys, throttle_stage
    ):
        calls = []
        monkeypatch.setattr(pipeline, "_today", lambda: TODAY)
        monkeypatch.setattr(pipeline.weekly, "snapshot", lambda: {"rows": [], "resented": {}, "records": 1})
        monkeypatch.setattr(pipeline.weekly, "count_records", lambda *a: 1)
        monkeypatch.setattr(pipeline.weekly, "priority_keys", lambda *a: set())
        monkeypatch.setattr(pipeline.generate_keywords, "run", lambda: calls.append("gen"))
        monkeypatch.setattr(pipeline.weekly, "select_slice", lambda *a, **k: {"exhausted": True})
        monkeypatch.setattr(pipeline.broad_pass, "run", lambda **k: calls.append("broad"))
        monkeypatch.setattr(pipeline.weekly, "pick_priority", lambda **k: calls.append("pick"))

        def fake_extract(**k):
            calls.append("extract")
            if throttle_stage == "supply":
                raise errors.ThrottleError("429 supply")

        def fake_recheck(targets, **k):
            calls.append("recheck")
            if throttle_stage == "recheck":
                raise errors.ThrottleError("429 recheck")

        def fake_resented(**k):
            calls.append("resented")
            if throttle_stage == "resented":
                raise errors.ThrottleError("429 resented")

        monkeypatch.setattr(pipeline.extract, "run", fake_extract)
        monkeypatch.setattr(
            pipeline.weekly,
            "select_expired_recheck",
            lambda today, max_n=20: [{"industry": "pets", "canonical_query": "old kw"}],
        )
        monkeypatch.setattr(pipeline.extract, "recheck", fake_recheck)
        monkeypatch.setattr(pipeline.records, "stamp_first_seen", lambda *a: calls.append("stamp"))
        monkeypatch.setattr(pipeline.enrich_community, "run", lambda **k: calls.append("enrich"))
        monkeypatch.setattr(pipeline.resented_giants, "run", fake_resented)
        monkeypatch.setattr(pipeline.export_dashboard, "main", lambda: calls.append("export"))
        monkeypatch.setattr(pipeline.weekly, "deep_dives", lambda **k: calls.append("deepdive"))
        monkeypatch.setattr(pipeline.rank_starter_list, "main", lambda: calls.append("rank"))
        monkeypatch.setattr(pipeline.promotion_queue, "main", lambda: calls.append("queue"))
        monkeypatch.setattr(pipeline.digest, "run", lambda **k: calls.append("digest"))
        monkeypatch.setattr(pipeline, "build_dashboard", lambda: calls.append("build"))
        argv("--preset", "weekly", "--recheck-max", "5")
        with pytest.raises(SystemExit) as exc:
            pipeline.main()
        assert exc.value.code == 1
        assert "deepdive" not in calls
        if throttle_stage == "supply":
            assert "recheck" not in calls
            assert "resented" not in calls
        elif throttle_stage == "recheck":
            assert "recheck" in calls
            assert "resented" not in calls
        else:
            assert "recheck" in calls
            assert "resented" in calls
        out = capsys.readouterr().out
        assert "deferring deep dives" in out

    def test_normalize_community_anchors_and_calibration_file(self):
        assert records.normalize_community(None, "hackernews") is None
        assert records.normalize_community(True, "hackernews") is None
        assert records.normalize_community(0, "hackernews") == 0.0
        assert records.normalize_community(-5, "youtube") == 0.0
        assert records.normalize_community(10, "hackernews") == 0.35
        assert records.normalize_community(50, "hackernews") == 0.7
        assert records.normalize_community(500, "hackernews") == 1.0
        assert records.normalize_community(10, "stackexchange") == 0.7
        assert records.normalize_community(50_000, "youtube") == 0.7
        assert records.normalize_community(10, "reddit") == 0.7
        assert 0.0 < records.normalize_community(5, "hackernews") < 0.35
        assert 0.35 < records.normalize_community(30, "hackernews") < 0.7
        assert 0.7 < records.normalize_community(275, "hackernews") < 1.0

        cal_path = f"{extract.HERE}/labels/community-calibration.json"
        with open(cal_path, encoding="utf-8") as f:
            cal = json.load(f)
        assert {e["source"] for e in cal["entries"]} == {"youtube", "stackexchange", "hackernews", "reddit"}
        for src, t in cal["thresholds"].items():
            assert (t["corroborate"], t["too_thin"]) == records.COMMUNITY_THRESHOLDS[src]

    @pytest.mark.parametrize(("source", "min_recall"), [("hackernews", 0.9), ("stackexchange", 0.5)])
    def test_measured_cutoffs_separate_real_phrases_from_grid_noise(self, source, min_recall):
        with open(f"{extract.HERE}/labels/community-calibration.json", encoding="utf-8") as f:
            rows = [e for e in json.load(f)["entries"] if e["source"] == source]
        corr = records.COMMUNITY_THRESHOLDS[source][0]
        real = [e["mentions"] >= corr for e in rows if e["demand"]]
        noise = [e["mentions"] >= corr for e in rows if not e["demand"]]
        assert len(noise) >= 10
        assert not any(noise)
        assert sum(real) / len(real) >= min_recall

    def test_backlog_skips_rows_a_forced_stackexchange_run_cannot_size(self, tmp_path, write_jsonl, monkeypatch):
        rows = [make_record("no site", industry="unmapped"), make_record("dog log", industry="pets-animals")]
        inp = write_jsonl(tmp_path / "records.jsonl", rows)
        asked = []

        def fake(rec, *_args):
            asked.append(rec["canonical_query"])
            return {"source": "stackexchange", "match": "phrase", "mentions": 3, "query": "q"}

        monkeypatch.setattr(enrich, "fetch_for", fake)
        enrich.run(inp=str(inp), out=str(tmp_path / "o.jsonl"), source="stackexchange", sleep=0, only=set(), fill=1)
        assert asked == ["dog log"]

    def _loose_board(self, tmp_path, write_jsonl):
        loose = {"source": "hackernews", "mentions": 53314, "match": None}
        prov = [{"mechanism": "supply-mapping"}, {"mechanism": "community-sizing", "source": "hackernews"}]
        noted = {"community_note": "community-corroborated", "corroboration_count": 2, "provenance": prov}

        def rec(kw, verdict, community=None, **extra):
            row = make_record(kw, industry="unmapped", channel="community", verdict=verdict, community=community)
            return {**row, **extra}

        inp = write_jsonl(tmp_path / "output" / "records.jsonl", [rec("fuel counter", "WATCH"), rec("phrase", "WATCH")])
        out = write_jsonl(
            tmp_path / "output" / "records.enriched.jsonl",
            [
                rec("fuel counter", "CANDIDATE", loose, **noted),
                rec("phrase", "CANDIDATE", {"source": "hackernews", "mentions": 80}, **noted),
            ],
        )
        return inp, out

    def test_loose_counts_and_their_verdicts_are_dropped_on_load(self, tmp_path, write_jsonl):
        self._loose_board(tmp_path, write_jsonl)
        by_kw = {r["canonical_query"]: r for r in records.load_current(str(tmp_path))}
        fuel = by_kw["fuel counter"]
        assert fuel["demand"]["community_metric"] is None
        assert fuel["verdict_heuristic"] == "WATCH"  # the supply verdict, not the one 53,314 hits bought
        assert "community_note" not in fuel
        assert "corroboration_count" not in fuel
        assert [p["mechanism"] for p in fuel["provenance"]] == ["supply-mapping"]
        assert by_kw["phrase"]["demand"]["community_metric"]["mentions"] == 80
        assert by_kw["phrase"]["verdict_heuristic"] == "CANDIDATE"

    def test_loose_verdict_without_a_base_record_becomes_unverified(self):
        cm = {"source": "stackexchange", "mentions": 74, "match": None}
        row = {**make_record("canning guide", community=cm), "community_note": "community-corroborated"}
        assert records.drop_loose_counts([row], {})[0]["verdict_heuristic"] == "CANDIDATE*"

    @pytest.mark.parametrize(("fill", "asked_for"), [(0, ["new"]), (1, ["new", "fuel counter"])])
    def test_enrich_fill_recounts_the_backlog_after_the_slice(
        self, tmp_path, write_jsonl, monkeypatch, fill, asked_for
    ):
        inp, out = self._loose_board(tmp_path, write_jsonl)
        rows = read_jsonl(inp)
        write_jsonl(tmp_path / "output" / "records.jsonl", [*rows, make_record("new", industry="unmapped")])
        asked = []

        def fake(rec, *_args):
            asked.append(rec["canonical_query"])
            return {"source": "hackernews", "match": "phrase", "mentions": 3, "query": "q"}

        monkeypatch.setattr(enrich, "fetch_for", fake)
        monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
        enrich.run(inp=str(inp), out=str(out), sleep=0, only={("unmapped", "new")}, fill=fill)
        assert asked == asked_for  # the exact-phrase count on "phrase" is kept, never re-asked

    def test_enrich_preserves_prior_rows_and_adds_timestamp_and_provenance(self, tmp_path, write_jsonl, monkeypatch):
        earlier = {"source": "stackexchange", "match": "phrase", "mentions": 40}
        inp = write_jsonl(
            tmp_path / "records.jsonl",
            [
                make_record("thin one", industry="unmapped", gap="thin", comp="high"),
                make_record("absent one", industry="unmapped", gap="absent-in-store", comp="low"),
            ],
        )
        out = write_jsonl(
            tmp_path / "enriched.jsonl",
            [make_record("thin one", industry="unmapped", gap="thin", comp="high", community=earlier)],
        )
        monkeypatch.setattr(enrich, "fetch_for", lambda *a: {"source": "hackernews", "mentions": 65, "query": "x"})
        monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
        enrich.run(inp=inp, out=str(out), max_n=1, sleep=0)
        by_kw = {r["canonical_query"]: r for r in read_jsonl(out)}
        assert by_kw["thin one"]["demand"]["community_metric"] == earlier
        cm = by_kw["absent one"]["demand"]["community_metric"]
        assert cm["corroboration_score"] == pytest.approx(0.71, abs=0.01)
        assert cm["collected_at"].endswith("Z")
        assert by_kw["absent one"]["provenance"][-1]["mechanism"] == "community-sizing"
        assert by_kw["absent one"]["provenance"][-1]["collected_at"] == cm["collected_at"]

    def test_fr7_load_current_merges_mobileaction_labels_and_backfills_recheck_by(self, tmp_path, write_jsonl):
        (tmp_path / "labels").mkdir()
        (tmp_path / "labels" / "mobileaction-labels.json").write_text(
            json.dumps({"labels": [{"keyword": "Mood Tracker", "volume": 48}]}),
            encoding="utf-8",
        )
        write_jsonl(
            tmp_path / "output" / "records.jsonl",
            [{**make_record("mood tracker"), "captured_at": "2026-12-01T00:00:00Z"}],
        )
        loaded = records.load_current(str(tmp_path))
        assert loaded[0]["demand"]["app_store_volume"] == 48
        assert loaded[0]["recheck_by"] == "2026-12-31"

    def test_load_current_tightens_recheck_by_for_resented_leader(self, tmp_path, write_jsonl):
        (tmp_path / "output").mkdir(exist_ok=True)
        (tmp_path / "output" / "resented.json").write_text(
            json.dumps({"quizlet": {"app": "Quizlet", "resented": True, "resent_frac": 0.5}}),
            encoding="utf-8",
        )
        write_jsonl(
            tmp_path / "output" / "records.jsonl",
            [
                {
                    **make_record(
                        "flashcards",
                        gap="served",
                        market=100000,
                        leader_rating=4.7,
                        disruption=False,
                        solutions=[{"app": "Quizlet", "rating_count": 100000, "rating": 4.7}],
                    ),
                    "captured_at": "2026-12-01T00:00:00Z",
                    "recheck_by": "2027-01-15",
                },
                {
                    **make_record(
                        "already tighter",
                        gap="stale",
                        market=100000,
                        leader_rating=4.7,
                        disruption=False,
                        solutions=[{"app": "Quizlet", "rating_count": 100000, "rating": 4.7}],
                    ),
                    "captured_at": "2026-12-01T00:00:00Z",
                    "recheck_by": "2026-12-15",
                },
                {
                    **make_record(
                        "not resented",
                        gap="served",
                        market=100000,
                        leader_rating=4.7,
                        disruption=False,
                        solutions=[{"app": "CalmApp", "rating_count": 100000, "rating": 4.7}],
                    ),
                    "captured_at": "2026-12-01T00:00:00Z",
                    "recheck_by": "2027-01-15",
                },
            ],
        )
        by_kw = {r["canonical_query"]: r for r in records.load_current(str(tmp_path))}
        assert by_kw["flashcards"]["recheck_by"] == "2026-12-22"
        assert by_kw["already tighter"]["recheck_by"] == "2026-12-15"
        assert by_kw["not resented"]["recheck_by"] == "2027-01-15"

    def test_overlay_newer_base_recomputes_community_verdict_without_community_note(self, tmp_path, write_jsonl):
        base = write_jsonl(
            tmp_path / "records.jsonl",
            [
                {
                    **make_record(
                        "zero mentions", industry="gaming-companions", channel="community", verdict="CANDIDATE*"
                    ),
                    "captured_at": "2026-12-26T04:00:00Z",
                    "recheck_by": "2027-01-25",
                },
                {
                    **make_record(
                        "strong mentions", industry="gaming-companions", channel="community", verdict="CANDIDATE*"
                    ),
                    "captured_at": "2026-12-26T04:00:00Z",
                    "recheck_by": "2027-01-25",
                },
                {
                    **make_record(
                        "fallback note", industry="gaming-companions", channel="community", verdict="CANDIDATE*"
                    ),
                    "captured_at": "2026-12-26T04:00:00Z",
                    "recheck_by": "2027-01-25",
                },
            ],
        )
        enriched = write_jsonl(
            tmp_path / "records.enriched.jsonl",
            [
                {
                    **make_record(
                        "zero mentions",
                        industry="gaming-companions",
                        channel="community",
                        verdict="WATCH",
                        community={"source": "hackernews", "mentions": 0},
                    ),
                    "captured_at": "2026-07-01T00:00:00Z",
                },
                {
                    **make_record(
                        "strong mentions",
                        industry="gaming-companions",
                        channel="community",
                        verdict="WATCH",
                        community={"source": "hackernews", "mentions": 1307},
                    ),
                    "captured_at": "2026-07-01T00:00:00Z",
                },
                {
                    **make_record(
                        "fallback note",
                        industry="gaming-companions",
                        channel="community",
                        verdict="WATCH",
                        community={"source": "hackernews", "mentions": None},
                    ),
                    "captured_at": "2026-07-01T00:00:00Z",
                    "community_note": "community-weak",
                    "corroboration_count": 2,
                },
            ],
        )
        merged = {r["canonical_query"]: r for r in records.merge(base, enriched)}
        assert merged["zero mentions"]["verdict_heuristic"] == "REJECT"
        assert merged["zero mentions"]["community_note"] == "community-too-thin"
        assert merged["zero mentions"]["corroboration_count"] == 2
        assert merged["strong mentions"]["verdict_heuristic"] == "CANDIDATE"
        assert merged["strong mentions"]["community_note"] == "community-corroborated"
        assert merged["strong mentions"]["corroboration_count"] == 2
        assert merged["fallback note"]["verdict_heuristic"] == "WATCH"
        assert merged["fallback note"]["community_note"] == "community-weak"


# ───────────────────────── FR-2 & FR-3: promotion_queue & promote ─────────────────────────


class TestPromotionQueueAndPromote:
    def _fixture_dir(self, tmp_path, write_jsonl):
        live = "2027-02-01"
        recs = [
            {
                **make_record(
                    "quizlet alt one",
                    industry="student-education",
                    market=100000,
                    leader_rating=4.7,
                    solutions=[{"app": "Quizlet", "rating_count": 100000}],
                ),
                "recheck_by": live,
                "first_seen": "2026-12-20",
            },
            {
                **make_record(
                    "quizlet alt two",
                    industry="productivity-work",
                    market=120000,
                    leader_rating=4.7,
                    solutions=[{"app": "Quizlet", "rating_count": 120000}],
                ),
                "recheck_by": live,
                "first_seen": "2026-12-21",
            },
            {
                **make_record(
                    "low vol disrupt",
                    industry="pets",
                    channel="app-store",
                    market=50000,
                    solutions=[{"app": "LowVolApp", "rating_count": 50000}],
                ),
                "recheck_by": live,
            },
            {
                **make_record(
                    "speedrun timer",
                    industry="gaming-companions",
                    channel="community",
                    community={"source": "hackernews", "mentions": 450},
                ),
                "community_note": "community-corroborated",
                "corroboration_count": 2,
                "recheck_by": live,
                "first_seen": "2026-12-22",
            },
            {
                **make_record(
                    "dated gap",
                    industry="gaming-companions",
                    channel="community",
                    community={"source": "stackexchange", "mentions": 40, "collected_at": "2026-12-24T10:00:00Z"},
                ),
                "community_note": "community-corroborated",
                "corroboration_count": 2,
                "recheck_by": live,
                "provenance": [
                    {"mechanism": "community-sizing", "source": "stackexchange", "collected_at": "2026-12-24T10:00:00Z"}
                ],
            },
            {
                **make_record(
                    "expired idea",
                    industry="gaming-companions",
                    channel="community",
                    community={"source": "hackernews", "mentions": 999},
                ),
                "community_note": "community-corroborated",
                "corroboration_count": 2,
                "recheck_by": "2026-12-01",
            },
            {
                **make_record("thin reject", verdict="REJECT", channel="community"),
                "community_note": "community-too-thin",
                "corroboration_count": 2,
                "recheck_by": live,
            },
        ]
        write_jsonl(tmp_path / "output" / "records.jsonl", recs)
        (tmp_path / "labels").mkdir()
        (tmp_path / "labels" / "mobileaction-labels.json").write_text(
            json.dumps(
                {
                    "labels": [
                        {"keyword": "quizlet alt one", "volume": 45},
                        {"keyword": "low vol disrupt", "volume": 5},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (tmp_path / "output" / "resented.json").write_text(
            json.dumps(
                {
                    "quizlet": {
                        "app": "Quizlet",
                        "resented": True,
                        "resent_frac": 0.46,
                        "cat_hits": {"pricing": 8, "ads": 4},
                        "gripes": [{"r": 1, "t": "Paywall", "b": "Too expensive"}],
                    },
                    "lowvolapp": {"app": "LowVolApp", "resented": True, "resent_frac": 0.80, "cat_hits": {"ads": 5}},
                }
            ),
            encoding="utf-8",
        )
        return tmp_path

    def test_queue_dedupes_leaders_filters_expired_and_low_volume(self, tmp_path, write_jsonl):
        here = self._fixture_dir(tmp_path, write_jsonl)
        entries = pq.main(today=TODAY, here=str(here))
        targets = [e["target"] for e in entries]
        assert targets.count("Quizlet") == 1
        assert "LowVolApp" not in targets
        assert "expired idea" not in targets
        assert "thin reject" not in targets
        q_entry = next(e for e in entries if e["target"] == "Quizlet")
        assert len(q_entry["keywords"]) == 2
        assert q_entry["volumeStatus"] == "verified"
        md = (here / "output" / "promotion-queue.md").read_text(encoding="utf-8")
        assert "Excluded (expired past `recheck_by`):** 1" in md
        assert "promote.py --target Quizlet" in md

    def test_queue_allows_star_disruption_without_resented_scan_and_quotes_targets(self):
        live = "2027-02-01"
        recs = [
            {
                **make_record(
                    "budget tool",
                    industry="finance-money",
                    channel="app-store",
                    market=20000,
                    leader_rating=3.2,
                    disruption=True,
                    solutions=[{"app": "Budget $(printf UNINTENDED)", "rating": 3.2, "rating_count": 20000}],
                ),
                "recheck_by": live,
            },
            {
                **make_record(
                    "pipe tool",
                    industry="finance-money",
                    channel="app-store",
                    market=15000,
                    leader_rating=3.8,
                    disruption=True,
                    solutions=[{"app": "Pipe | `id` App", "rating": 3.8, "rating_count": 15000}],
                ),
                "recheck_by": live,
            },
        ]
        entries, excluded = pq.build_queue(recs, {}, {}, today=TODAY)
        assert excluded == 0
        by_target = {e["target"]: e for e in entries}
        star_entry = by_target["Budget $(printf UNINTENDED)"]
        assert star_entry["kind"] == "disrupt"
        assert star_entry["resentFrac"] == 0.0
        assert star_entry["rankScore"] == pytest.approx(0.7, abs=0.001)
        assert star_entry["cats"] == []
        assert star_entry["gripes"] == []
        md = pq.render_markdown(entries, TODAY, excluded)
        assert "`promote.py --target 'Budget $(printf UNINTENDED)'`" in md
        assert "`python3 pocs/demand-radar/promote.py --target 'Budget $(printf UNINTENDED)'`" in md
        assert "``promote.py --target 'Pipe \\| `id` App'``" in md
        assert "``python3 pocs/demand-radar/promote.py --target 'Pipe | `id` App'``" in md

    def test_queue_ignores_non_qualifying_resented_data_and_takes_max_score(self):
        live = "2027-02-01"
        recs = [
            {
                **make_record(
                    "aquarium planner",
                    industry="pets",
                    channel="app-store",
                    market=20000,
                    leader_rating=4.17,
                    disruption=True,
                    solutions=[{"app": "Aquarium Planner", "rating": 4.17, "rating_count": 20000}],
                ),
                "recheck_by": live,
            },
            {
                **make_record(
                    "both qualify star higher",
                    industry="pets",
                    channel="app-store",
                    market=30000,
                    leader_rating=3.0,
                    disruption=True,
                    solutions=[{"app": "BothStarHigh", "rating": 3.0, "rating_count": 30000}],
                ),
                "recheck_by": live,
            },
            {
                **make_record(
                    "both qualify resent higher",
                    industry="pets",
                    channel="app-store",
                    market=30000,
                    leader_rating=4.1,
                    disruption=True,
                    solutions=[{"app": "BothResentHigh", "rating": 4.1, "rating_count": 30000}],
                ),
                "recheck_by": live,
            },
        ]
        resented = {
            "aquarium planner": {
                "app": "Aquarium Planner",
                "resented": False,
                "resent_frac": 0.23,
                "cat_hits": {"pricing": 5},
                "gripes": [{"r": 1, "t": "Old", "b": "Not resent"}],
            },
            "bothstarhigh": {
                "app": "BothStarHigh",
                "resented": True,
                "resent_frac": 0.45,
                "cat_hits": {"ads": 5},
                "gripes": [],
            },
            "bothresenthigh": {
                "app": "BothResentHigh",
                "resented": True,
                "resent_frac": 0.65,
                "cat_hits": {"pricing": 8},
                "gripes": [],
            },
        }
        entries, _ = pq.build_queue(recs, {}, resented, today=TODAY)
        by_target = {e["target"]: e for e in entries}
        aq = by_target["Aquarium Planner"]
        assert aq["resentFrac"] == pytest.approx(0.0)
        assert aq["cats"] == []
        assert aq["gripes"] == []
        assert aq["rankScore"] == pytest.approx(0.215, abs=0.001)
        assert by_target["BothStarHigh"]["rankScore"] == pytest.approx(0.8, abs=0.001)
        assert by_target["BothResentHigh"]["rankScore"] == pytest.approx(0.65, abs=0.001)

    def test_promote_collapses_multiline_gripe_text(self, tmp_path, write_jsonl):
        here = self._fixture_dir(tmp_path, write_jsonl)
        resented_path = here / "output" / "resented.json"
        data = json.loads(resented_path.read_text(encoding="utf-8"))
        data["quizlet"]["gripes"] = [{"r": 1, "t": "Line1\nLine2\tPaywall", "b": "Too\n\nexpensive\r\nnow"}]
        resented_path.write_text(json.dumps(data), encoding="utf-8")
        ideas_dir = tmp_path / "ideas"
        promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY)
        text = (ideas_dir / "quizlet" / "market-research.md").read_text(encoding="utf-8")
        assert "- (1★) **Line1 Line2 Paywall** — Too expensive now" in text

    def test_promote_disrupt_aggregates_all_keywords_and_uses_deep_dive(self, tmp_path, write_jsonl):
        here = self._fixture_dir(tmp_path, write_jsonl)
        (here / "output" / "deepdive").mkdir()
        (here / "output" / "deepdive" / "quizlet.md").write_text("# Quizlet dive\nPricing pain.", encoding="utf-8")
        ideas_dir = tmp_path / "ideas"
        out = promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY)
        text = (ideas_dir / "quizlet" / "market-research.md").read_text(encoding="utf-8")
        assert out.endswith("ideas/quizlet/market-research.md")
        assert "artifact: market-research\nstatus: draft" in text
        assert "## How it's solved today" in text
        assert "## The gap" in text
        assert "## Market signal" in text
        assert "quizlet alt one" in text and "quizlet alt two" in text
        assert "Quizlet dive" in text
        assert "collected: unknown (pre-timestamp snapshot)" in text

    def test_promote_community_gap_without_deep_dive_preserves_timestamp(self, tmp_path, write_jsonl):
        here = self._fixture_dir(tmp_path, write_jsonl)
        ideas_dir = tmp_path / "ideas"
        promote.run(keyword="dated gap", here=str(here), ideas_dir=str(ideas_dir), today=TODAY)
        text = (ideas_dir / "dated-gap" / "market-research.md").read_text(encoding="utf-8")
        assert "status: draft" in text
        assert "collected: 2026-12-24T10:00:00Z" in text

    def test_promote_rejects_bad_slug_traversal_and_overwrite(self, tmp_path, write_jsonl):
        here = self._fixture_dir(tmp_path, write_jsonl)
        ideas_dir = tmp_path / "ideas"
        for bad in ("../evil", "UPPER", "a" * 49, "bad_slug", ""):
            with pytest.raises(errors.StageError, match="Invalid slug"):
                promote.validate_slug(bad)
        existing = ideas_dir / "speedrun-timer"
        existing.mkdir(parents=True)
        with pytest.raises(errors.StageError, match="Refusing to overwrite"):
            promote.run(target="speedrun timer", here=str(here), ideas_dir=str(ideas_dir), today=TODAY)
        with pytest.raises(errors.StageError, match="not in the active"):
            promote.run(target="expired idea", here=str(here), ideas_dir=str(ideas_dir), today=TODAY)
        with pytest.raises(errors.StageError, match="Either --target or --keyword"):
            promote.run(here=str(here), ideas_dir=str(ideas_dir), today=TODAY)


# ───────────────────────── DemandRadar v2: oss_signals.py ─────────────────────────


class TestOssSignals:
    def test_collects_issues_and_stale_repos(self, tmp_path, http, sleeps):
        http.add(
            "api.github.com/search/issues",
            {
                "items": [
                    {
                        "id": 101,
                        "title": "Add backup encryption",
                        "repository_url": "https://api.github.com/repos/org/tool",
                        "html_url": "https://github.com/org/tool/issues/101",
                        "reactions": {"+1": 42},
                        "comments": 7,
                    }
                ]
            },
        )
        http.add(
            "api.github.com/search/repositories",
            {
                "items": [
                    {
                        "full_name": "org/stale-giant",
                        "language": "Python",
                        "stargazers_count": 5000,
                        "open_issues_count": 120,
                        "html_url": "https://github.com/org/stale-giant",
                    }
                ]
            },
        )
        jsonl = tmp_path / "oss.jsonl"
        md = tmp_path / "oss.md"
        res = oss_signals.run(
            topics=("backup",),
            per_topic=2,
            out_jsonl=str(jsonl),
            out_md=str(md),
            today=TODAY,
            token="tok",
            rate=600,
        )
        assert len(res) == 2
        assert {r["discovery_channel"] for r in res} == {"oss-ecosystem"}
        assert res[0]["verdict_heuristic"] == "CANDIDATE"
        assert res[1]["verdict_heuristic"] == "DISRUPT"
        assert len(read_jsonl(jsonl)) == 2
        assert "org/stale-giant alternative" in md.read_text(encoding="utf-8")

    def test_oss_issue_preserves_zero_plus_one_reactions(self):
        zero_up = oss_signals._issue_to_record(
            "backup",
            {
                "id": 202,
                "title": "Controversial change",
                "repository_url": "https://api.github.com/repos/org/tool",
                "html_url": "https://github.com/org/tool/issues/202",
                "reactions": {"total_count": 42, "+1": 0, "-1": 42},
                "comments": 3,
            },
            "2026-12-26T00:00:00Z",
        )
        assert zero_up["demand"]["community_metric"]["mentions"] == 0
        assert zero_up["supply"]["market_size"] == 0
        assert zero_up["verdict_heuristic"] == "WATCH"

        missing_plus_one = oss_signals._issue_to_record(
            "backup",
            {
                "id": 203,
                "title": "Legacy payload",
                "repository_url": "https://api.github.com/repos/org/tool",
                "html_url": "https://github.com/org/tool/issues/203",
                "reactions": {"total_count": 30},
            },
            "2026-12-26T00:00:00Z",
        )
        assert missing_plus_one["demand"]["community_metric"]["mentions"] == 30
        assert missing_plus_one["verdict_heuristic"] == "CANDIDATE"

    def test_dashboard_template_surfaces_expired_and_recheck_by(self):
        with open(f"{extract.HERE}/dashboard.tmpl.html", encoding="utf-8") as f:
            tmpl = f.read()
        assert "x.expired" in tmpl
        assert "x.recheckBy" in tmpl
        assert "⌛ expired" in tmpl
        assert "<span>Recheck by</span>" in tmpl
        assert "excluded from promotion queue" in tmpl

    def test_throttles_immediately_on_403_or_429(self, tmp_path, http):
        http.add("api.github.com/search/issues", _http_err(429))
        with pytest.raises(errors.ThrottleError, match="429"):
            oss_signals.run(
                topics=("sync", "backup"),
                out_jsonl=str(tmp_path / "o.jsonl"),
                out_md=str(tmp_path / "o.md"),
                today=TODAY,
                rate=600,
            )
        assert len(http.calls) == 1

    def test_dedupes_overlapping_topic_issues_and_caps_unauthenticated_rate(self, tmp_path, http, monkeypatch):
        monkeypatch.setattr(oss_signals, "_next_at", [0.0])
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        shared_issue = {
            "id": 999,
            "title": "Shared enhancement",
            "repository_url": "https://api.github.com/repos/org/tool",
            "html_url": "https://github.com/org/tool/issues/999",
            "reactions": {"+1": 40},
            "comments": 2,
        }
        url_only_issue = {
            "title": "URL keyed enhancement",
            "repository_url": "https://api.github.com/repos/org/tool",
            "html_url": "https://github.com/org/tool/issues/1000",
            "reactions": {"+1": 15},
            "comments": 1,
        }
        http.add("q=sync", {"items": [shared_issue, url_only_issue]})
        http.add("q=backup", {"items": [shared_issue, url_only_issue]})
        http.add("api.github.com/search/repositories", {"items": []})
        monkeypatch.setattr(oss_signals.time, "sleep", lambda *_: None)
        res = oss_signals.run(
            topics=("sync", "backup"),
            per_topic=5,
            out_jsonl=str(tmp_path / "o.jsonl"),
            out_md=str(tmp_path / "o.md"),
            today=TODAY,
            token=None,
            rate=15.0,
        )
        assert len(res) == 2
        assert oss_signals._min_interval[0] == pytest.approx(60.0 / 9.0)

    def test_pipeline_include_oss_opt_in(self, monkeypatch, argv):
        calls = []
        monkeypatch.setattr(pipeline.select_priority, "run", lambda **k: calls.append("select"))
        monkeypatch.setattr(pipeline.extract, "run", lambda **k: calls.append("extract"))
        monkeypatch.setattr(pipeline.enrich_community, "run", lambda **k: calls.append("enrich"))
        monkeypatch.setattr(pipeline.oss_signals, "run", lambda **k: calls.append("oss"))
        monkeypatch.setattr(pipeline.export_dashboard, "main", lambda: calls.append("export"))
        monkeypatch.setattr(pipeline.rank_starter_list, "main", lambda: calls.append("rank"))
        monkeypatch.setattr(pipeline.promotion_queue, "main", lambda: calls.append("queue"))
        monkeypatch.setattr(pipeline, "build_dashboard", lambda: calls.append("build"))
        argv("--include-oss")
        pipeline.main()
        assert "oss" in calls


# ───────────────────────── Incubator hub: build_hub.py ─────────────────────────


class TestBuildHub:
    def test_builds_hub_and_escapes_html(self, tmp_path):
        ideas = tmp_path / "ideas"
        (ideas / "_TEMPLATE").mkdir(parents=True)
        (ideas / "_TEMPLATE" / "brief.md").write_text("---\nstatus: draft\n---\n# Template", encoding="utf-8")
        (ideas / "alpha-app").mkdir(parents=True)
        (ideas / "alpha-app" / "brief.md").write_text(
            "---\nartifact: brief\nstatus: final\n---\n\n"
            "# Decision Brief — Alpha <script>alert(1)</script>\n\n"
            "- **Status:** `ready-for-decision`\n"
            "- **Source Discussion:** https://github.com/combsmith/incubator/discussions/10\n"
            "- **Last updated:** 2026-12-20\n",
            encoding="utf-8",
        )
        (ideas / "beta-tool").mkdir(parents=True)
        (ideas / "beta-tool" / "brief.md").write_text(
            "---\nartifact: brief\nstatus: final\n---\n\n"
            "# Decision Brief — Beta\n\n"
            "- **Status:** `graduated`\n"
            "- **Graduated repo:** https://github.com/combsmith/beta\n",
            encoding="utf-8",
        )
        (ideas / "gamma-old").mkdir(parents=True)
        (ideas / "gamma-old" / "brief.md").write_text(
            "---\nartifact: brief\nstatus: draft\n---\n\n# Decision Brief — Gamma\n\n- **Status:** `parked`\n",
            encoding="utf-8",
        )
        data = tmp_path / "dashboard-data.json"
        data.write_text(json.dumps([{"kw": "a"}, {"kw": "b"}]), encoding="utf-8")
        queue = tmp_path / "promotion-queue.md"
        queue.write_text("---\nentries: 5\n---\n", encoding="utf-8")
        out = tmp_path / "_site" / "index.html"

        build_hub.build(str(ideas), str(data), str(queue), str(out))
        html_text = out.read_text(encoding="utf-8")
        assert "<script>alert(1)</script>" not in html_text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
        assert "Template" not in html_text
        assert 'href="demand-radar/"' in html_text
        assert "https://www.googletagmanager.com/gtag/js?id=G-RKM2V4WQ9D" in html_text
        assert "gtag('config', 'G-RKM2V4WQ9D');" in html_text
        assert "send_page_view" not in html_text
        assert "https://github.com/combsmith/beta" in html_text
        assert "https://github.com/combsmith/incubator/tree/main/ideas/alpha-app" in html_text
        assert "http://" not in html_text
        assert '>2</span><span class="lbl">Scored Opportunities</span>' in html_text
        assert '>5</span><span class="lbl">Promotion Queue</span>' in html_text
        assert '>1</span><span class="lbl">Complete / Active Packages</span>' in html_text
        assert '>1</span><span class="lbl">Graduated</span>' in html_text
        assert '>1</span><span class="lbl">Parked</span>' in html_text

    def test_bullet_value_does_not_cross_newlines_and_url_re_excludes_markdown_delims(self):
        text = (
            "# Title\n"
            "- **Source Discussion:**   \n"
            "- **Last updated:** 2026-12-20\n"
            "- **Graduated repo:** [beta](https://github.com/combsmith/beta).\n"
        )
        assert build_hub._bullet_value(text, "Source Discussion:") == ""
        assert build_hub._bullet_value(text, "Last updated:") == "2026-12-20"
        assert (
            build_hub._first_https(build_hub._bullet_value(text, "Graduated repo"))
            == "https://github.com/combsmith/beta"
        )
        assert build_hub._first_https("See [link](https://example.com/a)") == "https://example.com/a"
        assert build_hub._first_https("Arr [https://example.com/b]") == "https://example.com/b"
