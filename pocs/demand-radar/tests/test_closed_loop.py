"""Tests for closed-loop package scaffolding (promote.py --full-package) and hub lifecycle funnel (build_hub.py)."""

import builtins
import errno
import json
import os
import re
import shutil
import subprocess
import time
from datetime import date

import pytest
from helpers import make_record

import build_hub
import errors
import promote

TODAY = date(2026, 12, 26)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
GATE_SCRIPT = os.path.join(REPO_ROOT, "scripts", "incubation-gate.sh")
EXPECTED_FILES = {"brainstorm.md", "market-research.md", "brief.md", "prd.md", "ost.md"}
PLACEHOLDER_RE = re.compile(r"TODO — needs discovery|TODO: needs discovery|</?[A-Za-z][^<>\n]*>?")
NO_SCHEME = "http" + "://"
NO_MARKER = "NO" + "SONAR"


def _fixture_dir(tmp_path, write_jsonl):
    live = "2027-02-01"
    recs = [
        {
            **make_record(
                "quizlet alt one",
                industry="education",
                channel="app-store",
                market=50000,
                leader_rating=3.9,
                disruption=True,
                solutions=[{"app": "Quizlet", "rating": 3.9, "rating_count": 50000}],
                community={"source": "hackernews", "mentions": 450},
            ),
            "recheck_by": live,
            "provenance": [{"mechanism": "app-store", "source": "itunes", "collected_at": "2026-12-20T00:00:00Z"}],
        },
        {
            **make_record(
                "quizlet alt two",
                industry="education",
                channel="app-store",
                market=50000,
                leader_rating=3.9,
                disruption=True,
                solutions=[{"app": "Quizlet", "rating": 3.9, "rating_count": 50000}],
                community={"source": "reddit", "mentions": 15, "collected_at": "2026-12-22T09:30:00Z"},
            ),
            "recheck_by": live,
            "provenance": [
                {"mechanism": "community-sizing", "source": "reddit", "collected_at": "2026-12-22T09:30:00Z"}
            ],
        },
        {
            **make_record(
                "dated gap",
                industry="productivity",
                channel="oss-ecosystem",
                verdict="CANDIDATE",
                gap="absent-in-store",
                community={"source": "hackernews", "mentions": 600, "collected_at": "2026-12-24T10:00:00Z"},
            ),
            "community_note": "community-corroborated",
            "corroboration_count": 2,
            "recheck_by": live,
            "provenance": [
                {"mechanism": "community-sizing", "source": "hackernews", "collected_at": "2026-12-24T10:00:00Z"}
            ],
        },
    ]
    write_jsonl(tmp_path / "output" / "records.jsonl", recs)
    (tmp_path / "labels").mkdir(parents=True, exist_ok=True)
    (tmp_path / "labels" / "mobileaction-labels.json").write_text(
        json.dumps(
            {
                "labels": [
                    {"keyword": "quizlet alt one", "volume": 42},
                    {"keyword": "quizlet alt two", "volume": 18},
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
                    "gripes": [
                        {"r": 1, "t": "Paywall\nshock", "b": "Costs $50m a year and hurts 80% of users"},
                        {"r": 2, "t": "Ad spam", "b": 'Popup says "upgrade [now]" every session'},
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    return tmp_path


def _flip_to_final(pkg_dir):
    for name in EXPECTED_FILES:
        p = pkg_dir / name
        text = p.read_text(encoding="utf-8")
        assert "status: draft" in text
        p.write_text(text.replace("status: draft", "status: final", 1), encoding="utf-8")


def _run_gate(pkg_dir):
    assert shutil.which("jq") is not None, "jq is required to run scripts/incubation-gate.sh"
    res = subprocess.run(
        ["bash", GATE_SCRIPT, str(pkg_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"incubation-gate failed:\n{res.stdout}\n{res.stderr}"
    assert "4/4 — COMPLETE" in res.stdout
    for artifact in ("brainstorm.md", "market-research.md", "brief.md", "prd.md"):
        assert f"- [x] `{artifact}`" in res.stdout
    return res


class TestPromoteFullPackage:
    def test_default_writes_only_market_research(self, tmp_path, write_jsonl):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        ideas_dir = tmp_path / "ideas"
        out = promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY)
        pkg_dir = ideas_dir / "quizlet"
        assert out == os.path.realpath(str(pkg_dir / "market-research.md"))
        assert {p.name for p in pkg_dir.iterdir()} == {"market-research.md"}

    def test_full_package_disrupt_writes_five_gate_ready_drafts(self, tmp_path, write_jsonl):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        deep_dir = here / "output" / "deepdive"
        deep_dir.mkdir(parents=True)
        (deep_dir / "quizlet.md").write_text(
            "# Quizlet dive\nAnalysts estimate a $200M market with 65% of users annoyed by paywalls.",
            encoding="utf-8",
        )
        ideas_dir = tmp_path / "ideas"
        out = promote.run(
            target="Quizlet",
            here=str(here),
            ideas_dir=str(ideas_dir),
            today=TODAY,
            full_package=True,
        )
        pkg_dir = ideas_dir / "quizlet"
        assert out == os.path.realpath(str(pkg_dir / "market-research.md"))
        assert {p.name for p in pkg_dir.iterdir()} == EXPECTED_FILES

        for name in EXPECTED_FILES:
            text = (pkg_dir / name).read_text(encoding="utf-8")
            assert "status: draft" in text, f"{name} missing status: draft"
            assert PLACEHOLDER_RE.search(text) is None, f"placeholder in {name}: {PLACEHOLDER_RE.search(text)}"
            assert NO_SCHEME not in text, f"cleartext URL in {name}"
            assert NO_MARKER not in text

        mr = (pkg_dir / "market-research.md").read_text(encoding="utf-8")
        assert "Paywall shock" in mr
        assert "Quizlet dive" in mr
        assert "collected: unknown (pre-timestamp snapshot)" in mr
        assert "collected: 2026-12-22T09:30:00Z" in mr
        assert "quizlet alt one" in mr and "quizlet alt two" in mr

        ost = (pkg_dir / "ost.md").read_text(encoding="utf-8")
        assert "```mermaid" in ost
        assert "flowchart TD" in ost

        prd = (pkg_dir / "prd.md").read_text(encoding="utf-8")
        fr_ids = re.findall(r"\|\s*FR-(\d+)\s*\|", prd)
        assert len(fr_ids) >= 3
        lower_prd = prd.lower()
        assert "| must |" in lower_prd
        assert "| should |" in lower_prd
        assert "| could |" in lower_prd
        assert "## Success Metrics" in prd
        assert re.search(r"\d+%", prd) is not None
        assert "Non-Goals" in prd

        gated = tmp_path / "gated" / "quizlet"
        shutil.copytree(pkg_dir, gated)
        _flip_to_final(gated)
        res = _run_gate(gated)
        assert res.returncode == 0, f"incubation-gate failed:\n{res.stdout}\n{res.stderr}"
        assert "COMPLETE" in res.stdout

    def test_full_package_community_gap_passes_gate_after_status_flip(self, tmp_path, write_jsonl):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        ideas_dir = tmp_path / "ideas"
        promote.run(
            keyword="dated gap",
            here=str(here),
            ideas_dir=str(ideas_dir),
            today=TODAY,
            full_package=True,
        )
        pkg_dir = ideas_dir / "dated-gap"
        assert {p.name for p in pkg_dir.iterdir()} == EXPECTED_FILES
        mr = (pkg_dir / "market-research.md").read_text(encoding="utf-8")
        assert "collected: 2026-12-24T10:00:00Z" in mr
        for name in EXPECTED_FILES:
            text = (pkg_dir / name).read_text(encoding="utf-8")
            assert PLACEHOLDER_RE.search(text) is None, f"placeholder in {name}"
            assert "status: draft" in text

        gated = tmp_path / "gated" / "dated-gap"
        shutil.copytree(pkg_dir, gated)
        _flip_to_final(gated)
        res = _run_gate(gated)
        assert res.returncode == 0, f"incubation-gate failed:\n{res.stdout}\n{res.stderr}"
        assert "COMPLETE" in res.stdout

    def test_full_package_cli_flag(self, monkeypatch, argv):
        captured = {}

        def fake_run(**kwargs):
            captured.update(kwargs)
            return "ok"

        monkeypatch.setattr(promote, "run", fake_run)
        argv("--target", "Quizlet", "--slug", "quizlet-wedge", "--full-package")
        promote.main()
        assert captured == {
            "target": "Quizlet",
            "keyword": None,
            "slug_override": "quizlet-wedge",
            "full_package": True,
        }

    def test_full_package_safety_guards(self, tmp_path, write_jsonl):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        ideas_dir = tmp_path / "ideas"
        (ideas_dir / "quizlet").mkdir(parents=True)
        with pytest.raises(errors.StageError, match="Refusing to overwrite"):
            promote.run(
                target="Quizlet",
                here=str(here),
                ideas_dir=str(ideas_dir),
                today=TODAY,
                full_package=True,
            )
        with pytest.raises(errors.StageError, match="Invalid slug"):
            promote.run(
                target="Quizlet",
                slug_override="../escape",
                here=str(here),
                ideas_dir=str(ideas_dir),
                today=TODAY,
                full_package=True,
            )

    def test_full_package_cleans_up_dest_dir_on_write_or_render_failure(self, tmp_path, write_jsonl, monkeypatch):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        ideas_dir = tmp_path / "ideas"
        dest_dir = ideas_dir / "quizlet"

        def fail_render(*_args, **_kwargs):
            raise RuntimeError("render boom")

        monkeypatch.setattr(promote, "_render_package_files", fail_render)
        with pytest.raises(RuntimeError, match="render boom"):
            promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
        assert not dest_dir.exists()

        monkeypatch.undo()
        real_open = builtins.open
        writes = 0
        staging_prefix = os.path.join(os.path.realpath(str(ideas_dir)), ".quizlet.staging-")

        def fail_second_write(path, mode="r", *args, **kwargs):
            nonlocal writes
            if "w" in mode and str(path).startswith(staging_prefix):
                writes += 1
                if writes == 2:
                    raise OSError("disk full")
            return real_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", fail_second_write)
        with pytest.raises(OSError, match="disk full"):
            promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
        assert not dest_dir.exists()
        assert list(ideas_dir.glob(".quizlet.staging-*")) == []

    def test_full_package_atomic_publish_refuses_existing_dest_without_clobbering(
        self, tmp_path, write_jsonl, monkeypatch
    ):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        ideas_dir = tmp_path / "ideas"
        dest_dir = ideas_dir / "quizlet"
        real_open = builtins.open
        staging_prefix = os.path.join(os.path.realpath(str(ideas_dir)), ".quizlet.staging-")
        sentinel = dest_dir / "keep.txt"
        created = False

        def race_create_dest(path, mode="r", *args, **kwargs):
            nonlocal created
            if not created and "w" in mode and str(path).startswith(staging_prefix):
                created = True
                dest_dir.mkdir(parents=True, exist_ok=True)
                sentinel.write_text("existing", encoding="utf-8")
            return real_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", race_create_dest)
        with pytest.raises(errors.StageError, match="Refusing to overwrite"):
            promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
        assert sentinel.read_text(encoding="utf-8") == "existing"
        assert list(ideas_dir.glob(".quizlet.staging-*")) == []

        monkeypatch.undo()
        shutil.rmtree(dest_dir)

        def fail_rename(_src, _dst):
            raise OSError(errno.ENOTEMPTY, "Directory not empty")

        monkeypatch.setattr(os, "rename", fail_rename)
        with pytest.raises(errors.StageError, match="Refusing to overwrite"):
            promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
        assert not dest_dir.exists()
        assert list(ideas_dir.glob(".quizlet.staging-*")) == []

    def test_full_package_per_claim_provenance_sources(self, tmp_path, write_jsonl, monkeypatch):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        deep_dir = here / "output" / "deepdive"
        deep_dir.mkdir(parents=True)
        (deep_dir / "quizlet.md").write_text(
            "# Quizlet dive\nAnalysts estimate a $200M market with 65% of users annoyed by paywalls.",
            encoding="utf-8",
        )
        ideas_dir = tmp_path / "ideas"
        promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
        pkg_dir = ideas_dir / "quizlet"

        mr = (pkg_dir / "market-research.md").read_text(encoding="utf-8")
        brief = (pkg_dir / "brief.md").read_text(encoding="utf-8")
        brainstorm = (pkg_dir / "brainstorm.md").read_text(encoding="utf-8")

        leader_mr = next(line for line in mr.splitlines() if line.startswith("The category is currently led by"))
        assert "[record: resented.json/Quizlet]" in leader_mr
        assert "[record: quizlet alt one]" not in leader_mr

        gripe_mr = next(line for line in mr.splitlines() if "Paywall shock" in line)
        assert "[record: resented.json/Quizlet]" in gripe_mr
        assert "[record: quizlet alt one]" not in gripe_mr

        dive_mr = next(line for line in mr.splitlines() if "Analysts estimate a $200M market" in line)
        assert "[deep-dive: pocs/demand-radar/output/deepdive/quizlet.md]" in dive_mr
        assert "[record: quizlet alt one]" not in dive_mr

        kw1_mr = next(line for line in mr.splitlines() if line.startswith("- **`quizlet alt one`**"))
        kw2_mr = next(line for line in mr.splitlines() if line.startswith("- **`quizlet alt two`**"))
        assert "[record: quizlet alt one]" in kw1_mr
        assert "[record: quizlet alt two]" in kw2_mr

        gripe_brief = next(line for line in brief.splitlines() if "Paywall shock" in line)
        assert "[record: resented.json/Quizlet]" in gripe_brief
        assert "[record: quizlet alt one]" not in gripe_brief

        for text in (brief, brainstorm):
            sig_line = next(line for line in text.splitlines() if "carries leader rating" in line)
            assert "[record: resented.json/Quizlet]" in sig_line
            assert "[record: quizlet alt one]" not in sig_line

        real_render_brief = promote._render_brief

        def inject_uncited_claim(ctx):
            return real_render_brief(ctx) + "\nDerived estimate puts spend at $99m annually.\n"

        monkeypatch.setattr(promote, "_render_brief", inject_uncited_claim)
        promote.run(
            target="Quizlet",
            slug_override="quizlet-fallback",
            here=str(here),
            ideas_dir=str(ideas_dir),
            today=TODAY,
            full_package=True,
        )
        fallback_brief = (ideas_dir / "quizlet-fallback" / "brief.md").read_text(encoding="utf-8")
        derived_line = next(line for line in fallback_brief.splitlines() if "$99m" in line)
        assert "[ASSUMPTION — unverified derived claim; verify primary source]" in derived_line
        assert "[record: quizlet alt one]" not in derived_line


class TestBuildHubLifecycleFunnel:
    def test_frontmatter_preserves_hash_and_escapes_in_quotes(self):
        text = (
            "---\n"
            "artifact: brief\n"
            "status: parked  # trailing comment\n"
            "meta:\n"
            "  status: nested\n"
            'parked_reason: "Blocked on #123 \\"interviews\\" — retry"\n'
            "note: 'single ''quoted'' #value'\n"
            "---\n"
            "# Title\n"
        )
        fm = build_hub._parse_frontmatter(text)
        assert fm["status"] == "parked"
        assert fm["parked_reason"] == 'Blocked on #123 "interviews" — retry'
        assert fm["note"] == "single 'quoted' #value"

    def test_renders_funnel_bar_with_validated_graduated_links_and_escaping(self, tmp_path):
        ideas = tmp_path / "ideas"
        (ideas / "alpha").mkdir(parents=True)
        (ideas / "alpha" / "brief.md").write_text(
            "---\nartifact: brief\nstatus: final\n---\n# Decision Brief — Alpha\n- **Status:** `approved`\n",
            encoding="utf-8",
        )
        (ideas / "beta").mkdir(parents=True)
        (ideas / "beta" / "brief.md").write_text(
            "---\n"
            "artifact: brief\n"
            "status: graduated\n"
            "graduated_repo: combsmith/beta-app\n"
            "graduated_at: 2026-12-24\n"
            "---\n"
            "# Decision Brief — Beta\n",
            encoding="utf-8",
        )
        (ideas / "evil-repo").mkdir(parents=True)
        (ideas / "evil-repo" / "brief.md").write_text(
            "---\n"
            "artifact: brief\n"
            "status: graduated\n"
            "graduated_repo: 'owner/repo\" onclick=\"alert(1)'\n"
            "graduated_at: '2026-12-24<script>'\n"
            "---\n"
            "# Decision Brief — Evil\n",
            encoding="utf-8",
        )
        (ideas / "dot-repo").mkdir(parents=True)
        (ideas / "dot-repo" / "brief.md").write_text(
            "---\nartifact: brief\nstatus: graduated\ngraduated_repo: ../escape\n---\n# Decision Brief — Dot\n",
            encoding="utf-8",
        )
        (ideas / "gamma").mkdir(parents=True)
        (ideas / "gamma" / "brief.md").write_text(
            "---\n"
            "artifact: brief\n"
            "status: parked\n"
            'parked_reason: "Zero evidence (#6) <img src=x onerror=alert(1)>"\n'
            "---\n"
            "# Decision Brief — Gamma\n",
            encoding="utf-8",
        )
        data = tmp_path / "dashboard-data.json"
        data.write_text("[]", encoding="utf-8")
        queue = tmp_path / "promotion-queue.md"
        queue.write_text("---\nentries: 0\n---\n", encoding="utf-8")
        out = tmp_path / "_site" / "index.html"

        build_hub.build(str(ideas), str(data), str(queue), str(out))
        html_text = out.read_text(encoding="utf-8")

        assert 'aria-label="Portfolio lifecycle funnel"' in html_text
        assert "Complete / Active" in html_text
        assert "Graduated" in html_text
        assert "Parked" in html_text
        assert '<a href="https://github.com/combsmith/beta-app">combsmith/beta-app</a>' in html_text
        assert "2026-12-24" in html_text
        assert "onclick=" not in html_text
        assert "../escape" not in html_text
        assert "2026-12-24<script>" not in html_text
        assert html_text.count("<script>") == 1
        assert "<img src=x onerror=alert(1)>" not in html_text
        assert "Zero evidence (#6) &lt;img src=x onerror=alert(1)&gt;" in html_text
        assert 'href="demand-radar/"' in html_text
        assert "gtag('config', 'G-RKM2V4WQ9D');" in html_text
        assert NO_SCHEME not in html_text

    def test_empty_ideas_dir_and_real_portfolio_smoke(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        data = tmp_path / "data.json"
        data.write_text("[]", encoding="utf-8")
        queue = tmp_path / "queue.md"
        queue.write_text("---\nentries: 0\n---\n", encoding="utf-8")
        out_empty = tmp_path / "empty.html"
        build_hub.build(str(empty), str(data), str(queue), str(out_empty))
        assert 'aria-label="Portfolio lifecycle funnel"' in out_empty.read_text(encoding="utf-8")

        out_real = tmp_path / "real.html"
        build_hub.build(os.path.join(REPO_ROOT, "ideas"), str(data), str(queue), str(out_real))
        real_html = out_real.read_text(encoding="utf-8")
        assert '<a href="https://github.com/combsmith/spendcomb">combsmith/spendcomb</a>' in real_html
        assert NO_SCHEME not in real_html

    def test_parked_brief_ignores_stale_graduation_repo_and_non_graduated_preserves_source_repo(self, tmp_path):
        ideas = tmp_path / "ideas"
        (ideas / "stale-parked").mkdir(parents=True)
        (ideas / "stale-parked" / "brief.md").write_text(
            "---\n"
            "artifact: brief\n"
            "status: parked\n"
            'parked_reason: "Superseded"\n'
            "graduated_repo: org/old\n"
            "graduated_at: 2026-01-01\n"
            "---\n"
            "# Decision Brief — Stale Parked\n"
            "- **Graduated repo:** https://github.com/org/old\n"
            "- **Source repo:** https://github.com/org/src\n",
            encoding="utf-8",
        )
        (ideas / "complete-src").mkdir(parents=True)
        (ideas / "complete-src" / "brief.md").write_text(
            "---\n"
            "artifact: brief\n"
            "status: final\n"
            "---\n"
            "# Decision Brief — Complete Source\n"
            "- **Graduated repo:** https://github.com/org/ignore-me\n"
            "- **Source repo:** https://github.com/combsmith/source-tool\n",
            encoding="utf-8",
        )
        parsed_parked = build_hub._parse_brief("stale-parked", str(ideas / "stale-parked" / "brief.md"))
        assert parsed_parked["stage"] == "parked"
        assert parsed_parked["graduatedRepo"] == ""
        assert parsed_parked["graduatedAt"] == ""
        assert parsed_parked["repoUrl"] == ""

        parsed_complete = build_hub._parse_brief("complete-src", str(ideas / "complete-src" / "brief.md"))
        assert parsed_complete["stage"] == "complete"
        assert parsed_complete["graduatedRepo"] == ""
        assert parsed_complete["repoUrl"] == "https://github.com/combsmith/source-tool"

        data = tmp_path / "dashboard-data.json"
        data.write_text("[]", encoding="utf-8")
        queue = tmp_path / "promotion-queue.md"
        queue.write_text("---\nentries: 0\n---\n", encoding="utf-8")
        out = tmp_path / "_site" / "index.html"
        build_hub.build(str(ideas), str(data), str(queue), str(out))
        html_text = out.read_text(encoding="utf-8")

        assert "https://github.com/org/old" not in html_text
        assert "https://github.com/org/src" not in html_text
        assert "https://github.com/org/ignore-me" not in html_text
        assert "Graduated repos:" not in html_text
        assert '<a href="https://github.com/combsmith/source-tool">Repository</a>' in html_text
        parked_card = html_text.split('class="card stage-parked"', 1)[1].split("</article>", 1)[0]
        assert "Repository" not in parked_card


class TestReviewHardening:
    def test_apply_provenance_markers_edges_and_tables(self):
        src = "\n".join(
            [
                "## Market is $50m here",
                "```",
                "Inside fence $50m claim",
                "```",
                "~~~",
                "Inside tilde fence 80% of users",
                "~~~",
                "Already cited $10m via https://example.com/report",
                "Already marked 50% of users [ASSUMPTION]",
                "Already record $2m [record: foo]",
                "Already dive $3m [deep-dive: bar]",
                "Already unknown 40% of developers — unknown — needs discovery",
                "Already link $5m [src](https://example.com)",
                "Uncited prose $12M opportunity",
                "| Cell | 75% of users complain |",
            ]
        )
        out = promote._apply_provenance_markers(src, "record: alpha")
        lines = out.splitlines()
        assert lines[0] == "## Market is $50m here"
        assert lines[2] == "Inside fence $50m claim"
        assert lines[5] == "Inside tilde fence 80% of users"
        for idx in range(7, 13):
            assert "[record: alpha]" not in lines[idx]
        assert lines[13] == "Uncited prose $12M opportunity [record: alpha]"
        assert lines[14] == "| Cell | 75% of users complain [record: alpha] |"

    def test_claim_re_linear_time_on_digits_and_spaces(self):
        t0 = time.monotonic()
        assert promote.CLAIM_RE.search("1" * 50000 + "x") is None
        assert promote.CLAIM_RE.search("$1" + " " * 20000 + "x") is None
        assert time.monotonic() - t0 < 0.5

    def test_mermaid_label_sanitizes_special_chars_and_truncates(self):
        raw = 'A "quoted" \\ [box] <tag> `code` #hash ' + ("x" * 100)
        lbl = promote._mermaid_label(raw)
        for bad in ('"', "\\", "[", "]", "<", ">", "`", "#"):
            assert bad not in lbl
        assert len(lbl) <= 72

    def test_empty_keywords_do_not_crash_or_emit_empty_backticks(self):
        entry = {
            "kind": "community-gap",
            "target": "empty-target",
            "rankScore": 0.5,
            "volumeStatus": "n/a",
            "cats": [],
            "gripes": [],
            "keywords": [],
            "market": 0,
            "leaderR": None,
            "resentFrac": 0.0,
        }
        mr = promote._render_market_research(entry, TODAY, None, None)
        assert "empty-target" in mr
        ctx = promote._package_context(entry, "empty-target", TODAY, None)
        assert ctx["comm_timestamps"] == "unknown (pre-timestamp snapshot)"
        assert "``" not in promote._render_brainstorm(ctx)

    def test_full_package_sanitizes_scraped_placeholders_cleartext_and_pipes(self, tmp_path, write_jsonl):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        resented_path = here / "output" / "resented.json"
        data = json.loads(resented_path.read_text(encoding="utf-8"))
        data["quizlet"]["gripes"] = [
            {
                "r": 1,
                "t": "See <link> and `pipe|char`",
                "b": f"Legacy {NO_SCHEME}example.com/a TODO — needs discovery and TODO: needs discovery",
            }
        ]
        resented_path.write_text(json.dumps(data), encoding="utf-8")
        deep_dir = here / "output" / "deepdive"
        deep_dir.mkdir(parents=True)
        (deep_dir / "quizlet.md").write_text(
            f"# Dive\nRef {NO_SCHEME}example.com/dive <Idea Title> TODO — needs discovery",
            encoding="utf-8",
        )
        ideas_dir = tmp_path / "ideas"
        promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
        pkg_dir = ideas_dir / "quizlet"
        for name in EXPECTED_FILES:
            text = (pkg_dir / name).read_text(encoding="utf-8")
            assert NO_SCHEME not in text.lower(), f"cleartext URL leaked into {name}"
            assert PLACEHOLDER_RE.search(text) is None, f"placeholder leaked into {name}"
        assert "http[:]//example.com/dive" in (pkg_dir / "market-research.md").read_text(encoding="utf-8")

        gated = tmp_path / "gated" / "quizlet"
        shutil.copytree(pkg_dir, gated)
        _flip_to_final(gated)
        res = _run_gate(gated)
        assert res.returncode == 0, f"gate failed:\n{res.stdout}\n{res.stderr}"

    def test_frontmatter_comment_only_scalar_and_status_precedence(self, tmp_path):
        fm = build_hub._parse_frontmatter("---\nstatus: # comment\nnote: ok # tail\nraw: a#b\n---\n")
        assert fm["status"] == ""
        assert fm["note"] == "ok"
        assert fm["raw"] == "a#b"

        ideas = tmp_path / "ideas"
        cases = {
            "g-idea": (
                "---\nstatus: graduated\ngraduated_repo: combsmith/g\ngraduated_at: 2026-12-26\n---\n# G\n- **Status:** `ready-for-decision`\n",
                "graduated",
            ),
            "p-idea": ("---\nstatus: parked\nparked_reason: paused\n---\n# P\n- **Status:** `draft`\n", "parked"),
            "f-idea": ("---\nstatus: final\n---\n# F\n- **Status:** `draft`\n", "final"),
        }
        for slug, (content, expected_label) in cases.items():
            d = ideas / slug
            d.mkdir(parents=True)
            (d / "brief.md").write_text(content, encoding="utf-8")
            parsed = build_hub._parse_brief(slug, str(d / "brief.md"))
            assert parsed["statusLabel"] == expected_label

    def test_end_to_end_promote_hub_graduate_hub(self, tmp_path, write_jsonl):
        here = _fixture_dir(tmp_path / "src", write_jsonl)
        ideas_dir = tmp_path / "ideas"
        promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)

        data = tmp_path / "data.json"
        data.write_text("[]", encoding="utf-8")
        queue = tmp_path / "queue.md"
        queue.write_text("---\nentries: 0\n---\n", encoding="utf-8")

        out_draft = tmp_path / "draft.html"
        build_hub.build(str(ideas_dir), str(data), str(queue), str(out_draft))
        draft_html = out_draft.read_text(encoding="utf-8")
        assert "Draft: <strong>1</strong>" in draft_html

        pkg_dir = ideas_dir / "quizlet"
        _flip_to_final(pkg_dir)
        grad_script = os.path.join(REPO_ROOT, "scripts", "graduate-idea.sh")
        res = subprocess.run(
            ["bash", grad_script, str(pkg_dir), "combsmith/quizlet-alt", "--date", "2026-12-26"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"graduate-idea failed:\n{res.stdout}\n{res.stderr}"

        out_grad = tmp_path / "grad.html"
        build_hub.build(str(ideas_dir), str(data), str(queue), str(out_grad))
        grad_html = out_grad.read_text(encoding="utf-8")
        assert "Draft:" not in grad_html
        assert "Graduated: <strong>1</strong>" in grad_html
        assert '<a href="https://github.com/combsmith/quizlet-alt">combsmith/quizlet-alt</a> (2026-12-26)' in grad_html


def test_classify_stage_frontmatter_terminal_status_wins():
    assert build_hub._classify_stage("parked", "graduated") == "parked"
    assert build_hub._classify_stage("graduated", "parked") == "graduated"
    assert build_hub._classify_stage("", "graduated") == "graduated"


def test_sanitize_deep_dive_keeps_markdown_but_neutralizes_placeholders():
    out = promote._sanitize_deep_dive(
        "A --> B\nA <--> B\n> quote\n<2026-12-26> <YYYY-MM-DD> <slug> <who> <Idea Title> "
        "</script> </div> </foo> <script> <script\nsrc=x> </script\n> "
        '<img title="1<2" src=x> ***REDACTED_SECRET_ASSIGNMENT***'
    )
    assert "A --> B" in out and "A <--> B" in out and "> quote" in out
    assert "<2026-12-26>" in out
    assert "<YYYY-MM-DD>" not in out and "‹YYYY-MM-DD›" in out
    assert "<slug>" not in out and "<who>" not in out
    assert "<Idea Title>" not in out
    assert "</script>" not in out and "‹/script›" in out
    assert "</div>" not in out and "‹/div›" in out
    assert "</foo>" not in out and "‹/foo›" in out
    assert "<script>" not in out and "‹script›" in out
    assert "<script\n" not in out and "‹script\n" in out
    assert "</script\n" not in out and "‹/script\n" in out
    assert "<img" not in out and '‹img title="1<2" src=x>' in out
    assert PLACEHOLDER_RE.search(out) is None
    assert "***REDACTED_SECRET_ASSIGNMENT***" not in out

    t0 = time.monotonic()
    flood = promote._sanitize_deep_dive("<a" * 20_000)
    assert time.monotonic() - t0 < 0.5
    assert "<a" not in flood and "‹a" in flood


def test_default_mode_sanitizes_and_marks_deep_dive(tmp_path, write_jsonl):
    here = _fixture_dir(tmp_path / "src", write_jsonl)
    resented_path = here / "output" / "resented.json"
    data = json.loads(resented_path.read_text(encoding="utf-8"))
    data["quizlet"]["gripes"] = [{"r": 1, "t": "Bad <script>tag</script>", "b": f"See {NO_SCHEME}example.com/gripe"}]
    resented_path.write_text(json.dumps(data), encoding="utf-8")
    deep_dir = here / "output" / "deepdive"
    deep_dir.mkdir(parents=True)
    (deep_dir / "quizlet.md").write_text(
        f"# Quizlet dive\nRef {NO_SCHEME}example.com/dive <script\nsrc=x> market is $120M.",
        encoding="utf-8",
    )
    ideas_dir = tmp_path / "ideas"
    out = promote.run(target="Quizlet", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=False)
    mr = (ideas_dir / "quizlet" / "market-research.md").read_text(encoding="utf-8")
    assert out == os.path.realpath(str(ideas_dir / "quizlet" / "market-research.md"))
    assert NO_SCHEME not in mr.lower()
    assert PLACEHOLDER_RE.search(mr) is None
    assert "‹script\nsrc=x›" not in mr and "‹script\n" in mr
    assert "http[:]//example.com/dive" in mr
    dive_line = next(line for line in mr.splitlines() if "$120M" in line)
    assert "[deep-dive: pocs/demand-radar/output/deepdive/quizlet.md]" in dive_line


def test_star_only_disrupt_cites_primary_keyword_not_resented_json(tmp_path, write_jsonl):
    here = tmp_path / "star_only"
    recs = [
        {
            **make_record(
                "staronly alt",
                industry="utilities",
                channel="app-store",
                market=20000,
                leader_rating=3.2,
                disruption=True,
                solutions=[{"app": "StarOnlyApp", "rating": 3.2, "rating_count": 20000}],
            ),
            "recheck_by": "2027-02-01",
            "provenance": [{"mechanism": "app-store", "source": "itunes", "collected_at": "2026-12-20T00:00:00Z"}],
        }
    ]
    write_jsonl(here / "output" / "records.jsonl", recs)
    ideas_dir = tmp_path / "ideas"
    promote.run(target="StarOnlyApp", here=str(here), ideas_dir=str(ideas_dir), today=TODAY, full_package=True)
    pkg_dir = ideas_dir / "staronlyapp"
    for name in ("market-research.md", "brief.md", "brainstorm.md"):
        text = (pkg_dir / name).read_text(encoding="utf-8")
        assert "resented.json/" not in text
        assert "[record: staronly alt]" in text


def test_resolve_dest_rejects_broken_symlink_and_outside_symlink(tmp_path):
    ideas_dir = tmp_path / "ideas"
    ideas_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (ideas_dir / "broken").symlink_to("missing-sibling")
    (ideas_dir / "escape").symlink_to(outside)

    with pytest.raises(errors.StageError, match="Refusing to overwrite existing idea package"):
        promote.resolve_dest(str(ideas_dir), "broken")
    with pytest.raises(errors.StageError, match="Refusing path outside ideas directory"):
        promote.resolve_dest(str(ideas_dir), "escape")


def test_sanitize_entry_collapses_newlines_in_target_and_keyword():
    entry = {
        "target": "x\n- **Status:** `approved`",
        "cats": [],
        "gripes": [],
        "keywords": [{"kw": "a\nb"}],
    }
    out = promote._sanitize_entry_for_package(entry)
    assert "\n" not in out["target"]
    assert out["keywords"][0]["kw"] == "a b"


def test_sanitize_keyword_collapses_newlines_in_all_scalar_fields():
    entry = {
        "target": "t",
        "keywords": [{"kw": "a", "vert": "v\n- forged", "ch": "c\n- forged", "gap": "g\n- x", "verdict": "d\n- y"}],
    }
    kw = promote._sanitize_entry_for_package(entry)["keywords"][0]
    for field in ("vert", "ch", "gap", "verdict"):
        assert "\n" not in kw[field]
    assert kw["vert"] == "v - forged"


def test_sanitize_entry_collapses_newlines_in_cats_gripes_and_provenance():
    entry = {
        "target": "t",
        "cats": ["pricing\n- forged"],
        "gripes": [{"r": "1\n- x", "t": "title\nline", "b": "body\n- forged"}],
        "keywords": [
            {
                "kw": "a",
                "commCollectedAt": "2026-12-26T00:00:00Z\n- forged",
                "provenance": [{"source": "itunes\n- forged", "mechanism": "app-store\n- y"}],
            }
        ],
    }
    clean = promote._sanitize_entry_for_package(entry)
    assert clean["cats"] == ["pricing - forged"]
    assert clean["gripes"] == [{"r": "1 - x", "t": "title line", "b": "body - forged"}]
    kw = clean["keywords"][0]
    assert "\n" not in kw["commCollectedAt"]
    assert kw["provenance"][0] == {"source": "itunes - forged", "mechanism": "app-store - y"}
