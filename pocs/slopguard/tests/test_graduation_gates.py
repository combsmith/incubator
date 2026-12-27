from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import pytest

from models import HttpResponse
from policy import default_policy
from registries import RegistryClient
from replay_eval import (
    ReplaySummary,
    _commit_diff,
    _git_show,
    _percentile_ms,
    _touched_paths,
    _valid_sha,
    evaluate_seeded_corpus,
    incubator_offline_client,
    replay_git_commits,
    verify_incubator_baseline,
)
from replay_eval import (
    main as replay_main,
)

NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)


def _jr(status: int, payload: object) -> HttpResponse:
    return HttpResponse(status, {}, json.dumps(payload).encode("utf-8"))


def _git_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "GIT_AUTHOR_NAME": "SlopGuard Test",
            "GIT_AUTHOR_EMAIL": "slopguard-test@example.invalid",
            "GIT_COMMITTER_NAME": "SlopGuard Test",
            "GIT_COMMITTER_EMAIL": "slopguard-test@example.invalid",
        }
    )
    return env


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    git_bin = shutil.which("git")
    assert git_bin is not None
    return subprocess.run(
        [git_bin, *args],
        cwd=str(repo),
        env=_git_env(),
        shell=False,
        capture_output=True,
        text=False,
        check=True,
    )


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")


def _commit_file(repo: Path, rel: str, content: str, message: str) -> None:
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", rel)
    _git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def _synthetic_offline_client() -> RegistryClient:
    def _transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
        del headers, timeout
        parsed = urlparse(url)
        parts = [seg for seg in parsed.path.split("/") if seg]
        if (
            parsed.hostname == "pypi.org"
            and len(parts) == 3
            and parts[0] == "pypi"
            and parts[2] == "json"
            and parts[1].lower().startswith("established-pkg-")
        ):
            return _jr(200, {"releases": {"1.0": [{"upload_time_iso_8601": "2020-01-01T00:00:00Z"}]}})
        if (
            parsed.hostname == "api.github.com"
            and len(parts) >= 3
            and parts[0] == "repos"
            and f"{parts[1].lower()}/{parts[2].lower()}" == "actions/checkout"
        ):
            if len(parts) == 3 or (len(parts) == 5 and parts[3] == "commits"):
                return _jr(200, {})
            if len(parts) >= 5 and parts[3] == "contents" and parts[4:] == ["action.yml"]:
                return _jr(200, {"type": "file"})
        return HttpResponse(404, {}, b"{}")

    return RegistryClient(transport=_transport, max_retries=0, now_fn=lambda: NOW)


def test_seeded_corpus_graduation_gate() -> None:
    summary = evaluate_seeded_corpus()
    assert summary.phantom_total >= 55
    assert summary.phantom_blocked == summary.phantom_total
    assert summary.phantom_recall == 1.0
    assert summary.collision_total >= 3
    assert summary.collision_flagged == summary.collision_total
    assert summary.hallusquat_total >= 3
    assert summary.hallusquat_flagged == summary.hallusquat_total
    assert summary.warning_flag_rate == 1.0
    assert summary.control_total == 5
    assert summary.control_false_positives == 0
    assert summary.unverified_count == 0
    assert summary.elapsed_ms >= 0.0


def test_seeded_corpus_custom_client_injection() -> None:
    all_404 = RegistryClient(
        transport=lambda u, h, t: HttpResponse(404, {}, b"{}"),
        max_retries=0,
        now_fn=lambda: NOW,
    )
    summary = evaluate_seeded_corpus(client=all_404)
    assert summary.phantom_recall == 1.0
    assert summary.collision_flagged == 0
    assert summary.hallusquat_flagged == summary.hallusquat_total
    assert summary.control_total == 5
    assert summary.control_false_positives == 5
    assert summary.unverified_count == 0


def test_synthetic_55_commit_replay_gate(tmp_path: Path) -> None:
    repo = tmp_path / "synthetic-repo"
    _init_repo(repo)
    _commit_file(repo, "README.md", "# synthetic\n", "chore: initial commit")
    for idx in range(55):
        if idx % 2 == 0:
            _commit_file(
                repo,
                f"pkg-{idx}/requirements.txt",
                f"established-pkg-{idx}==1.0.0\n",
                f"feat: add pip dep {idx}",
            )
        else:
            _commit_file(
                repo,
                f".github/workflows/wf-{idx}.yml",
                "name: ci\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n",
                f"ci: add workflow {idx}",
            )

    policy = replace(default_policy(), trusted_orgs=frozenset({"combsmith"}))
    summary = replay_git_commits(
        repo,
        max_commits=55,
        policy=policy,
        client=_synthetic_offline_client(),
    )
    assert summary.commits_scanned == 55
    assert summary.total_dependencies_extracted == 55
    assert summary.hard_blocks == 0
    assert summary.warnings == 0
    assert summary.unverified == 0
    assert summary.unverified_shas == ()
    assert summary.commits_with_entries == 55
    assert summary.hard_block_fp_rate == 0.0
    assert summary.p95_ms < 15000.0
    assert summary.max_ms >= summary.p95_ms


def test_verify_incubator_baseline_enforces_full_history_and_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import replay_eval

    # Real shallow clone fails closed with RuntimeError (no silent skip)
    origin_repo = tmp_path / "origin"
    _init_repo(origin_repo)
    _commit_file(origin_repo, "README.md", "c1\n", "c1")
    _commit_file(origin_repo, "README.md", "c2\n", "c2")
    shallow_repo = tmp_path / "shallow"
    _git(tmp_path, "clone", "--depth=1", f"file://{origin_repo}", str(shallow_repo))
    with pytest.raises(RuntimeError, match="Shallow git checkout"):
        verify_incubator_baseline(shallow_repo)

    # Non-zero rev-parse preserves stderr in RuntimeError
    orig_run_git = replay_eval._run_git

    def _fail_rev_parse(gb: str, root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        if args[:2] == ["rev-parse", "--is-shallow-repository"]:
            return subprocess.CompletedProcess([gb, *args], 128, b"", b"dubious ownership")
        return orig_run_git(gb, root, args)

    monkeypatch.setattr(replay_eval, "_run_git", _fail_rev_parse)
    with pytest.raises(RuntimeError, match="dubious ownership"):
        verify_incubator_baseline(origin_repo)

    # Offline client models known PyPI, public GitHub, private 404, and unmodeled 503
    client = incubator_offline_client()
    assert client._tr("https://pypi.org/pypi/ruff/json", {}, 1.0).status == 200
    assert client._tr("https://pypi.org/pypi/unknown-pkg/json", {}, 1.0).status == 404
    assert client._tr("https://api.github.com/repos/actions/checkout", {}, 1.0).status == 200
    assert client._tr("https://api.github.com/repos/actions/checkout/contents/action.yml", {}, 1.0).status == 200
    assert (
        client._tr("https://api.github.com/repos/combsmith/.github/contents/.github/workflows/ci.yml", {}, 1.0).status
        == 200
    )
    assert client._tr("https://api.github.com/repos/combsmith/.github-private", {}, 1.0).status == 404
    assert client._tr("https://example.invalid/other", {}, 1.0).status == 503

    # Exact baseline summary passes and CLI prints OK; drifted summary raises ValueError
    baseline = ReplaySummary(
        commits_scanned=60,
        total_dependencies_extracted=97,
        hard_blocks=0,
        warnings=0,
        unverified=2,
        hard_block_fp_rate=0.0,
        p95_ms=30.5,
        max_ms=119.8,
        ecosystem_totals={"github_actions": 50, "pip": 33, "install_url": 14},
        commits_with_entries=26,
        markdown_commits=23,
        workflow_commits=36,
        unverified_shas=("d9d1aaa" + "0" * 33, "5da84b2" + "0" * 33),
    )
    monkeypatch.setattr(replay_eval, "_require_full_history", lambda _root: None)
    monkeypatch.setattr(replay_eval, "replay_git_commits", lambda *_a, **_kw: baseline)
    assert verify_incubator_baseline(origin_repo) == baseline
    assert replay_main(["--verify-incubator", "--repo-root", str(origin_repo)]) == 0
    assert "OK: 60 commits, 97 entries" in capsys.readouterr().out

    drifted = replace(baseline, hard_blocks=1)
    monkeypatch.setattr(replay_eval, "replay_git_commits", lambda *_a, **_kw: drifted)
    with pytest.raises(ValueError, match="hard_blocks=1 != 0"):
        verify_incubator_baseline(origin_repo)


def test_percentile_ms_edge_cases() -> None:
    assert _percentile_ms([], 95.0) == 0.0
    assert _percentile_ms([42.5], 95.0) == 42.5
    assert _percentile_ms([10.0, 20.0, 30.0, 40.0], 0.0) == 10.0
    assert _percentile_ms([10.0, 20.0, 30.0, 40.0], 100.0) == 40.0
    assert _percentile_ms([10.0, 20.0, 30.0, 40.0], -5.0) == 10.0
    assert _percentile_ms([10.0, 20.0, 30.0, 40.0], 120.0) == 40.0
    assert _percentile_ms([40.0, 10.0, 30.0, 20.0], 95.0) == pytest.approx(38.5)


def test_replay_validation_and_git_edge_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="max_commits"):
        replay_git_commits(tmp_path, max_commits=0)
    with pytest.raises(ValueError, match="max_commits"):
        replay_git_commits(tmp_path, max_commits=-3)
    with pytest.raises(ValueError, match="Invalid start_ref"):
        replay_git_commits(tmp_path, start_ref="main")
    with pytest.raises(ValueError, match="Invalid start_ref"):
        replay_git_commits(tmp_path, start_ref="-flag")
    with pytest.raises(ValueError, match="Invalid start_ref"):
        replay_git_commits(tmp_path, start_ref="not-a-sha")
    with pytest.raises(ValueError, match="Not a git repository"):
        replay_git_commits(tmp_path / "does-not-exist")
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(ValueError, match="Not a git repository"):
        replay_git_commits(plain)

    # Unborn repository (no commits yet)
    unborn = tmp_path / "unborn"
    _init_repo(unborn)
    with pytest.raises(ValueError, match="git rev-list failed"):
        replay_git_commits(unborn)

    # Missing git binary
    monkeypatch.setattr(shutil, "which", lambda cmd: None)
    with pytest.raises(ValueError, match="git not found"):
        replay_git_commits(unborn)


def test_replay_default_client_fails_closed(tmp_path: Path) -> None:
    repo = tmp_path / "fail-closed"
    _init_repo(repo)
    _commit_file(repo, "README.md", "# root\n", "chore: root")
    _commit_file(repo, "requirements.txt", "established-pkg-0==1.0.0\n", "feat: add dep")
    _commit_file(repo, "README.md", "# updated\n", "docs: update")
    summary = replay_git_commits(repo)
    assert summary.commits_scanned == 2
    assert summary.markdown_commits == 1
    assert summary.total_dependencies_extracted == 1
    assert summary.hard_blocks == 0
    assert summary.unverified == 1


def test_replay_single_commit_and_shallow_history(tmp_path: Path) -> None:
    # Single-commit repo yields 0 non-root commits
    single = tmp_path / "single"
    _init_repo(single)
    _commit_file(single, "requirements.txt", "pyyaml==6.0.3\n", "chore: root")
    summary = replay_git_commits(single, client=_synthetic_offline_client())
    assert summary.commits_scanned == 0
    assert summary.total_dependencies_extracted == 0
    assert summary.hard_block_fp_rate == 0.0
    assert summary.p95_ms == 0.0
    assert summary.max_ms == 0.0

    # Add second commit and create a shallow clone (depth 1) with no parent for HEAD
    _commit_file(single, "requirements.txt", "pyyaml==6.0.3\npytest==9.1.1\n", "feat: second")
    shallow = tmp_path / "shallow"
    _git(tmp_path, "clone", "--depth", "1", "--no-local", str(single), str(shallow))
    shallow_summary = replay_git_commits(shallow, client=_synthetic_offline_client())
    assert shallow_summary.commits_scanned == 0
    assert shallow_summary.total_dependencies_extracted == 0
    assert shallow_summary.hard_block_fp_rate == 0.0


def test_replay_path_and_sha_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "guard-repo"
    _init_repo(repo)
    _commit_file(repo, "a.txt", "hello\n", "chore: root")
    _commit_file(repo, "b.txt", "world\n", "chore: second")
    git_bin = shutil.which("git")
    assert git_bin is not None

    assert _git_show(git_bin, repo, "", "a.txt") is None
    assert _git_show(git_bin, repo, "-flag", "a.txt") is None
    assert _git_show(git_bin, repo, "HEAD\x00bad", "a.txt") is None
    assert _git_show(git_bin, repo, "HEAD", "bad\x00path") is None
    assert _git_show(git_bin, repo, "HEAD", "/etc/passwd") is None
    assert _git_show(git_bin, repo, "HEAD", "\\windows\\system32") is None
    assert _git_show(git_bin, repo, "HEAD", "../secret") is None
    assert _git_show(git_bin, repo, "HEAD", "a.txt") == "hello\n"
    assert not _valid_sha("not-a-sha")
    assert _valid_sha("a" * 40)

    # Exercise invalid-SHA and failed-diff skip paths in replay_git_commits
    import replay_eval

    orig_run_git = replay_eval._run_git

    def _fake_run_git(gb: str, root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        if args[0] == "rev-list":
            return subprocess.CompletedProcess([gb, *args], 0, f"invalid-sha\n{'a' * 40}\n".encode(), b"")
        if args[0] == "rev-parse":
            return subprocess.CompletedProcess([gb, *args], 0, b"", b"")
        if args[0] == "diff":
            return subprocess.CompletedProcess([gb, *args], 1, b"", b"simulated failure")
        return orig_run_git(gb, root, args)

    monkeypatch.setattr(replay_eval, "_run_git", _fake_run_git)
    with pytest.raises(RuntimeError, match="git diff failed"):
        replay_git_commits(repo, client=_synthetic_offline_client())


def test_replay_git_commits_ignores_color_ui_always(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "color-replay"
    _init_repo(repo)
    _commit_file(repo, "README.md", "# root\n", "chore: root")
    _commit_file(repo, "requirements.txt", "established-pkg-color==1.0.0\n", "feat: add dep")
    head_sha = _git(repo, "rev-parse", "HEAD").stdout.decode("utf-8").strip()
    git_bin = shutil.which("git")
    assert git_bin is not None

    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "color.ui")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")
    monkeypatch.setenv("GIT_CONFIG_KEY_1", "diff.noprefix")
    monkeypatch.setenv("GIT_CONFIG_VALUE_1", "true")
    diff_text = _commit_diff(git_bin, repo, head_sha)
    assert diff_text is not None and "\x1b" not in diff_text
    assert "diff --git a/requirements.txt b/requirements.txt" in diff_text
    summary = replay_git_commits(repo, client=_synthetic_offline_client())
    assert summary.commits_scanned == 1
    assert summary.total_dependencies_extracted == 1
    assert summary.hard_blocks == 0
    assert summary.warnings == 0
    assert summary.unverified == 0
    assert summary.ecosystem_totals == {"pip": 1}


def test_touched_paths_linear_parsing_cases() -> None:
    diff = "\n".join(
        [
            "diff --git a/README.md b/README.md",
            "diff --git a/x b/x",
            "diff --git a/dir b/file.py b/dir b/file.py",
            "diff --git a/old.py b/new.py",
            "diff --git a/ b/empty_old.py",
            "not a header",
        ]
    )
    assert _touched_paths(diff) == [
        "README.md",
        "x",
        "dir b/file.py",
        "new.py",
    ]
