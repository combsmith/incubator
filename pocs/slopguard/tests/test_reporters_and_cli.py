from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from cli import _git_diff, main
from models import Finding, HttpResponse, ScanReport
from registries import RegistryClient
from reporters import format_annotations, format_json, format_markdown, format_sarif


def test_reporters_formats() -> None:
    report = ScanReport(
        findings=(
            Finding("SG001", "block", "block", "pip", "ph`x", "requirements.txt", 3, "Missing | check `cmd`"),
            Finding("SG006", "warn", "warn", "pip", "du", "requirements.txt", 4, "Collision\nL2"),
            Finding("SG008", "warn", "unverified", "npm", "fl", "package.json", 2, "HTTP 503"),
        ),
        checked_count=3,
        unverified_count=1,
        hard_block_count=1,
        warning_count=1,
        exit_code=2,
    )
    assert json.loads(format_json(report))["exit_code"] == 2
    sarif = json.loads(format_sarif(report))
    assert sarif["version"] == "2.1.0"
    assert [r["level"] for r in sarif["runs"][0]["results"]] == ["error", "warning", "note"]
    md = format_markdown(report)
    assert "SlopGuard" in md and r"\|" in md and r"\`cmd\`" in md and "`SG001`" in md
    ann = format_annotations(report)
    assert "::error file=requirements.txt,line=3,title=SlopGuard SG001::" in ann and "%0A" in ann


def test_cli_end_to_end_and_errors(tmp_path: Path) -> None:
    cl404 = RegistryClient(transport=lambda u, h, t: HttpResponse(404, {}, b"{}"), max_retries=0)
    cl503 = RegistryClient(transport=lambda u, h, t: HttpResponse(503, {}, b""), max_retries=0)
    diff = tmp_path / "pr.diff"
    diff.write_text(
        "diff --git a/requirements.txt b/requirements.txt\n+++ b/requirements.txt\n@@ -1,0 +1,1 @@\n+ghost==1\n",
        encoding="utf-8",
    )
    jo, so, mo, err = tmp_path / "o.json", tmp_path / "o.sarif", tmp_path / "o.md", io.StringIO()
    assert (
        main(
            [
                "--repo-root",
                str(tmp_path),
                "--diff-file",
                str(diff),
                "--format",
                "json",
                "--json-out",
                str(jo),
                "--sarif-out",
                str(so),
                "--markdown-out",
                str(mo),
                "--annotations",
            ],
            client=cl404,
            stdout=io.StringIO(),
            stderr=err,
        )
        == 2
    )
    assert (
        json.loads(jo.read_text(encoding="utf-8"))["exit_code"] == 2
        and json.loads(so.read_text(encoding="utf-8"))["version"] == "2.1.0"
    )
    assert (jo.stat().st_mode & 0o077) == 0
    assert "ghost" in mo.read_text(encoding="utf-8") and "::error " in err.getvalue()
    assert (
        main(
            ["--repo-root", str(tmp_path), "--diff-file", "-", "--format", "sarif"],
            client=cl404,
            stdin=io.StringIO(diff.read_text(encoding="utf-8")),
            stdout=io.StringIO(),
        )
        == 2
    )
    assert main(["--repo-root", str(tmp_path), "--base", "-evil", "--head", "HEAD"], stderr=io.StringIO()) == 1
    assert main(["--repo-root", str(tmp_path)], stderr=io.StringIO()) == 1
    assert main(["--repo-root", str(tmp_path), "--base", "HEAD"], stderr=io.StringIO()) == 1
    assert main(["--repo-root", str(tmp_path), "--full", "--max-workers", "0"], stderr=io.StringIO()) == 1
    bad_cfg = tmp_path / ".slopguard.yml"
    bad_cfg.write_text("bogus: 1\n", encoding="utf-8")
    assert main(["--repo-root", str(tmp_path), "--full", "--policy", str(bad_cfg)], stderr=io.StringIO()) == 1
    bad_cfg.unlink()
    (tmp_path / "requirements.txt").write_text("out==1\n", encoding="utf-8")
    out = io.StringIO()
    assert main(["--repo-root", str(tmp_path), "--full", "--fail-on-registry-error"], client=cl503, stdout=out) == 3
    assert "unverified" in out.getvalue().lower()

    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in [
        ["init", "-q"],
        ["config", "user.email", "t@example.test"],
        ["config", "user.name", "T"],
    ]:
        subprocess.run(["git", "-C", str(repo), *cmd], check=True)
    (repo / "requirements.txt").write_text("requests==2.32\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "b"], check=True)
    (repo / "requirements.txt").write_text("requests==2.32\nnew-ph==0.1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "h"], check=True)
    gout = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=cl404,
            stdout=gout,
        )
        == 2
    )
    assert json.loads(gout.getvalue())["findings"][0]["name"] == "new-ph"

    # Working-tree mutation must NOT corrupt --base/--head context (reads via git show <head>:<rel>).
    (repo / "package.json").write_text(
        '{\n  "dependencies": {\n    "committed-dep": "^1.0.0"\n  }\n}\n', encoding="utf-8"
    )
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "pkg"], check=True)
    (repo / "package.json").write_text('{\n  "scripts": {\n    "committed-dep": "echo hi"\n  }\n}\n', encoding="utf-8")
    gout2 = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=cl404,
            stdout=gout2,
        )
        == 2
    )
    assert json.loads(gout2.getvalue())["findings"][0]["name"] == "committed-dep"

    # Reject ref traversal ("..") and handle unwritable --output cleanly with exit 1.
    assert main(["--repo-root", str(repo), "--base", "HEAD..main", "--head", "HEAD"], stderr=io.StringIO()) == 1
    out_dir = tmp_path / "is_a_dir"
    out_dir.mkdir()
    werr = io.StringIO()
    assert main(["--repo-root", str(tmp_path), "--full", "--output", str(out_dir)], client=cl404, stderr=werr) == 1
    assert "failed to write output" in werr.getvalue()

    # PR head cannot bypass gate by allowlisting a phantom package in .slopguard.yml (policy loads from --base).
    (repo / ".slopguard.yml").write_text("allowlists:\n  pip: [pr-bypass-pkg]\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("requests==2.32\npr-bypass-pkg==0.1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "bypass"], check=True)
    bout = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=cl404,
            stdout=bout,
        )
        == 2
    )
    assert any(f["name"] == "pr-bypass-pkg" for f in json.loads(bout.getvalue())["findings"])

    # PR head cannot tamper with custom blocklist_paths referenced by base .slopguard.yml.
    (repo / "custom-bl.json").write_text(
        json.dumps({"entries": [{"ecosystem": "pip", "name": "blocked-by-base"}]}), encoding="utf-8"
    )
    (repo / ".slopguard.yml").write_text("blocklist_paths: [custom-bl.json]\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "base-bl"], check=True)
    (repo / "custom-bl.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    (repo / "requirements.txt").write_text("requests==2.32\nblocked-by-base==0.1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "tamper-bl"], check=True)
    bl_out = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=RegistryClient(
                transport=lambda u, h, t: HttpResponse(
                    200, {}, b'{"releases":{"1":[{"upload_time_iso_8601":"2015-01-01T00:00:00Z"}]}}'
                ),
                max_retries=0,
            ),
            stdout=bl_out,
        )
        == 2
    )
    assert [(f["rule_id"], f["name"]) for f in json.loads(bl_out.getvalue())["findings"]] == [
        ("SG003", "blocked-by-base")
    ]

    # PRRT_kwDOTWRdAs7JPNsc: explicit repo-relative --policy in --base/--head mode must still load from --base.
    (repo / ".slopguard.yml").write_text("allowlists:\n  pip: [tampered-ok]\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("requests==2.32\ntampered-ok==0.1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "tamper-explicit-policy"], check=True)
    pol_out = io.StringIO()
    assert (
        main(
            [
                "--repo-root",
                str(repo),
                "--base",
                "HEAD~1",
                "--head",
                "HEAD",
                "--policy",
                ".slopguard.yml",
                "--format",
                "json",
            ],
            client=cl404,
            stdout=pol_out,
        )
        == 2
    )
    assert any(f["name"] == "tampered-ok" for f in json.loads(pol_out.getvalue())["findings"])

    # Absolute --policy inside repo_root must also load from --base; outside repo_root acts as operator override.
    pol_abs_out = io.StringIO()
    assert (
        main(
            [
                "--repo-root",
                str(repo),
                "--base",
                "HEAD~1",
                "--head",
                "HEAD",
                "--policy",
                str(repo / ".slopguard.yml"),
                "--format",
                "json",
            ],
            client=cl404,
            stdout=pol_abs_out,
        )
        == 2
    )
    assert any(f["name"] == "tampered-ok" for f in json.loads(pol_abs_out.getvalue())["findings"])

    ext_pol = tmp_path / "operator-policy.yml"
    ext_pol.write_text("allowlists:\n  pip: [tampered-ok]\n", encoding="utf-8")
    pol_ext_out = io.StringIO()
    assert (
        main(
            [
                "--repo-root",
                str(repo),
                "--base",
                "HEAD~1",
                "--head",
                "HEAD",
                "--policy",
                str(ext_pol),
                "--format",
                "json",
            ],
            client=cl404,
            stdout=pol_ext_out,
        )
        == 0
    )

    # CLI --base/--head wires base_reader so AST diff catches inline optional-dependencies table.
    (repo / "pyproject.toml").write_text('[project]\nname = "d"\ndependencies = []\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "py-base"], check=True)
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "d"\ndependencies = []\noptional-dependencies = { dev = ["ast-caught-pkg>=1.0"] }\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "py-opt"], check=True)
    ast_out = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=cl404,
            stdout=ast_out,
        )
        == 2
    )
    assert [f["name"] for f in json.loads(ast_out.getvalue())["findings"]] == ["ast-caught-pkg"]


def test_action_yml_security_and_hygiene() -> None:
    raw = (Path(__file__).resolve().parent.parent / "action.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert data["runs"]["using"] == "composite" and "pull-requests" not in raw
    assert "--require-hashes" in raw and "mktemp" in raw
    assert "${SLOPGUARD_DIR}/requirements.txt" in raw
    assert "requirements-ci.txt" not in raw
    assert "python3 -I -m pip install" in raw
    assert "--target" in raw and "SLOPGUARD_DEPS_DIR" in raw
    assert 'python3 -I "${SLOPGUARD_DIR}/__main__.py"' in raw
    assert '[ ! -L "$md_target" ]' in raw and 'rm -f "$md_target"' not in raw
    install_step = next(s for s in data["runs"]["steps"] if "pip install" in s.get("run", ""))
    assert install_step.get("working-directory") == "${{ github.action_path }}"
    req_path = Path(__file__).resolve().parent.parent / "requirements.txt"
    assert req_path.is_file()
    req_text = req_path.read_text(encoding="utf-8")
    assert "pyyaml==6.0.3" in req_text and "mypy" not in req_text and "coverage" not in req_text
    assert ("ht" + "tp://") not in raw and ("no" + "sonar") not in raw.lower()
    for step in data["runs"]["steps"]:
        if "uses" in step:
            ref = step["uses"].split("@", 1)[1]
            assert len(ref) == 40 and all(c in "0123456789abcdef" for c in ref)
        if "run" in step:
            assert "${{ inputs." not in step["run"]


def test_main_isolated_mode_blocks_repo_shadow_module(tmp_path: Path) -> None:
    (tmp_path / "json.py").write_text('raise RuntimeError("untrusted shadow module")\n', encoding="utf-8")
    entry = Path(__file__).resolve().parent.parent / "__main__.py"
    proc = subprocess.run(
        [sys.executable, "-I", str(entry), "--help"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "slopguard" in proc.stdout


def test_cli_refuses_symlink_output_and_scans_renamed_file(tmp_path: Path) -> None:
    cl404 = RegistryClient(transport=lambda u, h, t: HttpResponse(404, {}, b"{}"), max_retries=0)
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("keep", encoding="utf-8")

    repo = tmp_path / "repo"
    repo.mkdir()
    leaf_link = repo / "slopguard.json"
    leaf_link.symlink_to(victim)
    (repo / "requirements.txt").write_text("ghost-sym==1.0\n", encoding="utf-8")
    err1 = io.StringIO()
    assert main(["--repo-root", str(repo), "--full", "--output", str(leaf_link)], client=cl404, stderr=err1) == 1
    assert "symlink" in err1.getvalue().lower()
    assert victim.read_text(encoding="utf-8") == "keep"

    dir_link = repo / "linked_dir"
    dir_link.symlink_to(outside)
    err2 = io.StringIO()
    assert (
        main(["--repo-root", str(repo), "--full", "--output", str(dir_link / "new.json")], client=cl404, stderr=err2)
        == 1
    )
    assert "symlink" in err2.getvalue().lower()
    assert not (outside / "new.json").exists()

    # Pure rename notes.txt -> requirements.txt must still be scanned via --no-renames.
    for cmd in [
        ["init", "-q"],
        ["config", "user.email", "t@example.test"],
        ["config", "user.name", "T"],
    ]:
        subprocess.run(["git", "-C", str(repo), *cmd], check=True)
    leaf_link.unlink()
    dir_link.unlink()
    (repo / "requirements.txt").unlink()
    (repo / "notes.txt").write_text("phantom-renamed==1.0\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "notes"], check=True)
    subprocess.run(["git", "-C", str(repo), "mv", "notes.txt", "requirements.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "rename"], check=True)
    out = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=cl404,
            stdout=out,
        )
        == 2
    )
    assert [f["name"] for f in json.loads(out.getvalue())["findings"]] == ["phantom-renamed"]


def test_cli_git_diff_ignores_color_ui_always(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in [
        ["init", "-q"],
        ["config", "user.email", "t@example.test"],
        ["config", "user.name", "T"],
    ]:
        subprocess.run(["git", "-C", str(repo), *cmd], check=True)
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
    (repo / "requirements.txt").write_text("phantom-color-pkg==1.0\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "add dep"], check=True)

    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "color.ui")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")

    diff = _git_diff(repo, "HEAD~1", "HEAD")
    assert "\x1b" not in diff

    cl404 = RegistryClient(transport=lambda u, h, t: HttpResponse(404, {}, b"{}"), max_retries=0)
    out = io.StringIO()
    assert (
        main(
            ["--repo-root", str(repo), "--base", "HEAD~1", "--head", "HEAD", "--format", "json"],
            client=cl404,
            stdout=out,
        )
        == 2
    )
    assert [f["name"] for f in json.loads(out.getvalue())["findings"]] == ["phantom-color-pkg"]
