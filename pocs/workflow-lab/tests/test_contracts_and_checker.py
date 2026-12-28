"""Tests for contract extraction, nested graph checks, policy, and rules (FR-2..FR-9, FR-13)."""

from pathlib import Path

import pytest

from checker import Policy, check_workspace, load_policy
from contracts import ConfigError, load_manifest, load_workspace
from parser import parse_workflow_text


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _make_manifest(tmp_path: Path, repos: dict[str, Path]) -> Path:
    lines = ["repos:"]
    for name, path in repos.items():
        lines.append(f"  {name}: {path}")
    manifest = tmp_path / "workflow-lab.yaml"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def _callee_yaml(
    *,
    inputs: str = "",
    outputs: str = "",
    secrets: str = "",
    top_perms: str = "permissions: {}",
    job_perms: str = "",
    job_body: str | None = None,
) -> str:
    wc_parts = []
    if inputs:
        wc_parts.append(f"    inputs:\n{inputs}")
    if outputs:
        wc_parts.append(f"    outputs:\n{outputs}")
    if secrets:
        wc_parts.append(f"    secrets:\n{secrets}")
    wc_block = "  workflow_call:\n" + "\n".join(wc_parts) if wc_parts else "  workflow_call: {}"
    if job_body is None:
        perms_line = f"    permissions:\n{job_perms}\n" if job_perms else ""
        job_body = (
            "  run:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 10\n"
            f"{perms_line}"
            "    steps:\n"
            "      - run: echo ok\n"
        )
    return f"name: Callee\non:\n{wc_block}\n{top_perms}\njobs:\n{job_body}"


def test_input_required_even_with_default_dead_default_unknown_and_type_mismatch(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/r-reusable.yml",
        _callee_yaml(
            inputs=(
                "      req_with_default:\n"
                "        type: string\n"
                "        required: true\n"
                "        default: fallback\n"
                "      flag:\n"
                "        type: boolean\n"
                "        required: false\n"
                "      count:\n"
                "        type: number\n"
                "        required: false\n"
                "      label:\n"
                "        type: string\n"
                "        required: false\n"
            )
        ),
    )
    _write(
        caller / ".github/workflows/call.yml",
        (
            "name: Call\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  c:\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@r/v1-stable\n"
            "    with:\n"
            "      flag: 'not-a-bool'\n"
            "      count: 'not-a-num'\n"
            "      label: 42\n"
            "      bogus: hello\n"
        ),
    )
    manifest = _make_manifest(tmp_path, {"org/central": central, "org/caller": caller})
    ws = load_workspace(load_manifest(manifest))
    findings = check_workspace(ws)
    rules = {(f.rule_id, f.severity) for f in findings}
    assert ("WL011", "error") in rules  # missing required even with default
    assert ("WL025", "warning") in rules  # dead default on required: true
    assert ("WL013", "error") in rules  # unknown input
    assert sum(1 for f in findings if f.rule_id == "WL012") == 3


def test_dynamic_expression_widening_avoids_false_positives(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/r-reusable.yml",
        _callee_yaml(
            inputs=(
                "      dry_run:\n"
                "        type: boolean\n"
                "        required: true\n"
                "      target:\n"
                "        type: string\n"
                "        required: true\n"
                "      retries:\n"
                "        type: number\n"
                "        required: false\n"
                "      env_name:\n"
                "        type: string\n"
                "        required: false\n"
            )
        ),
    )
    _write(
        caller / ".github/workflows/call.yml",
        (
            "name: Call\n"
            "on: [push, workflow_dispatch]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  prep:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    outputs:\n"
            "      dry_run: ${{ steps.s.outputs.d }}\n"
            "    steps:\n"
            "      - id: s\n"
            "        run: echo d=true >> $GITHUB_OUTPUT\n"
            "  c:\n"
            "    needs: prep\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@r/v1-stable\n"
            "    with:\n"
            "      dry_run: ${{ fromJSON(needs.prep.outputs.dry_run) }}\n"
            "      target: ${{ needs.prep.outputs.target }}\n"
            "      retries: ${{ fromJSON(vars.RETRIES) }}\n"
            "      env_name: ${{ matrix.env }}\n"
        ),
    )
    manifest = _make_manifest(tmp_path, {"org/central": central, "org/caller": caller})
    findings = check_workspace(load_workspace(load_manifest(manifest)))
    assert [f for f in findings if f.severity == "error"] == []


def test_output_reference_validation(tmp_path: Path) -> None:
    central = tmp_path / "central"
    _write(
        central / ".github/workflows/out-reusable.yml",
        _callee_yaml(
            outputs=(
                "      good:\n"
                "        value: ${{ jobs.run.outputs.val }}\n"
                "      bad_key:\n"
                "        value: ${{ jobs.run.outputs.missing }}\n"
                "      bad_job:\n"
                "        value: ${{ jobs.nope.outputs.val }}\n"
            ),
            job_body=(
                "  run:\n"
                "    runs-on: ubuntu-latest\n"
                "    timeout-minutes: 5\n"
                "    outputs:\n"
                "      val: ${{ steps.s.outputs.v }}\n"
                "    steps:\n"
                "      - id: s\n"
                "        run: echo v=1 >> $GITHUB_OUTPUT\n"
            ),
        ),
    )
    manifest = _make_manifest(tmp_path, {"org/central": central})
    findings = check_workspace(load_workspace(load_manifest(manifest)))
    bad = [f for f in findings if f.rule_id == "WL004"]
    assert len(bad) == 2


def test_nested_chain_depth_5_passes_depth_10_passes_depth_11_fails_and_cycle_fails(tmp_path: Path) -> None:
    def _build_chain(base: Path, length: int) -> Path:
        for i in range(1, length + 1):
            if i < length:
                body = f"  call_next:\n    uses: org/c/.github/workflows/c{i + 1}-reusable.yml@v1\n"
                top_perms = "permissions:\n  contents: read\n  issues: write"
            else:
                body = None
                top_perms = "permissions:\n  contents: read\n  issues: write"
            _write(base / f".github/workflows/c{i}-reusable.yml", _callee_yaml(top_perms=top_perms, job_body=body))
        _write(
            base / ".github/workflows/entry.yml",
            (
                "name: Entry\n"
                "on: push\n"
                "permissions:\n"
                "  contents: read\n"
                "  issues: write\n"
                "jobs:\n"
                "  top:\n"
                "    uses: org/c/.github/workflows/c1-reusable.yml@v1\n"
            ),
        )
        return _make_manifest(base, {"org/c": base})

    ws5 = load_workspace(load_manifest(_build_chain(tmp_path / "d5", 5)))
    assert [f for f in check_workspace(ws5) if f.severity == "error"] == []
    assert ws5.callees["org/c/.github/workflows/c1-reusable.yml"].transitive_permissions == {
        "contents": "read",
        "issues": "write",
    }

    ws10 = load_workspace(load_manifest(_build_chain(tmp_path / "d10", 10)))
    assert [f for f in check_workspace(ws10) if f.severity == "error"] == []

    ws11 = load_workspace(load_manifest(_build_chain(tmp_path / "d11", 11)))
    assert any(f.rule_id == "WL015" for f in check_workspace(ws11))

    cyc = tmp_path / "cyc"
    _write(
        cyc / ".github/workflows/a-reusable.yml",
        _callee_yaml(job_body="  b:\n    uses: org/c/.github/workflows/b-reusable.yml@v1\n"),
    )
    _write(
        cyc / ".github/workflows/b-reusable.yml",
        _callee_yaml(job_body="  a:\n    uses: org/c/.github/workflows/a-reusable.yml@v1\n"),
    )
    ws_cyc = load_workspace(load_manifest(_make_manifest(cyc, {"org/c": cyc})))
    assert any(f.rule_id == "WL014" for f in check_workspace(ws_cyc))


def test_non_transitive_secrets_undeclared_cross_owner_inherit_and_transitive_perms(tmp_path: Path) -> None:
    org_a = tmp_path / "org_a"
    org_b = tmp_path / "org_b"
    _write(
        org_a / ".github/workflows/leaf-reusable.yml",
        _callee_yaml(
            secrets="      API_KEY:\n        required: true\n",
            top_perms="permissions:\n  discussions: write\n",
        ),
    )
    _write(
        org_a / ".github/workflows/mid-reusable.yml",
        _callee_yaml(
            secrets="      API_KEY:\n        required: true\n",
            top_perms="permissions:\n  contents: read\n",
            job_body=(
                "  call_leaf:\n"
                "    permissions:\n"
                "      contents: read\n"
                "      discussions: write\n"
                "    uses: org-a/repo/.github/workflows/leaf-reusable.yml@v1\n"
                # Intentionally forgets to forward API_KEY -> non-transitive error!
            ),
        ),
    )
    _write(
        org_b / ".github/workflows/caller.yml",
        (
            "name: Caller\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  call_mid:\n"
            "    uses: org-a/repo/.github/workflows/mid-reusable.yml@v1\n"
            "    permissions:\n"
            "      contents: write\n"
            "    secrets:\n"
            "      API_KEY: ${{ secrets.API_KEY }}\n"
            "      EXTRA: ${{ secrets.EXTRA }}\n"
            "  call_inherit:\n"
            "    uses: org-a/repo/.github/workflows/leaf-reusable.yml@v1\n"
            "    permissions:\n"
            "      discussions: write\n"
            "    secrets: inherit\n"
        ),
    )
    manifest = _make_manifest(tmp_path, {"org-a/repo": org_a, "org-b/app": org_b})
    ws = load_workspace(load_manifest(manifest))
    findings = check_workspace(ws)
    assert any(f.rule_id == "WL017" and "leaf-reusable.yml" in f.message or f.job == "call_leaf" for f in findings)
    assert any(f.rule_id == "WL018" and "EXTRA" in f.message for f in findings)
    assert any(f.rule_id == "WL019" for f in findings)
    assert any(f.rule_id == "WL020" and "discussions" in f.message for f in findings)

    # With enterprise_owners configured, cross-owner inherit passes!
    policy = Policy(enterprise_owners=frozenset({"org-a", "org-b"}))
    findings_ent = check_workspace(ws, policy=policy)
    assert not any(f.rule_id == "WL019" for f in findings_ent)


def test_paired_refs_and_ref_pattern(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/dev-lead-reusable.yml",
        _callee_yaml(inputs="      agent_ref:\n        type: string\n        required: true\n"),
    )
    _write(
        caller / ".github/workflows/dev-lead.yml",
        (
            "name: Dev Lead\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  run:\n"
            "    uses: org/central/.github/workflows/dev-lead-reusable.yml@main\n"
            "    with:\n"
            "      agent_ref: dev-lead/v1-stable\n"
        ),
    )
    policy_path = caller / ".workflow-lab.yml"
    _write(
        policy_path,
        (
            "ref_pattern: '^[a-z0-9-]+/v[0-9]+-(stable|next)$'\n"
            "disallow_refs: [main]\n"
            "paired_refs:\n"
            "  - input: agent_ref\n"
            "    workflows: ['dev-lead.yml']\n"
        ),
    )
    manifest = _make_manifest(tmp_path, {"org/central": central, "org/caller": caller})
    findings = check_workspace(load_workspace(load_manifest(manifest)), policy=load_policy(policy_path))
    wl021 = [f for f in findings if f.rule_id == "WL021"]
    assert len(wl021) >= 2


def test_issue_571_inputs_context_in_with_secrets_and_run_name(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/r-reusable.yml",
        _callee_yaml(
            inputs=(
                "      target:\n"
                "        type: string\n"
                "        required: false\n"
                "      flag:\n"
                "        type: boolean\n"
                "        required: false\n"
            ),
            secrets="      TOK:\n        required: false\n",
        ),
    )
    _write(
        caller / ".github/workflows/bad571.yml",
        (
            "name: Bad571\n"
            "run-name: 'Run ${{ inputs.target }}'\n"
            "on:\n"
            "  discussion:\n"
            "    types: [labeled]\n"
            "  workflow_dispatch:\n"
            "    inputs:\n"
            "      target:\n"
            "        type: string\n"
            "      flag:\n"
            "        type: boolean\n"
            "      tok:\n"
            "        type: string\n"
            "permissions: {}\n"
            "jobs:\n"
            "  c:\n"
            "    if: github.event_name == 'workflow_dispatch'\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@r/v1-stable\n"
            "    with:\n"
            "      target: ${{ inputs.target }}\n"
            "      flag: ${{ inputs.flag }}\n"
            "    secrets:\n"
            "      TOK: ${{ inputs.tok }}\n"
        ),
    )
    _write(
        caller / ".github/workflows/ok_dispatch.yml",
        (
            "name: OkDispatch\n"
            "run-name: 'Run ${{ inputs.target }}'\n"
            "on:\n"
            "  workflow_dispatch:\n"
            "    inputs:\n"
            "      target:\n"
            "        type: string\n"
            "permissions: {}\n"
            "jobs:\n"
            "  c:\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@r/v1-stable\n"
            "    with:\n"
            "      target: ${{ inputs.target }}\n"
        ),
    )
    manifest = _make_manifest(tmp_path, {"org/central": central, "org/caller": caller})
    findings = check_workspace(load_workspace(load_manifest(manifest)))
    wl023 = [f for f in findings if f.rule_id == "WL023"]
    assert len(wl023) == 4  # run-name, with.target, with.flag, secrets.TOK
    assert not any("ok_dispatch.yml" in f.file for f in wl023)
    target_finding = next(f for f in wl023 if "target" in f.message and "with" in f.message.lower())
    flag_finding = next(f for f in wl023 if "flag" in f.message)
    assert "github.event.inputs" in target_finding.hint
    assert "github.event.inputs" not in flag_finding.hint  # non-string callee input must not recommend it


def test_shell_injection_and_github_event_action_rules(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/safe_webhook.yml",
        (
            "name: Safe\n"
            "on: [pull_request, issues]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            '      - run: echo "${{ github.event.action }} ${{ github.event.number }} ${{ github.event.pull_request.number }}"\n'
        ),
    )
    _write(
        repo / ".github/workflows/multi_repo_dispatch.yml",
        (
            "name: Multi\n"
            "on: [pull_request, repository_dispatch]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            '      - run: echo "${{ github.event.action }} ${{ github.event.issue.title }}"\n'
        ),
    )
    _write(
        repo / ".github/workflows/standalone_callee.yml",
        (
            "name: CalleeAction\n"
            "on: workflow_call\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            '      - run: echo "${{ github.event.action }}"\n'
        ),
    )
    _write(
        repo / ".github/workflows/bad_uses.yml",
        ("name: BadUses\non: push\npermissions: {}\njobs:\n  j:\n    uses: actions/checkout@v4\n"),
    )
    manifest = _make_manifest(tmp_path, {"org/repo": repo})
    findings = check_workspace(load_workspace(load_manifest(manifest)))
    assert not any(f.file.endswith("safe_webhook.yml") for f in findings)
    assert any(f.file.endswith("multi_repo_dispatch.yml") and f.rule_id == "WL022" for f in findings)
    multi_inj = [f for f in findings if f.file.endswith("multi_repo_dispatch.yml") and f.rule_id == "WL024"]
    assert len(multi_inj) == 2
    assert any(
        f.file.endswith("standalone_callee.yml") and f.rule_id == "WL024" and f.severity == "error" for f in findings
    )
    assert any(f.file.endswith("bad_uses.yml") and f.rule_id == "WL010" for f in findings)


def test_policy_requires_reason_on_ignores_and_supports_suppression(tmp_path: Path) -> None:
    bad_pol = _write(
        tmp_path / "bad.yml",
        "ignores:\n  - file: '.github/workflows/a.yml'\n    rule: WL022\n",
    )
    with pytest.raises(ConfigError, match="reason"):
        load_policy(bad_pol)

    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/a.yml",
        (
            "name: A\n"
            "on: push\n"
            "permissions:\n"
            "  contents: read\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n"
            "      - run: echo ok\n"
        ),
    )
    pol = _write(
        repo / ".workflow-lab.yml",
        (
            "require_top_level_permissions_empty: true\n"
            "ignores:\n"
            "  - file: '.github/workflows/a.yml'\n"
            "    rule: WL022\n"
            "    reason: 'Legacy job migrating soon'\n"
        ),
    )
    manifest = _make_manifest(tmp_path, {"org/repo": repo})
    findings = check_workspace(load_workspace(load_manifest(manifest)), policy=load_policy(pol))
    assert not any(f.rule_id == "WL022" for f in findings)
    assert any(f.rule_id == "WL026" for f in findings)


def test_unresolved_nested_callee_flagged_unless_ignored(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/parent-reusable.yml",
        _callee_yaml(job_body="  sub:\n    uses: org/missing/.github/workflows/x-reusable.yml@v1\n"),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/repo": repo})))
    assert any(f.rule_id == "WL016" for f in check_workspace(ws))
    assert not any(f.rule_id == "WL016" for f in check_workspace(ws, policy=Policy(ignore_unresolved_callees=True)))


def test_policy_validation_errors_and_permissions_helpers(tmp_path: Path) -> None:
    from contracts import infer_arg_type, normalize_permissions, perm_missing, perm_union

    assert normalize_permissions("read-all") == {"__all__": "read"}
    assert normalize_permissions("write-all") == {"__all__": "write"}
    assert perm_missing({"__all__": "write"}, {"contents": "read"}) == []
    assert perm_missing({"__all__": "read"}, {"contents": "write"}) == [("contents", "write", "read")]
    assert perm_missing({"contents": "read"}, {"__all__": "write"}) == [("__all__", "write", "none")]
    assert perm_union({"contents": "read"}, {"contents": "write", "issues": "none"}) == {"contents": "write"}
    assert infer_arg_type(True) == "boolean"
    assert infer_arg_type(3) == "number"
    assert infer_arg_type(None) == "null"
    assert infer_arg_type("${{ true }}") == "boolean"
    assert infer_arg_type("${{ 42 }}") == "number"
    assert infer_arg_type("${{ 'hi' }}") == "string"
    assert infer_arg_type("prefix-${{ github.sha }}") == "string"
    assert infer_arg_type("${{ fromJSON(vars.X) }}") == "dynamic"

    for content in [
        "ref_pattern: '[unclosed'\n",
        "max_timeout_minutes: true\n",
        "rule_severity:\n  WL022: fatal\n",
        "ignores:\n  - file: ''\n    rule: WL022\n    reason: ok\n",
        "paired_refs:\n  - input: ''\n",
        "- not-a-mapping\n",
    ]:
        p = _write(tmp_path / f"pol_{abs(hash(content))}.yml", content)
        with pytest.raises(ConfigError):
            load_policy(p)


def test_parse_workflow_text_direct_contract_check() -> None:
    parsed = parse_workflow_text("name: Empty\non: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n", "a.yml")
    assert parsed.data is not None


def test_bracket_lookup_dynamic_index_and_bare_untrusted_refs(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/inj.yml",
        (
            "name: Inj\n"
            "on: [issues, workflow_dispatch]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo \"${{ github.event['issue']['title'] }}\"\n"
            '      - run: echo "${{ github.event.commits[0].message }}"\n'
            '      - run: echo "${{ toJSON(inputs) }}"\n'
            '      - run: echo "${{ toJSON(github.event) }}"\n'
            '      - run: echo "${{ github[env.KEY] }}"\n'
            '      - run: echo "${{ needs.prep-inputs.outputs.val }}"\n'
        ),
    )
    findings = check_workspace(load_workspace({"org/repo": repo}))
    errors = [f for f in findings if f.rule_id == "WL024" and f.severity == "error"]
    assert len(errors) == 5
    # `needs.prep-inputs.outputs.val` must only be a warning (not error for `inputs`)
    warns = [f for f in findings if f.rule_id == "WL024" and f.severity == "warning"]
    assert any("needs.prep-inputs.outputs.val" in f.message for f in warns)


def test_callee_reusable_job_permissions_and_empty_permissions_override(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/leaf-reusable.yml",
        _callee_yaml(top_perms="permissions:\n  discussions: write"),
    )
    _write(
        central / ".github/workflows/mid-reusable.yml",
        _callee_yaml(
            top_perms="permissions:\n  contents: read",
            job_body=(
                "  sub:\n"
                "    permissions:\n"
                "      issues: write\n"
                "    uses: org/central/.github/workflows/leaf-reusable.yml@v1\n"
            ),
        ),
    )
    _write(
        caller / ".github/workflows/call_empty.yml",
        (
            "name: CallEmpty\n"
            "on: push\n"
            "permissions:\n"
            "  issues: write\n"
            "  discussions: write\n"
            "jobs:\n"
            "  c:\n"
            "    permissions:\n"
            "    uses: org/central/.github/workflows/mid-reusable.yml@v1\n"
        ),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central, "org/caller": caller})))
    findings = check_workspace(ws)
    mid = ws.callees["org/central/.github/workflows/mid-reusable.yml"]
    assert mid.permissions == {"issues": "write"}
    assert mid.transitive_permissions == {"issues": "write", "discussions": "write"}
    # Empty `permissions:` (YAML None) overrides workflow-level permissions -> WL020!
    assert any(f.file.endswith("call_empty.yml") and f.rule_id == "WL020" and "issues" in f.message for f in findings)
    assert any(
        f.file.endswith("call_empty.yml") and f.rule_id == "WL020" and "discussions" in f.message for f in findings
    )


def test_manifest_traversal_symlink_and_discover_rules(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    trav_manifest = _write(bundle / "trav.yaml", "repos:\n  org/a: ../outside\n")
    with pytest.raises(ConfigError):
        load_manifest(trav_manifest)

    link = bundle / "escape"
    link.symlink_to(outside)
    sym_manifest = _write(bundle / "sym.yaml", "repos:\n  org/a: ./escape\n")
    with pytest.raises(ConfigError):
        load_manifest(sym_manifest)

    non_wf_root = tmp_path / "no_wf"
    _write(non_wf_root / "random.yml", "not: a workflow\n")
    from contracts import discover_workflow_files

    assert discover_workflow_files(non_wf_root) == []
    direct_wf = non_wf_root / ".github" / "workflows"
    _write(direct_wf / "a.yml", "name: A\non: push\n")
    assert discover_workflow_files(direct_wf) == [(direct_wf / "a.yml", ".github/workflows/a.yml")]

    # Symlink workflow file or symlinked .github/workflows escaping root must be skipped
    ext_wf = _write(outside / "escape.yml", "name: Esc\non: push\n")
    (direct_wf / "escape.yml").symlink_to(ext_wf)
    assert discover_workflow_files(non_wf_root) == [(direct_wf / "a.yml", ".github/workflows/a.yml")]
    esc_repo = tmp_path / "esc_repo"
    (esc_repo / ".github").mkdir(parents=True)
    ext_dir = _write(outside / "wfs" / "e.yml", "name: E\non: push\n").parent
    (esc_repo / ".github" / "workflows").symlink_to(ext_dir)
    assert discover_workflow_files(esc_repo) == []


def test_571_bracket_syntax_prep_inputs_and_nonempty_default_hint(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/r-reusable.yml",
        _callee_yaml(
            inputs=(
                "      with_def:\n"
                "        type: string\n"
                "        default: 'standard'\n"
                "      empty_def:\n"
                "        type: string\n"
                "        default: ''\n"
                "      raw_tok:\n"
                "        type: string\n"
            )
        ),
    )
    _write(
        caller / ".github/workflows/c.yml",
        (
            "name: C\n"
            "on: [push, workflow_dispatch]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  prep:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  call:\n"
            "    needs: prep\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@v1\n"
            "    with:\n"
            "      with_def: ${{ needs.prep-inputs.outputs.mode }}\n"
            "      empty_def: ${{ inputs['empty_def'] }}\n"
            "      raw_tok: ${{ toJSON(inputs) }}\n"
        ),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central, "org/caller": caller})))
    wl023 = [f for f in check_workspace(ws) if f.rule_id == "WL023"]
    assert not any("with_def" in f.message for f in wl023)
    empty_f = next(f for f in wl023 if "empty_def" in f.message)
    assert "github.event.inputs" in empty_f.hint
    assert any("raw_tok" in f.message for f in wl023)

    # Non-empty string default must NOT recommend github.event.inputs.*
    _write(
        caller / ".github/workflows/c2.yml",
        (
            "name: C2\n"
            "on: [push, workflow_dispatch]\n"
            "permissions: {}\n"
            "jobs:\n"
            "  call:\n"
            "    uses: org/central/.github/workflows/r-reusable.yml@v1\n"
            "    with:\n"
            "      with_def: ${{ inputs.with_def }}\n"
        ),
    )
    ws2 = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central, "org/caller": caller})))
    f_nonempty = next(f for f in check_workspace(ws2) if f.rule_id == "WL023" and f.file.endswith("c2.yml"))
    assert "github.event.inputs" not in f_nonempty.hint


def test_nested_callee_output_validation_wl004(tmp_path: Path) -> None:
    central = tmp_path / "central"
    _write(
        central / ".github/workflows/leaf-reusable.yml",
        _callee_yaml(
            outputs="      real_out:\n        value: ${{ jobs.run.outputs.x }}\n",
            job_body=(
                "  run:\n"
                "    runs-on: ubuntu-latest\n"
                "    timeout-minutes: 5\n"
                "    outputs:\n"
                "      x: ${{ steps.s.outputs.x }}\n"
                "    steps:\n"
                "      - id: s\n"
                "        run: echo x=1 >> $GITHUB_OUTPUT\n"
            ),
        ),
    )
    _write(
        central / ".github/workflows/outer-reusable.yml",
        _callee_yaml(
            outputs=(
                "      ok:\n"
                "        value: ${{ jobs.sub.outputs.real_out }}\n"
                "      bad:\n"
                "        value: ${{ jobs.sub.outputs.missing_out }}\n"
            ),
            job_body="  sub:\n    uses: org/central/.github/workflows/leaf-reusable.yml@v1\n",
        ),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central})))
    wl004 = [f for f in check_workspace(ws) if f.rule_id == "WL004"]
    assert len(wl004) == 1
    assert "bad" in wl004[0].message


def test_infer_arg_type_multi_expression_is_string() -> None:
    from contracts import infer_arg_type

    assert infer_arg_type("${{ a }}-${{ b }}") == "string"
    assert infer_arg_type("${{ format('{0}', '}}') }}") == "dynamic"


def test_policy_strict_validation_fullmatch_paired_missing_and_empty_owner_inherit(tmp_path: Path) -> None:
    for content in [
        "unknown_key: 123\n",
        "disallow_refs: main\n",
        "rule_severity: [bad]\n",
        "require_top_level_permissions_empty: 'yes'\n",
        "paired_refs:\n  - input: agent_ref\n    workflows: 'dev-lead.yml'\n",
    ]:
        p = _write(tmp_path / f"strict_{abs(hash(content))}.yml", content)
        with pytest.raises(ConfigError):
            load_policy(p)

    # Fullmatch ref_pattern, missing paired_ref input, and unknown caller_owner with enterprise_owners
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/dev-lead-reusable.yml",
        _callee_yaml(inputs="      agent_ref:\n        type: string\n        required: false\n"),
    )
    _write(
        caller / ".github/workflows/dev-lead.yml",
        (
            "name: DL\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  run:\n"
            "    uses: other/central/.github/workflows/dev-lead-reusable.yml@dev-lead/v1-stable-extra\n"
            "    secrets: inherit\n"
        ),
    )
    pol = _write(
        caller / ".workflow-lab.yml",
        (
            "ref_pattern: 'dev-lead/v[0-9]+-stable'\n"
            "enterprise_owners: [combsmith]\n"
            "paired_refs:\n"
            "  - input: agent_ref\n"
            "    workflows: ['dev-lead.yml']\n"
        ),
    )
    ws = load_workspace({"": caller, "other/central": central}, has_manifest=True)
    findings = check_workspace(ws, policy=load_policy(pol))
    wl021 = [f for f in findings if f.rule_id == "WL021"]
    assert len(wl021) == 2  # ref_pattern fullmatch + missing paired agent_ref
    assert any(f.rule_id == "WL019" for f in findings)


def test_universal_paired_ref_flags_missing_input_when_callee_declares_it(tmp_path: Path) -> None:
    central = tmp_path / "central"
    caller = tmp_path / "caller"
    _write(
        central / ".github/workflows/dev-lead-reusable.yml",
        _callee_yaml(inputs="      agent_ref:\n        type: string\n        required: false\n"),
    )
    _write(
        caller / ".github/workflows/dev-lead.yml",
        (
            "name: DL\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  run:\n"
            "    uses: other/central/.github/workflows/dev-lead-reusable.yml@dev-lead/v1-stable\n"
            "    secrets: inherit\n"
        ),
    )
    pol = _write(caller / ".workflow-lab.yml", "paired_refs:\n  - input: agent_ref\n")
    ws = load_workspace({"": caller, "other/central": central}, has_manifest=True)
    findings = check_workspace(ws, policy=load_policy(pol))
    assert any(f.rule_id == "WL021" and "Missing paired input" in f.message for f in findings)


def test_local_reusable_call_and_rule_severity_override(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/sub-reusable.yml",
        _callee_yaml(inputs="      msg:\n        type: string\n        required: true\n"),
    )
    _write(
        repo / ".github/workflows/caller.yml",
        (
            "name: Local\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  call_local:\n"
            "    uses: ./.github/workflows/sub-reusable.yml\n"
            "    with:\n"
            "      msg: hi\n"
        ),
    )
    pol = Policy(rule_severity={"WL025": "error"})
    ws = load_workspace({"org/repo": repo}, has_manifest=False)
    assert [f for f in check_workspace(ws, policy=pol) if f.severity == "error"] == []

    # Override WL022 warning -> error
    _write(
        repo / ".github/workflows/notimeout.yml",
        "name: NT\non: push\npermissions: {}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n",
    )
    ws2 = load_workspace({"org/repo": repo}, has_manifest=False)
    assert any(
        f.rule_id == "WL022" and f.severity == "error"
        for f in check_workspace(ws2, policy=Policy(rule_severity={"WL022": "error"}))
    )


def test_read_bounded_text_rejects_nul_byte_and_reads_valid_file(tmp_path: Path) -> None:
    from contracts import read_bounded_text

    with pytest.raises(ConfigError, match="NUL"):
        read_bounded_text(Path("bad\x00path.yml"))

    ok = _write(tmp_path / "ok.yml", "repos: {}\n")
    assert read_bounded_text(ok) == "repos: {}\n"


def test_expr_span_scanner_handles_escaped_braces_and_quotes_in_wl024_and_wl023(tmp_path: Path) -> None:
    from contracts import iter_expr_spans

    assert iter_expr_spans("echo ${{ format('it''s {{ok}} {0}', github.event.issue.title) }}") == [
        " format('it''s {{ok}} {0}', github.event.issue.title) "
    ]
    assert iter_expr_spans("echo ${{ unclosed") == []

    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/fmt_inj.yml",
        (
            "name: FmtInj\n"
            "on: [issues, push]\n"
            "run-name: \"${{ format('{{x}} {0}', inputs.tag) }}\"\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            '      - run: echo "${{ format(\'{{\\"title\\":\\"{0}\\"}}\', github.event.issue.title) }}"\n'
            '      - run: echo "${{ format(\'{{\\"title\\":\\"{{0}}\\"}}\', github.event.issue.body) }}"\n'
            "      - run: echo \"${{ format('it''s {{ok}} {0}', github.event.comment.body) }}\"\n"
            "      - run: echo \"${{ 'github.event.issue.title' }}\"\n"
        ),
    )
    findings = check_workspace(load_workspace({"org/repo": repo}))
    wl023 = [f for f in findings if f.rule_id == "WL023"]
    assert len(wl023) == 1
    assert "run-name" in wl023[0].message

    wl024_msgs = [f.message for f in findings if f.rule_id == "WL024" and f.severity == "error"]
    assert any("github.event.issue.title" in m for m in wl024_msgs)
    assert any("github.event.issue.body" in m for m in wl024_msgs)
    assert any("github.event.comment.body" in m for m in wl024_msgs)
    assert len(wl024_msgs) == 3


def test_wl024_catches_bare_github_and_wildcard_object_filters(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write(
        repo / ".github/workflows/a.yml",
        (
            "name: A\n"
            "on: issues\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo '${{ toJSON(github) }}'\n"
            '      - run: echo "${{ github.event.issue.body }}"\n'
            '      - run: echo "${{ github[env.KEY] }}"\n'
            '      - run: echo "${{ toJSON(github.*) }}"\n'
            '      - run: echo "${{ toJSON(github.event.*) }}"\n'
            "      - run: echo \"${{ join(github.*.issue.title, ' ') }}\"\n"
            '      - run: echo "${{ github.*[0] }}"\n'
            '      - run: echo "${{ github.event[0] }}"\n'
            '      - run: echo "${{ github.sha }}"\n'
            '      - run: echo "${{ steps.*.outputs.x }}"\n'
        ),
    )
    _write(
        repo / ".github/workflows/c.yml",
        (
            "name: C\n"
            "on: workflow_dispatch\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 5\n"
            "    steps:\n"
            "      - run: echo \"${{ join(inputs.*, ' ') }}\"\n"
            '      - run: echo "${{ inputs.x }}"\n'
        ),
    )
    findings = check_workspace(load_workspace({"org/repo": repo}))
    a_errors = [f for f in findings if f.file.endswith("a.yml") and f.rule_id == "WL024" and f.severity == "error"]
    a_msgs = [f.message for f in a_errors]
    assert "Raw '${{ github }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github.event.issue.body }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github[...] }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github.* }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github.event.* }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github.*.issue.title }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github.*[0] }}' interpolated in shell 'run:' block" in a_msgs
    assert "Raw '${{ github.event[0] }}' interpolated in shell 'run:' block" in a_msgs
    assert len(a_errors) == 8

    a_warns = [
        f.message for f in findings if f.file.endswith("a.yml") and f.rule_id == "WL024" and f.severity == "warning"
    ]
    assert any("steps.*" in m for m in a_warns)

    c_errors = [
        f.message for f in findings if f.file.endswith("c.yml") and f.rule_id == "WL024" and f.severity == "error"
    ]
    assert "Raw '${{ inputs.* }}' interpolated in shell 'run:' block" in c_errors
    assert "Raw '${{ inputs.x }}' interpolated in shell 'run:' block" in c_errors
    assert len(c_errors) == 2


def test_local_uses_with_ref_and_dot_owner_repo_emit_wl010(tmp_path: Path) -> None:
    from contracts import parse_uses

    for bad in [
        "./.github/workflows/x.yml@main",
        "./.github/workflows/b.yml@main",
        "../other/.github/workflows/b.yml",
        "../other/.github/workflows/b.yml@v1",
        "./a/../b.yml",
        "./.github//workflows/x.yml",
        "owner/repo/./.github/workflows/x.yml@v1",
        "org/./.github/workflows/b.yml@v1",
        "org/../.github/workflows/b.yml@v1",
        "./.github/workflows/b.yml",
    ]:
        if bad == "./.github/workflows/b.yml":
            assert parse_uses(bad) is not None
        else:
            assert parse_uses(bad) is None, f"Expected None for {bad}"

    ok_remote = parse_uses("combsmith/.github/.github/workflows/x.yml@v1")
    assert ok_remote is not None and ok_remote.kind == "remote"

    repo = tmp_path / "r7"
    _write(
        repo / ".github/workflows/b.yml",
        _callee_yaml(inputs="      x:\n        type: string\n        required: true\n"),
    )
    _write(
        repo / ".github/workflows/a.yml",
        (
            "name: A\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  call:\n"
            "    uses: ./.github/workflows/b.yml@main\n"
            "    with:\n"
            "      nope: 1\n"
        ),
    )
    findings = check_workspace(load_workspace({"org/r7": repo}, has_manifest=False))
    wl010 = [f for f in findings if f.rule_id == "WL010"]
    assert len(wl010) == 1
    assert "./.github/workflows/b.yml@main" in wl010[0].message


def test_wl022_allows_dynamic_expression_timeout_minutes_but_warns_invalid(tmp_path: Path) -> None:
    repo = tmp_path / "r3"
    _write(
        repo / ".github/workflows/dyn.yml",
        (
            "name: Dyn\n"
            "on:\n"
            "  workflow_call:\n"
            "    inputs:\n"
            "      t:\n"
            "        type: number\n"
            "        required: false\n"
            "        default: 5\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: ${{ inputs.t }}\n"
            "    steps:\n"
            "      - run: echo ok\n"
        ),
    )
    _write(
        repo / ".github/workflows/invalid_tm.yml",
        (
            "name: InvalidTm\n"
            "on: push\n"
            "permissions: {}\n"
            "jobs:\n"
            "  j_bool:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: true\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  j_str:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: '15'\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  j_zero:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 0\n"
            "    steps:\n"
            "      - run: echo ok\n"
            "  j_high:\n"
            "    runs-on: ubuntu-latest\n"
            "    timeout-minutes: 61\n"
            "    steps:\n"
            "      - run: echo ok\n"
        ),
    )
    findings = check_workspace(load_workspace({"org/r3": repo}, has_manifest=False))
    assert not any(f.file.endswith("dyn.yml") and f.rule_id == "WL022" for f in findings)
    bad_jobs = {f.job for f in findings if f.file.endswith("invalid_tm.yml") and f.rule_id == "WL022"}
    assert bad_jobs == {"j_bool", "j_str", "j_zero", "j_high"}


_TWO_JOBS = "".join(
    f"  {job}:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    outputs:\n      tag: x\n"
    "    steps:\n      - run: echo ok\n"
    for job in ("linux", "macos")
)


@pytest.mark.parametrize(
    ("value", "severity"),
    [
        ("${{ jobs.linux.outputs.tag || jobs.macos.outputs.tag }}", None),
        ("v${{ jobs.linux.outputs.tag }}", None),
        ("${{ jobs.linux.outputs.tag }}-${{ jobs.macos.outputs['tag'] }}", None),
        ("${{ format('{0}}}', jobs.linux.outputs.tag) }}", None),
        ("${{ format('jobs.nope.outputs.tag {0}', jobs.linux.outputs.tag) }}", None),
        ("${{ jobs.linux.result }}", None),
        ("${{ toJSON(jobs) }}", None),
        ("${{ join(jobs.*.result, ',') }}", None),
        ("${{ github.event['odd.key'] || jobs.linux.outputs.tag }}", None),
        ("${{ jobs.linux.outputs['missing.output'] }}", "error"),
        ("${{ jobs . linux [ 'outputs' ] [ 'tag' ] }}", None),
        ("${{ jobs.linux.outputs [ 'missing' ] }}", "error"),
        ("${{ jobs [ 'missing' ].outputs.tag }}", "error"),
        ("${{ jobs.linux . outputs . missing }}", "error"),
        ("${{ jobs.linux.outputs [ 'missing.output' ] }}", "error"),
        ("${{ jobs. }}", "error"),
        ("${{ jobs.linux. }}", "error"),
        ("${{ jobs.linux.outputs.tag || jobs.macos.outputs.missing }}", "error"),
        ("${{ jobs.nope.outputs.tag || jobs.linux.outputs.tag }}", "error"),
        ("v${{ jobs.linux.outputs.tag }}-${{ jobs.nope.result }}", "error"),
        ("${{ jobs.linux.output.tag }}", "error"),
        ("${{ jobs.linux.outputs.tag", "error"),
        ("${{ jobs.linux.outputs.tag }}-${{ jobs.macos", "error"),
        ("", "error"),
        ("static", "warning"),
        ("${{ github.sha }}", "warning"),
    ],
)
def test_compound_and_interpolated_output_values_wl004(tmp_path: Path, value: str, severity: str | None) -> None:
    central = tmp_path / "central"
    _write(
        central / ".github/workflows/out-reusable.yml",
        _callee_yaml(outputs=f'      tag:\n        value: "{value}"\n', job_body=_TWO_JOBS),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central})))
    got = [f.severity for f in check_workspace(ws) if f.rule_id == "WL004"]
    assert got == ([severity] if severity else [])


@pytest.mark.parametrize("line", ["value:", "value: null", "description: no value"])
def test_missing_output_value_stays_wl004_error(tmp_path: Path, line: str) -> None:
    central = tmp_path / "central"
    _write(
        central / ".github/workflows/out-reusable.yml",
        _callee_yaml(outputs=f"      tag:\n        {line}\n", job_body=_TWO_JOBS),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central})))
    assert [f.severity for f in check_workspace(ws) if f.rule_id == "WL004"] == ["error"]


def test_compound_output_checks_every_nested_callee_reference_wl004(tmp_path: Path) -> None:
    central = tmp_path / "central"
    _write(
        central / ".github/workflows/leaf-reusable.yml",
        _callee_yaml(outputs="      tag:\n        value: ${{ jobs.linux.outputs.tag }}\n", job_body=_TWO_JOBS),
    )
    _write(
        central / ".github/workflows/outer-reusable.yml",
        _callee_yaml(
            outputs=(
                "      ok:\n        value: ${{ jobs.a.outputs.tag || jobs.b.outputs.tag }}\n"
                "      bad:\n        value: ${{ jobs.a.outputs.tag || jobs.b.outputs.gone }}\n"
            ),
            job_body=(
                "  a:\n    uses: org/central/.github/workflows/leaf-reusable.yml@v1\n"
                "  b:\n    uses: org/central/.github/workflows/leaf-reusable.yml@v1\n"
            ),
        ),
    )
    ws = load_workspace(load_manifest(_make_manifest(tmp_path, {"org/central": central})))
    wl004 = [f for f in check_workspace(ws) if f.rule_id == "WL004"]
    assert [f.severity for f in wl004] == ["error"]
    assert "'bad'" in wl004[0].message
