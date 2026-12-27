"""Tests for contract diff, blast radius, reporters, CLI, and real incubator scan (FR-10..FR-12)."""

import json
from pathlib import Path

from cli import main
from contracts import extract_callee_contract, load_manifest, load_workspace
from differ import compute_blast_radius, diff_contracts
from parser import parse_workflow_text
from reporters import format_diff_markdown, format_json, format_markdown, format_sarif, format_terminal


def _contract(text: str, cid: str = "org/central/.github/workflows/r-reusable.yml"):
    parsed = parse_workflow_text(text, path=".github/workflows/r-reusable.yml", repo="org/central")
    c = extract_callee_contract(parsed)
    assert c is not None
    c.id = cid
    return c


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_diff_breaking_additive_compatible_and_blast_radius(tmp_path: Path) -> None:
    base = _contract(
        "name: R\n"
        "on:\n"
        "  workflow_call:\n"
        "    inputs:\n"
        "      keep_opt:\n"
        "        type: string\n"
        "        required: false\n"
        "        default: a\n"
        "      to_req:\n"
        "        type: string\n"
        "        required: false\n"
        "      narrow:\n"
        "        type: string\n"
        "      dead_def:\n"
        "        type: string\n"
        "        required: true\n"
        "        default: old\n"
        "      old_in:\n"
        "        type: string\n"
        "    outputs:\n"
        "      out_a:\n"
        "        value: ${{ jobs.j.outputs.a }}\n"
        "    secrets:\n"
        "      OPT_SEC:\n"
        "        required: false\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  j:\n"
        "    runs-on: ubuntu-latest\n"
        "    outputs:\n"
        "      a: ${{ steps.s.outputs.a }}\n"
        "    steps:\n"
        "      - id: s\n"
        "        run: echo ok\n"
    )
    head = _contract(
        "name: R\n"
        "on:\n"
        "  workflow_call:\n"
        "    inputs:\n"
        "      keep_opt:\n"
        "        type: string\n"
        "        required: false\n"
        "        default: b\n"
        "      to_req:\n"
        "        type: string\n"
        "        required: true\n"
        "        default: still-breaking\n"
        "      new_req:\n"
        "        type: string\n"
        "        required: true\n"
        "        default: still-breaking\n"
        "      new_opt:\n"
        "        type: boolean\n"
        "        required: false\n"
        "      narrow:\n"
        "        type: boolean\n"
        "      dead_def:\n"
        "        type: string\n"
        "        required: true\n"
        "    outputs:\n"
        "      out_b:\n"
        "        value: ${{ jobs.j.outputs.a }}\n"
        "    secrets:\n"
        "      NEW_REQ_SEC:\n"
        "        required: true\n"
        "      NEW_OPT_SEC:\n"
        "        required: false\n"
        "permissions:\n"
        "  contents: write\n"
        "jobs:\n"
        "  j:\n"
        "    runs-on: ubuntu-latest\n"
        "    outputs:\n"
        "      a: ${{ steps.s.outputs.a }}\n"
        "    steps:\n"
        "      - id: s\n"
        "        run: echo ok\n"
    )
    result = diff_contracts({base.id: base}, {head.id: head})
    assert result.recommended_bump == "major"
    by_kind = {(c.kind, c.target, c.severity) for c in result.changes}
    assert ("input_removed", "inputs.old_in", "breaking") in by_kind
    assert ("input_added_required", "inputs.new_req", "breaking") in by_kind
    assert ("input_required_added", "inputs.to_req", "breaking") in by_kind
    assert ("input_type_narrowed", "inputs.narrow", "breaking") in by_kind
    assert ("output_removed", "outputs.out_a", "breaking") in by_kind
    assert ("secret_removed", "secrets.OPT_SEC", "breaking") in by_kind
    assert ("secret_added_required", "secrets.NEW_REQ_SEC", "breaking") in by_kind
    assert ("permission_increased", "permissions.contents", "breaking") in by_kind
    assert ("input_added_optional", "inputs.new_opt", "additive") in by_kind
    assert ("output_added", "outputs.out_b", "additive") in by_kind
    assert ("secret_added_optional", "secrets.NEW_OPT_SEC", "additive") in by_kind
    assert ("input_dead_default_removed", "inputs.dead_def", "compatible") in by_kind
    assert ("input_default_changed", "inputs.keep_opt", "compatible") in by_kind

    caller_a = tmp_path / "caller_a"
    caller_b = tmp_path / "caller_b"
    _write(
        caller_a / ".github/workflows/use.yml",
        (
            "name: Use\n"
            "on: push\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  j:\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@r/v1-stable\n"
            "    with:\n"
            "      old_in: x\n"
            "      dead_def: y\n"
            "    secrets:\n"
            "      OPT_SEC: ${{ secrets.OPT_SEC }}\n"
        ),
    )
    _write(
        caller_b / ".github/workflows/use.yml",
        (
            "name: Use\n"
            "on: push\n"
            "permissions:\n"
            "  contents: write\n"
            "jobs:\n"
            "  j:\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@r/v2-next\n"
            "    with:\n"
            "      dead_def: y\n"
            "      to_req: ok\n"
            "      new_req: ok\n"
            "    secrets: inherit\n"
        ),
    )
    manifest = tmp_path / "workflow-lab.yaml"
    manifest.write_text(f"repos:\n  org/a: {caller_a}\n  org/b: {caller_b}\n", encoding="utf-8")
    ws = load_workspace(load_manifest(manifest))
    result.impacts = compute_blast_radius(result.changes, ws.callers, affected_channel="r/v1-stable")
    assert any(
        i.repo == "org/a" and i.on_affected_channel is True and i.target == "secrets.OPT_SEC" for i in result.impacts
    )
    assert any(i.repo == "org/b" and i.on_affected_channel is False for i in result.impacts)

    md1 = format_diff_markdown(result)
    md2 = format_diff_markdown(result)
    assert md1 == md2
    assert "major" in md1


def test_patch_only_diff_removing_dead_default() -> None:
    base = _contract(
        "name: R\non:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n        required: true\n        default: x\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    head = _contract(
        "name: R\non:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n        required: true\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    res = diff_contracts({base.id: base}, {head.id: head})
    assert res.recommended_bump == "patch"


def test_reporters_are_deterministic_and_sarif_v210(tmp_path: Path, capsys) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/bad.yml",
        "name: Bad\non: push\npermissions: {}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo a: b\n",
    )
    code1 = main(["check", str(repo), "--format", "sarif"])
    out1 = capsys.readouterr().out
    code2 = main(["check", str(repo), "--format", "sarif"])
    out2 = capsys.readouterr().out
    assert code1 == 2 and code2 == 2
    assert out1 == out2
    sarif = json.loads(out1)
    assert sarif["version"] == "2.1.0"
    assert sarif["$schema"].startswith("https://")
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "workflow-lab"
    assert len(sarif["runs"][0]["results"]) >= 1

    code_json = main(["check", str(repo), "--format", "json"])
    json_out = capsys.readouterr().out
    assert code_json == 2
    parsed = json.loads(json_out)
    assert parsed["schema_version"] == "1.0"
    assert format_json(parsed) == json_out
    assert format_terminal([]) == "0 findings.\n"
    assert "WorkflowLab" in format_markdown([])
    assert "version" in format_sarif([])


def test_reporters_non_empty_and_cli_branches(tmp_path: Path, capsys) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/bad.yml",
        "name: Bad\non: push\npermissions: {}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n",
    )
    # Single-target --fail-on warning returns 2 on WL022 warning
    assert main(["check", str(repo), "--format", "terminal", "--fail-on", "warning"]) == 2
    term = capsys.readouterr().out
    assert "WL022" in term and "Summary:" in term

    assert main(["check", str(repo), "--format", "markdown", "--fail-on", "error"]) == 0
    md = capsys.readouterr().out
    assert "| warning |" in md and "WL022" in md

    # Extract in terminal and markdown formats + manifest mode
    wf = _write(
        repo / ".github/workflows/c-reusable.yml",
        "name: C\non:\n  workflow_call:\n    inputs:\n      x:\n        type: string\n        description: d1\n"
        "    outputs:\n      o:\n        value: ${{ jobs.j.outputs.o }}\n        description: od1\n"
        "    secrets:\n      S:\n        required: false\n        description: sd1\n"
        "permissions:\n  contents: write\n"
        "jobs:\n  j:\n    runs-on: [ubuntu-latest]\n    timeout-minutes: 5\n"
        "    outputs:\n      o: ${{ steps.s.outputs.o }}\n"
        "    steps:\n      - id: s\n        run: echo ok\n",
    )
    wf2 = _write(
        tmp_path / "c2-reusable.yml",
        "name: C\non:\n  workflow_call:\n    inputs:\n      x:\n        type: string\n        description: d2\n"
        "    outputs:\n      o:\n        value: ${{ jobs.j.outputs.o }}\n        description: od2\n"
        "    secrets:\n      S:\n        required: true\n        description: sd2\n"
        "permissions:\n  contents: read\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n"
        "    outputs:\n      o: ${{ steps.s.outputs.o }}\n"
        "    steps:\n      - id: s\n        run: echo ok\n",
    )
    assert main(["extract", str(wf), "--format", "terminal"]) == 0
    assert "1 callee contract" in capsys.readouterr().out
    assert main(["extract", str(wf), "--format", "markdown"]) == 0
    assert "Extracted Callee Contracts" in capsys.readouterr().out

    # Diff terminal, markdown, sarif, and --fail-on warning for additive changes
    assert main(["diff", str(wf), str(wf2), "--format", "terminal", "--fail-on", "breaking"]) == 2
    diff_term = capsys.readouterr().out
    assert "Recommended bump: major" in diff_term
    assert main(["diff", str(wf), str(wf2), "--format", "sarif", "--fail-on", "breaking"]) == 2
    assert '"2.1.0"' in capsys.readouterr().out
    assert main(["diff", str(wf), str(wf2), "--format", "markdown", "--fail-on", "breaking"]) == 2
    assert "Contract Diff" in capsys.readouterr().out

    # Invalid policy error returns exit code 1
    bad_pol = _write(tmp_path / "bad.yml", "max_timeout_minutes: -5\n")
    assert main(["check", str(repo), "--policy", str(bad_pol)]) == 1
    capsys.readouterr()

    # Check missing args returns exit code 1
    assert main(["check"]) == 1
    capsys.readouterr()

    # Callees flag mode works
    callees_dir = tmp_path / "callees"
    _write(
        callees_dir / ".github/workflows/x-reusable.yml",
        "name: X\non:\n  workflow_call: {}\npermissions: {}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    assert main(["check", str(repo), "--callees", str(callees_dir), "--callees-repo", "org/callees"]) == 0
    capsys.readouterr()

    # Diff with manifest blast radius
    caller_dir = tmp_path / "caller"
    _write(
        caller_dir / ".github/workflows/u.yml",
        "name: U\non: push\npermissions:\n  contents: read\njobs:\n  j:\n    uses: org/c/.github/workflows/c-reusable.yml@c/v1-stable\n",
    )
    manifest = _write(tmp_path / "m.yaml", f"repos:\n  org/u: {caller_dir}\n")
    base_repo = tmp_path / "base_repo"
    head_repo = tmp_path / "head_repo"
    _write(base_repo / ".github/workflows/c-reusable.yml", wf.read_text(encoding="utf-8"))
    _write(head_repo / ".github/workflows/c-reusable.yml", wf2.read_text(encoding="utf-8"))
    assert (
        main(
            [
                "diff",
                str(base_repo),
                str(head_repo),
                "--repo",
                "org/c",
                "--manifest",
                str(manifest),
                "--channel",
                "c/v1-stable",
                "--format",
                "terminal",
            ]
        )
        == 2
    )
    assert "Blast radius:" in capsys.readouterr().out


def test_cli_exit_codes_extract_check_diff(tmp_path: Path, capsys) -> None:
    assert main(["check", str(tmp_path / "does-not-exist")]) == 1
    capsys.readouterr()

    base_f = _write(
        tmp_path / "base.yml",
        "name: B\non:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    head_f = _write(
        tmp_path / "head.yml",
        "name: B\non:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n        required: true\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    assert main(["extract", str(base_f), "--format", "json"]) == 0
    extracted = json.loads(capsys.readouterr().out)
    assert "contracts" in extracted

    assert main(["diff", str(base_f), str(head_f), "--fail-on", "breaking", "--format", "json"]) == 2
    diff_out = json.loads(capsys.readouterr().out)
    assert diff_out["recommended_bump"] == "major"

    assert main(["diff", str(base_f), str(base_f), "--fail-on", "breaking"]) == 0
    capsys.readouterr()


def test_real_incubator_workflows_against_22_callee_fixture(tmp_path: Path) -> None:
    """Scan real .github/workflows/*.yml in incubator against 22 central callees: 0 errors."""
    repo_root = Path(__file__).resolve().parents[3]
    wf_dir = repo_root / ".github" / "workflows"
    assert wf_dir.is_dir(), f"Expected real workflows directory at {wf_dir}"

    dot_github = tmp_path / "dot-github"
    dot_github_private = tmp_path / "dot-github-private"

    # 18 central reusables in combsmith/.github
    github_callees: dict[str, tuple[dict[str, str], dict[str, str], dict[str, bool]]] = {
        "add-to-project-reusable.yml": (
            {"contents": "read"},
            {"project_id": "string", "project_url": "string", "agent_ref": "string"},
            {"INITIATIVES_APP_ID": True, "INITIATIVES_APP_PRIVATE_KEY": True},
        ),
        "agent-shield-reusable.yml": ({"contents": "read"}, {}, {}),
        "auto-rebase-reusable.yml": ({"contents": "write", "pull-requests": "write"}, {}, {}),
        "codeql-reusable.yml": ({"actions": "read", "contents": "read", "security-events": "write"}, {}, {}),
        "compliance-audit-reusable.yml": ({"contents": "read"}, {}, {}),
        "dependabot-automerge-reusable.yml": ({"contents": "read", "pull-requests": "read"}, {}, {}),
        "dependabot-rebase-reusable.yml": (
            {"contents": "write", "pull-requests": "write"},
            {},
            {"APP_ID": True, "APP_PRIVATE_KEY": True},
        ),
        "dependency-audit-reusable.yml": ({"contents": "read"}, {}, {}),
        "feature-ideation-reusable.yml": (
            {
                "contents": "read",
                "issues": "read",
                "pull-requests": "read",
                "discussions": "write",
                "id-token": "write",
                "actions": "read",
            },
            {
                "target_discussion": "string",
                "project_context": "string",
                "focus_area": "string",
                "research_depth": "string",
                "dry_run": "boolean",
                "enhance_backlog": "boolean",
            },
            {"CLAUDE_CODE_OAUTH_TOKEN": True},
        ),
        "fleet-monitor-reusable.yml": ({"contents": "read"}, {}, {}),
        "idea-triage-reusable.yml": ({"contents": "read"}, {}, {}),
        "initiative-planner-reusable.yml": ({"contents": "read"}, {}, {}),
        "nosonar-marker-gate-reusable.yml": ({"contents": "read"}, {}, {}),
        "persona-mention-reusable.yml": ({"contents": "read", "issues": "read", "pull-requests": "read"}, {}, {}),
        "pr-auto-review-reusable.yml": (
            {"pull-requests": "read", "checks": "read", "actions": "read"},
            {},
            {"GH_PAT_WORKFLOWS": True},
        ),
        "pr-review-mention-reusable.yml": ({"pull-requests": "write"}, {}, {}),
        "release-drafter-reusable.yml": ({"contents": "read"}, {}, {}),
        "standards-sync-reusable.yml": ({"contents": "read"}, {}, {}),
    }
    # 4 central reusables in combsmith/.github-private
    private_callees: dict[str, tuple[dict[str, str], dict[str, str], dict[str, bool]]] = {
        "ci-failure-analyst-reusable.yml": ({"contents": "read"}, {}, {}),
        "decision-brief-reusable.yml": (
            {},
            {"central_ref": "string", "discussion": "string", "max_briefs": "string"},
            {},
        ),
        "dev-lead-reusable.yml": (
            {
                "contents": "write",
                "pull-requests": "write",
                "issues": "write",
                "actions": "read",
                "checks": "read",
                "statuses": "read",
            },
            {"agent_ref": "string"},
            {},
        ),
        "persona-runner-reusable.yml": ({"contents": "read"}, {}, {}),
    }
    assert len(github_callees) == 18
    assert len(private_callees) == 4

    def _emit_callees(root: Path, mapping: dict[str, tuple[dict[str, str], dict[str, str], dict[str, bool]]]) -> None:
        for fname, (perms, inputs, secrets) in mapping.items():
            lines = ["name: Fixture", "on:", "  workflow_call:"]
            if inputs:
                lines.append("    inputs:")
                for k, t in inputs.items():
                    lines.extend([f"      {k}:", f"        type: {t}", "        required: false"])
            if secrets:
                lines.append("    secrets:")
                for k, req in secrets.items():
                    lines.extend([f"      {k}:", f"        required: {'true' if req else 'false'}"])
            if perms:
                lines.append("permissions:")
                for k, v in perms.items():
                    lines.append(f"  {k}: {v}")
            else:
                lines.append("permissions: {}")
            lines.extend(
                [
                    "jobs:",
                    "  run:",
                    "    runs-on: ubuntu-latest",
                    "    timeout-minutes: 10",
                    "    steps:",
                    "      - run: echo ok",
                ]
            )
            _write(root / ".github/workflows" / fname, "\n".join(lines) + "\n")

    _emit_callees(dot_github, github_callees)
    _emit_callees(dot_github_private, private_callees)

    manifest = tmp_path / "workflow-lab.yaml"
    manifest.write_text(
        f"repos:\n"
        f"  combsmith/.github: {dot_github}\n"
        f"  combsmith/.github-private: {dot_github_private}\n"
        f"  combsmith/incubator: {repo_root}\n",
        encoding="utf-8",
    )
    policy_path = tmp_path / ".workflow-lab.yml"
    policy_path.write_text(
        "ref_pattern: '^[a-z0-9-]+/v[0-9]+-(stable|next)$'\n"
        "disallow_refs: [main, master]\n"
        "paired_refs:\n"
        "  - input: central_ref\n"
        "    workflows: ['decision-brief.yml']\n"
        "  - input: agent_ref\n"
        "    workflows: ['dev-lead.yml', 'add-to-project.yml']\n"
        "enterprise_owners: [combsmith]\n",
        encoding="utf-8",
    )
    code = main(
        [
            "check",
            "--manifest",
            str(manifest),
            "--policy",
            str(policy_path),
            "--format",
            "json",
        ]
    )
    assert code == 0


def test_diff_wildcard_permissions_and_single_file_normalization_and_parse_error(tmp_path: Path, capsys) -> None:
    base = _contract(
        "name: R\non:\n  workflow_call: {}\npermissions: read-all\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    head = _contract(
        "name: R\non:\n  workflow_call: {}\npermissions:\n  contents: write\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    res = diff_contracts({base.id: base}, {head.id: head})
    assert res.recommended_bump == "major"
    assert any(c.kind == "permission_increased" and c.target == "permissions.contents" for c in res.changes)

    base_same = _contract(
        "name: R\non:\n  workflow_call: {}\npermissions: write-all\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    head_less = _contract(
        "name: R\non:\n  workflow_call: {}\npermissions:\n  contents: read\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    res_less = diff_contracts({base_same.id: base_same}, {head_less.id: head_less})
    assert res_less.recommended_bump == "patch"

    # Single-file diff with different filenames compares them instead of remove+add
    f_base = _write(
        tmp_path / "old_name.yml",
        "name: R\non:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    f_head = _write(
        tmp_path / "new_name.yml",
        "name: R\non:\n  workflow_call:\n    inputs:\n      a:\n        type: string\n        required: true\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    assert main(["diff", str(f_base), str(f_head), "--format", "json"]) == 2
    d_out = json.loads(capsys.readouterr().out)
    assert [c["kind"] for c in d_out["changes"]] == ["input_required_added"]

    # Broken YAML on either side of diff returns exit code 1 (ConfigError)
    f_bad = _write(tmp_path / "broken.yml", "jobs:\n  a: [unclosed\n")
    assert main(["diff", str(f_bad), str(f_head)]) == 1
    capsys.readouterr()


def test_markdown_newline_escaping_sarif_repo_and_policy_autodiscovery(tmp_path: Path, capsys) -> None:
    from parser import Diagnostic

    d = Diagnostic(
        rule_id="WL024",
        severity="error",
        message="line1\nline2\r\n|pipe",
        file=".github/workflows/a.yml",
        line=3,
        repo="org/app",
    )
    md = format_markdown([d])
    assert "\nline2" not in md and "\\|pipe" in md
    sarif = json.loads(format_sarif([d]))
    assert sarif["runs"][0]["results"][0]["properties"] == {"repo": "org/app"}

    repo = tmp_path / "repo"
    _write(repo / ".workflow-lab.yml", "require_top_level_permissions_empty: true\n")
    wf = _write(
        repo / ".github/workflows/p.yml",
        "name: P\non: push\npermissions:\n  contents: read\njobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    assert main(["check", str(wf), "--format", "json"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert any(f["rule_id"] == "WL026" for f in out["findings"])


def test_symlinked_policy_ignored_extract_valid_ref_false_and_single_file_canon_name(tmp_path: Path, capsys) -> None:
    # 1. Symlinked .workflow-lab.yml escaping repo root is ignored during auto-discovery
    outside_pol = _write(tmp_path / "outside.yml", "require_top_level_permissions_empty: true\n")
    repo = tmp_path / "pol_repo"
    wf = _write(
        repo / ".github/workflows/p.yml",
        "name: P\non: push\npermissions:\n  contents: read\njobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n      - run: echo ok\n",
    )
    (repo / ".workflow-lab.yml").symlink_to(outside_pol)
    assert main(["check", str(wf), "--format", "json"]) == 0
    capsys.readouterr()

    # 2. extract --format json marks nested output valid_ref=false when nested callee lacks ref_out
    central = tmp_path / "central"
    _write(
        central / ".github/workflows/leaf-reusable.yml",
        "name: Leaf\non:\n  workflow_call:\n    outputs:\n      ok:\n        value: ${{ jobs.j.outputs.x }}\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    outputs:\n      x: ${{ steps.s.outputs.x }}\n"
        "    steps:\n      - id: s\n        run: echo ok\n",
    )
    _write(
        central / ".github/workflows/outer-reusable.yml",
        "name: Outer\non:\n  workflow_call:\n    outputs:\n      bad:\n        value: ${{ jobs.sub.outputs.nope }}\n"
        "jobs:\n  sub:\n    uses: org/central/.github/workflows/leaf-reusable.yml@v1\n",
    )
    manifest = _write(tmp_path / "m_ext.yaml", f"repos:\n  org/central: {central}\n")
    main(["extract", str(central), "--manifest", str(manifest), "--format", "json"])
    ext = json.loads(capsys.readouterr().out)
    assert ext["contracts"]["org/central/.github/workflows/outer-reusable.yml"]["outputs"]["bad"]["valid_ref"] is False

    # 3. _canonical_single_file_path prefers head's name when head is under .github/workflows, else base's name
    from cli import _canonical_single_file_path

    base_wf = _write(tmp_path / "base_repo/.github/workflows/old.yml", "name: B\n")
    head_tmp = _write(tmp_path / "tmp_head.yml", "name: H\n")
    assert _canonical_single_file_path(base_wf, head_tmp) == ".github/workflows/old.yml"
    head_wf = _write(tmp_path / "head_repo/.github/workflows/new.yml", "name: H\n")
    assert _canonical_single_file_path(base_wf, head_wf) == ".github/workflows/new.yml"


def test_permission_increased_metadata_drives_blast_radius(tmp_path: Path) -> None:
    from contracts import CallerInvocation, parse_uses
    from differ import ContractChange

    # Verify diff_contracts populates metadata["req_level"]
    base = _contract(
        "name: R\non:\n  workflow_call: {}\npermissions:\n  contents: read\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    head = _contract(
        "name: R\non:\n  workflow_call: {}\npermissions:\n  contents: write\n"
        "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    diff = diff_contracts({base.id: base}, {head.id: head})
    perm_change = next(c for c in diff.changes if c.kind == "permission_increased")
    assert perm_change.metadata == {"req_level": "write"}
    assert perm_change.to_dict()["metadata"] == {"req_level": "write"}

    # Verify compute_blast_radius reads metadata["req_level"] rather than parsing message text
    custom = ContractChange(
        callee_id=base.id,
        kind="permission_increased",
        severity="breaking",
        bump="major",
        target="permissions.contents",
        message="upgraded without quoted level text",
        metadata={"req_level": "read"},
    )
    uses = f"{base.id}@v1"
    caller_ok = CallerInvocation(
        repo="org/ok",
        file=".github/workflows/c.yml",
        job_id="j",
        uses=uses,
        parsed_uses=parse_uses(uses),
        with_args={},
        secrets_mode="none",
        secrets_map={},
        effective_permissions={"contents": "read"},
        top_level_permissions={"contents": "read"},
        job_permissions=None,
        triggers=["push"],
        if_cond=None,
        run_name=None,
        line=1,
    )
    caller_missing = CallerInvocation(
        repo="org/miss",
        file=".github/workflows/c.yml",
        job_id="j",
        uses=uses,
        parsed_uses=parse_uses(uses),
        with_args={},
        secrets_mode="none",
        secrets_map={},
        effective_permissions={},
        top_level_permissions={},
        job_permissions=None,
        triggers=["push"],
        if_cond=None,
        run_name=None,
        line=1,
    )
    impacts = compute_blast_radius([custom], [caller_ok, caller_missing])
    assert [i.repo for i in impacts] == ["org/miss"]
    assert "contents: read" in impacts[0].reason


def test_check_relative_workflow_dirs_and_empty_target_exit_1(tmp_path: Path, monkeypatch, capsys) -> None:
    from contracts import discover_workflow_files

    r2 = tmp_path / "r2"
    _write(
        r2 / ".github/workflows/a.yml",
        (
            "name: A\n"
            "on: issues\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            '      - run: echo "${{ github.event.issue.title }}"\n'
        ),
    )

    monkeypatch.chdir(r2 / ".github" / "workflows")
    assert main(["check", "."]) == 2
    assert "WL024" in capsys.readouterr().out

    monkeypatch.chdir(r2 / ".github")
    assert main(["check", "workflows"]) == 2
    assert "WL024" in capsys.readouterr().out

    assert main(["check", "."]) == 2
    assert "WL024" in capsys.readouterr().out

    # Repo-root .workflow-lab.yml must be auto-discovered when running `check .` inside .github/workflows or .github.
    pol_repo = tmp_path / "pol_rel"
    _write(pol_repo / ".workflow-lab.yml", "require_top_level_permissions_empty: true\n")
    _write(
        pol_repo / ".github/workflows/p.yml",
        (
            "name: P\n"
            "on: push\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo ok\n"
        ),
    )
    monkeypatch.chdir(pol_repo / ".github" / "workflows")
    assert main(["check", ".", "--format", "json"]) == 2
    assert any(f["rule_id"] == "WL026" for f in json.loads(capsys.readouterr().out)["findings"])

    monkeypatch.chdir(pol_repo / ".github")
    assert main(["check", ".", "--format", "json"]) == 2
    assert any(f["rule_id"] == "WL026" for f in json.loads(capsys.readouterr().out)["findings"])

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert main(["check", str(empty_dir)]) == 1
    assert "No workflow files found" in capsys.readouterr().err

    empty_wf_repo = tmp_path / "empty_wf_repo"
    (empty_wf_repo / ".github" / "workflows").mkdir(parents=True)
    assert main(["check", str(empty_wf_repo)]) == 1
    assert "No workflow files found" in capsys.readouterr().err

    empty_manifest = _write(tmp_path / "empty_m.yaml", f"repos:\n  org/empty: {empty_dir}\n")
    assert main(["check", "--manifest", str(empty_manifest)]) == 1
    assert "No workflow files found" in capsys.readouterr().err

    outside = tmp_path / "outside"
    ext_dir = _write(outside / "wfs" / "e.yml", "name: E\non: push\n").parent
    esc = tmp_path / "esc"
    (esc / ".github").mkdir(parents=True)
    (esc / ".github" / "workflows").symlink_to(ext_dir)
    assert discover_workflow_files(esc / ".github") == []


def test_extract_with_manifest_targets_repo_and_resolves_nested_callees(tmp_path: Path, capsys) -> None:
    r6 = tmp_path / "r6"
    _write(
        r6 / ".github/workflows/leaf.yml",
        (
            "name: Leaf\n"
            "on:\n"
            "  workflow_call: {}\n"
            "permissions:\n"
            "  issues: write\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo ok\n"
        ),
    )
    _write(
        r6 / ".github/workflows/other-broken.yml",
        "name: BrokenOther\non:\n  workflow_call: {}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo a: b\n",
    )
    r7 = tmp_path / "r7"
    _write(
        r7 / ".github/workflows/b.yml",
        (
            "name: B\n"
            "on:\n"
            "  workflow_call: {}\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  sub:\n"
            "    uses: acme/other/.github/workflows/leaf.yml@v1\n"
        ),
    )
    m_yaml = _write(tmp_path / "m.yaml", f"repos:\n  acme/other: {r6}\n")

    assert main(["extract", str(r7), "--repo", "acme/central", "--manifest", str(m_yaml), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert list(payload["contracts"].keys()) == ["acme/central/.github/workflows/b.yml"]
    assert payload["contracts"]["acme/central/.github/workflows/b.yml"]["transitive_permissions"] == {
        "contents": "read",
        "issues": "write",
    }
    assert payload["diagnostics"] == []

    # Non-existent and empty targets must exit 1 even when --manifest is provided.
    assert main(["extract", str(tmp_path / "nonexistent"), "--manifest", str(m_yaml)]) == 1
    capsys.readouterr()

    empty_dir = tmp_path / "empty_ext"
    empty_dir.mkdir()
    assert main(["extract", str(empty_dir), "--manifest", str(m_yaml)]) == 1
    capsys.readouterr()

    # Without --repo and when target isn't in manifest, emit only target under empty key.
    assert main(["extract", str(r7), "--manifest", str(m_yaml), "--format", "json"]) == 0
    anon = json.loads(capsys.readouterr().out)
    assert list(anon["contracts"].keys()) == [".github/workflows/b.yml"]

    # Manifest colliding on empty key without --repo exits 1 cleanly.
    m_empty_key = _write(tmp_path / "m_empty.yaml", f"repos:\n  '': {r6}\n")
    assert main(["extract", str(r7), "--manifest", str(m_empty_key)]) == 1
    assert "empty repo key" in capsys.readouterr().err

    # Multiple manifest keys pointing to target without --repo exits 1 cleanly.
    m_dup_keys = _write(tmp_path / "m_dup.yaml", f"repos:\n  acme/one: {r7}\n  acme/two: {r7}\n")
    assert main(["extract", str(r7), "--manifest", str(m_dup_keys)]) == 1
    assert "Multiple manifest repo keys" in capsys.readouterr().err
