"""Tests for Layer 1 workflow privilege-separation auditor (FR-1 through FR-3)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from workflow_audit import DEFAULT_AGENT_PATTERNS, audit_workflows, compute_effective_permissions, load_waivers

REPO_ROOT = Path(__file__).resolve().parents[3]


def _write(tmp_path: Path, name: str, content: str) -> Path:
    wf_dir = tmp_path / "workflows"
    wf_dir.mkdir(exist_ok=True)
    path = wf_dir / name
    path.write_text(content, encoding="utf-8")
    return path


def test_effective_permissions_replaces_never_unions() -> None:
    wf = {"permissions": {"contents": "write", "pull-requests": "write"}}
    assert compute_effective_permissions(wf, {"permissions": {"contents": "read"}}) == {"contents": "read"}
    assert compute_effective_permissions(wf, {"permissions": {}}) == {}
    assert compute_effective_permissions(wf, {}) == {"contents": "write", "pull-requests": "write"}
    write_all = compute_effective_permissions({}, {"permissions": "write-all"})
    assert write_all["contents"] == "write"
    assert write_all["id-token"] == "write"
    assert compute_effective_permissions({}, {}) == {"__default__": "default"}


def test_audits_both_yml_and_yaml_extensions(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "agent.yml",
        """
name: AgentYML
on: [issues]
permissions:
  contents: write
jobs:
  run-agent:
    runs-on: ubuntu-latest
    steps:
      - uses: anthropics/claude-code-action@abc
        with:
          claude_args: --allowedTools "Read"
""",
    )
    _write(
        tmp_path,
        "agent.yaml",
        """
name: AgentYAML
on: [issues]
permissions: {}
jobs:
  run-agent:
    runs-on: ubuntu-latest
    permissions:
      pull-requests: write
    uses: combsmith/.github/.github/workflows/pr-review-mention-reusable.yml@v1
    secrets: inherit
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert res.workflows_scanned == 2
    assert not res.ok
    by_wf = {(f.workflow, f.rule) for f in res.findings}
    assert ("agent.yml", "agent-write-permission") in by_wf
    assert ("agent.yaml", "agent-write-permission") in by_wf
    assert ("agent.yaml", "agent-write-secret") in by_wf


def test_restricted_job_needs_no_waiver_despite_workflow_write(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "restricted.yml",
        """
name: Restricted
on: [issues]
permissions:
  contents: write
  pull-requests: write
jobs:
  reader:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Grep"
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert res.ok
    assert not any(f.rule == "agent-write-permission" for f in res.findings)


def test_flags_pat_and_app_private_key_secrets(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "secrets.yml",
        """
name: Secrets
on: [workflow_dispatch]
permissions: {}
jobs:
  a:
    permissions:
      contents: read
    uses: combsmith/.github/.github/workflows/pr-auto-review-reusable.yml@v1
    secrets:
      GH_PAT_WORKFLOWS: ${{ secrets.GH_PAT_WORKFLOWS }}
  b:
    permissions:
      contents: read
    uses: combsmith/.github-private/.github/workflows/decision-brief-reusable.yml@v1
    secrets:
      MY_KEY: ${{ secrets.APP_PRIVATE_KEY }}
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    secret_jobs = {f.job for f in res.findings if f.rule == "agent-write-secret"}
    assert secret_jobs == {"a", "b"}


def test_split_trust_flags_writable_script_and_missing_clean_gate(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "split.yml",
        """
name: Split
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
      - uses: anthropics/claude-code-action@def
        with:
          allowed_non_write_users: "*"
          claude_args: --allowedTools "Bash(python3 pocs/demand-radar/analyst_check.py),Read,Write,Edit"
  poster:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      discussions: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: true
      - run: python3 post.py
      - run: python3 validate_gate.py
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    rules = {f.rule for f in res.findings}
    assert "split-trust-persist-credentials" in rules
    assert "split-trust-writable-script" in rules
    assert "split-trust-write-job" in rules
    wildcard = [f for f in res.findings if f.rule == "allowed-non-write-users-wildcard"]
    assert len(wildcard) == 1
    assert wildcard[0].severity == "warning"


def test_split_trust_allows_scoped_write_outside_script_path(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "safe_split.yml",
        """
name: SafeSplit
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Bash(python3 /opt/gates/check.py),Read,Write(output/**)"
  poster:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      discussions: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - name: Run gate check
        run: python3 /opt/gates/check.py
      - name: Post comment
        run: python3 /opt/gates/post.py
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert res.ok


def test_fr3_interpolation_prt_checkout_and_shared_cache(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "unsafe.yml",
        """
name: Unsafe
on:
  pull_request_target:
    types: [opened]
permissions: {}
jobs:
  pr_job:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - uses: actions/cache@def
        with:
          key: deps-linux-v1
          path: ~/.cache
      - run: echo "${{ github.event.pull_request.title }}"
  release:
    runs-on: ubuntu-latest
    permissions:
      packages: write
    steps:
      - uses: actions/cache@def
        with:
          key: deps-linux-v1
          path: ~/.cache
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    rules = {f.rule for f in res.findings}
    assert "unsafe-run-interpolation" in rules
    assert "prt-head-checkout" in rules
    assert "shared-untrusted-cache" in rules


def test_waiver_expiry_and_malformed_fail_closed(tmp_path: Path) -> None:
    expired = tmp_path / "expired.yml"
    expired.write_text(
        """
waivers:
  - id: w-exp
    workflow: dev-lead.yml
    job: dev-lead
    rule: agent-write-permission
    owner: don-petry
    reason: legacy stub
    ref: "https://github.com/combsmith/incubator/discussions/115"
    expires: "2026-01-01"
""",
        encoding="utf-8",
    )
    _, errs = load_waivers(expired, today=date(2026, 12, 26))
    assert any("Expired" in e for e in errs)

    malformed = tmp_path / "bad.yml"
    malformed.write_text(
        """
waivers:
  - id: w-bad
    workflow: dev-lead.yml
    rule: agent-write-permission
""",
        encoding="utf-8",
    )
    _, errs = load_waivers(malformed, today=date(2026, 12, 26))
    assert any("Malformed" in e for e in errs)

    _, missing_errs = load_waivers(tmp_path / "nope.yml", today=date(2026, 12, 26))
    assert missing_errs


def test_waiver_applies_to_matching_finding_and_real_repo_passes() -> None:
    wf_dir = REPO_ROOT / ".github" / "workflows"
    waivers_path = REPO_ROOT / ".github" / "agent-firewall-waivers.yml"
    res = audit_workflows(wf_dir, waivers_path=waivers_path, today=date(2026, 12, 26))
    assert res.errors == []
    assert res.ok, f"Unwaived errors: {[f for f in res.findings if f.severity == 'error' and not f.waived]}"
    assert res.waived_count >= 7
    assert any(
        f.workflow == "demand-radar-signal.yml" and f.rule == "split-trust-writable-script" and f.waived
        for f in res.findings
    )
    # Expired check against the real waivers file must fail
    future_res = audit_workflows(wf_dir, waivers_path=waivers_path, today=date(2028, 1, 1))
    assert not future_res.ok
    assert any("Expired" in e for e in future_res.errors)


def test_review_fixes_tools_transitive_secrets_cache_and_waiver_types(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "tools.yml",
        """
name: Tools
on:
  pull_request_target:
    types: [opened]
env:
  TOP_PAT: ${{ secrets.GH_PAT_WORKFLOWS }}
permissions:
  discussions: write
jobs:
  model:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
          ref: refs/pull/12/merge
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools="Read" --allowedTools="Bash(python3 -u ../evil.py),Bash(curl:*),Write(out/**),WebFetch"
      - run: echo "${{ toJSON(github.event.pull_request.title) }}"
  middle:
    needs: [model]
    runs-on: ubuntu-latest
    permissions: {}
    steps:
      - run: echo handoff
  poster:
    needs: [middle]
    runs-on: ubuntu-latest
    steps:
      - name: Checkout
        uses: actions/checkout@abc
        with:
          persist-credentials: false
      - name: Post comment
        run: python3 post.py
  pr_cache:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/cache@def
        with:
          key: ${{ runner.os }}-pip-${{ hashFiles('requirements.txt') }}
          path: ~/.cache
  release_cache:
    runs-on: ubuntu-latest
    permissions:
      packages: write
    steps:
      - uses: actions/cache@def
        with:
          key: ${{ runner.os }}-pip-${{ github.sha }}
          path: ~/.cache
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    rules = {f.rule for f in res.findings}
    assert "agent-write-secret" in rules
    assert "split-trust-writable-script" in rules
    assert "split-trust-tool-allowlist" in rules
    assert "split-trust-write-job" in rules
    assert "unsafe-run-interpolation" in rules
    assert "prt-head-checkout" in rules
    assert "shared-untrusted-cache" in rules

    # permissions: null and unknown value are non-read-only
    assert compute_effective_permissions({}, {"permissions": None}) == {"__default__": "invalid"}
    assert compute_effective_permissions({}, {"permissions": {"contents": "maintain"}}) == {"__default__": "invalid"}

    # Non-string / whitespace waiver fields fail closed
    bad_w = tmp_path / "bad_w.yml"
    bad_w.write_text(
        """
waivers:
  - id: 123
    workflow: dev-lead.yml
    job: dev-lead
    rule: agent-write-permission
    owner: "   "
    reason: ok
    ref: "#1"
    expires: "2027-06-30"
""",
        encoding="utf-8",
    )
    _, w_errs = load_waivers(bad_w, today=date(2026, 12, 26))
    assert any("Malformed" in e for e in w_errs)


def test_residual_format_interp_bash_suffix_inline_code_and_script_glob(tmp_path: Path) -> None:
    for idx, tools in enumerate(
        (
            "Read,Write(out/**),Bash(python3 out/evil.py:*)",
            "Read,Write(out/**),Bash(python3 -c 'print(1)')",
            "Read,Write(out/evil.py),Bash(python3 *.py)",
            "Read,Write(out/**),Bash(out/evil.py:*)",
        )
    ):
        _write(
            tmp_path,
            f"case{idx}.yml",
            f"""
name: Case{idx}
on: [workflow_dispatch]
permissions: {{}}
jobs:
  model:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "{tools}"
      - run: echo "${{{{ format('{{0}}', github.event.pull_request.title) }}}}"
""",
        )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    for idx in range(4):
        wf_rules = {f.rule for f in res.findings if f.workflow == f"case{idx}.yml"}
        if idx == 1:
            assert "split-trust-tool-allowlist" in wf_rules, f"Missing unrestricted-bash for case1: {wf_rules}"
        else:
            assert "split-trust-writable-script" in wf_rules, f"Missing script finding for case{idx}: {wf_rules}"
        assert "unsafe-run-interpolation" in wf_rules, f"Missing interp finding for case{idx}: {wf_rules}"


def test_combined_validate_and_post_step_requires_prior_validator(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "combined.yml",
        """
name: Combined
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Grep"
  poster:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      discussions: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - name: Validate and post comment
        run: python3 analyst_check.py && python3 post_signals.py
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert any(f.job == "poster" and f.rule == "split-trust-write-job" for f in res.findings)


def test_checkout_named_check_does_not_satisfy_validator_gate(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "fake_validator.yml",
        """
name: FakeValidator
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Grep"
  poster:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      discussions: write
    steps:
      - name: Check something
        uses: actions/checkout@abc
        with:
          persist-credentials: false
      - name: Post comment
        run: python3 post_signals.py
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert any(f.job == "poster" and f.rule == "split-trust-write-job" for f in res.findings)


def test_cycle3_validator_non_spoofable_missing_and_non_string_name(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "spoof_setup.yml",
        """
name: SpoofSetup
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Grep"
  no_validator_push:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - name: Check Python toolchain
        uses: actions/setup-python@xyz
      - name: 2026
        run: echo "Aggregate summary"
      - run: git push origin main
  no_validator_silent:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - name: 2026
        run: echo "custom step"
  gh_merge_no_validator:
    needs: [analyst]
    runs-on: ubuntu-latest
    permissions:
      pull-requests: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: gh pr merge 12 --squash
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert res.errors == []
    flagged = {f.job for f in res.findings if f.rule == "split-trust-write-job"}
    assert flagged == {"no_validator_push", "no_validator_silent", "gh_merge_no_validator"}


def test_cycle3_secrets_services_tools_flags_waiver_pin_and_extensible_agents(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "secrets_and_tools.yml",
        """
name: SecretsTools
on: [workflow_run]
permissions: {}
jobs:
  a:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    container:
      image: python:3.11
      credentials:
        password: ${{ secrets['gh_pat_container'] }}
    services:
      db:
        image: postgres:16
        env:
          DB_TOKEN: ${{ secrets.gh_pat_service }}
        credentials:
          password: ${{ secrets.app_private_key }}
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
          ref: ${{ github.event.workflow_run.head_sha }}
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read" "Bash(bash:*)" --dangerously-skip-permissions --permission-mode bypassPermissions
      - run: |
          echo "${{ toJSON(secrets) }}" && gh pr checkout 5
      - uses: actions/github-script@abc
        with:
          script: |
            console.log("${{ github.head_ref }}", "${{ github.event['issue'] }}")
  b:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read BogusTool"
  e:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Write(out/**),Bash(python3 /home/runner/work/org/repo/out/x.py)"
""",
    )
    res = audit_workflows(
        tmp_path / "workflows",
        agent_patterns=(*DEFAULT_AGENT_PATTERNS, "custom-vendor/my-agent"),
        today=date(2026, 12, 26),
    )
    assert res.errors == []
    a_secrets = {d for f in res.findings if f.job == "a" and f.rule == "agent-write-secret" for d in f.details}
    assert {"gh_pat_container", "gh_pat_service", "app_private_key", "toJSON(secrets)"}.issubset(a_secrets)
    a_tools = {d for f in res.findings if f.job == "a" and f.rule == "split-trust-tool-allowlist" for d in f.details}
    assert "unrestricted-bash:Bash(bash:*)" in a_tools
    assert "flag:--dangerously-skip-permissions" in a_tools
    assert "flag:bypassPermissions" in a_tools
    b_tools = {d for f in res.findings if f.job == "b" and f.rule == "split-trust-tool-allowlist" for d in f.details}
    assert "unknown:BogusTool" in b_tools
    assert any(f.job == "a" and f.rule == "unsafe-run-interpolation" for f in res.findings)
    assert any(f.job == "a" and f.rule == "prt-head-checkout" for f in res.findings)
    assert any(f.job == "e" and f.rule == "split-trust-writable-script" for f in res.findings)

    _write(
        tmp_path,
        "ext_agents.yml",
        """
name: ExtAgents
on: [workflow_dispatch]
permissions: {}
jobs:
  cli_job:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - run: claude -p "hi"
  custom_job:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: custom-vendor/my-agent@v1
""",
    )
    res2 = audit_workflows(tmp_path / "workflows", agent_patterns=("custom-vendor/my-agent",), today=date(2026, 12, 26))
    ext_jobs = {f.job for f in res2.findings if f.rule == "agent-write-permission"}
    assert {"cli_job", "custom_job"}.issubset(ext_jobs)

    # Scope-pinned waiver rejects unapproved extra permission scope & missing accepted list
    _write(
        tmp_path,
        "scoped.yml",
        """
name: Scoped
on: [workflow_dispatch]
permissions: {}
jobs:
  dev:
    permissions:
      contents: write
      pull-requests: write
    uses: combsmith/.github-private/.github/workflows/dev-lead-reusable.yml@v1
""",
    )
    pin_waiver = tmp_path / "pin.yml"
    pin_waiver.write_text(
        """
waivers:
  - id: w-pin
    workflow: scoped.yml
    job: dev
    rule: agent-write-permission
    owner: don-petry
    reason: only contents
    ref: "https://github.com/combsmith/incubator/discussions/115"
    expires: "2027-06-30"
    accepted:
      - contents
""",
        encoding="utf-8",
    )
    res_pin = audit_workflows(tmp_path / "workflows", waivers_path=pin_waiver, today=date(2026, 12, 26))
    scoped_findings = [f for f in res_pin.findings if f.workflow == "scoped.yml" and f.rule == "agent-write-permission"]
    assert len(scoped_findings) == 1
    assert scoped_findings[0].waived is False

    # Waiver with wrong relative directory path does NOT match basename collision
    wrong_path_waiver = tmp_path / "wrong_path.yml"
    wrong_path_waiver.write_text(
        """
waivers:
  - id: w-wrong
    workflow: other/scoped.yml
    job: dev
    rule: agent-write-permission
    owner: don-petry
    reason: wrong dir
    ref: "https://github.com/combsmith/incubator/discussions/115"
    expires: "2027-06-30"
    accepted:
      - contents
      - pull-requests
""",
        encoding="utf-8",
    )
    res_wrong = audit_workflows(tmp_path / "workflows", waivers_path=wrong_path_waiver, today=date(2026, 12, 26))
    wrong_findings = [
        f for f in res_wrong.findings if f.workflow == "scoped.yml" and f.rule == "agent-write-permission"
    ]
    assert wrong_findings[0].waived is False

    # Missing accepted list on scope-pinned rule fails closed
    no_acc = tmp_path / "no_acc.yml"
    no_acc.write_text(
        """
waivers:
  - id: w-noacc
    workflow: scoped.yml
    job: dev
    rule: agent-write-permission
    owner: don-petry
    reason: unpinned
    ref: "https://github.com/combsmith/incubator/discussions/115"
    expires: "2027-06-30"
""",
        encoding="utf-8",
    )
    _, errs = load_waivers(no_acc, today=date(2026, 12, 26))
    assert any("accepted" in e for e in errs)


def test_codeant_bracket_multiline_cli_echo_validator_cli_tools_and_restore_keys(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "codeant_cases.yml",
        """
name: CodeAntCases
on: [pull_request]
permissions: {}
jobs:
  bracket_interp:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - run: |
          echo "${{ github['event'].pull_request.title }}"
          echo "${{ github['head_ref'] }}"
      - uses: actions/cache@def
        with:
          key: unique-pr-key-1
          path: ~/.cache
  multiline_cli:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - run: |
          echo "setup"
          env FOO=bar claude --dangerously-skip-permissions -p "fix"
  echo_validator_target:
    needs: [multiline_cli]
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: echo check && printf "gate"
      - run: gh api repos/o/r/issues -f body=hi
  release_restore_cache:
    runs-on: ubuntu-latest
    permissions:
      packages: write
    steps:
      - uses: actions/cache@def
        with:
          key: release-only-key-v2
          restore-keys: |
            unique-pr-key-
          path: ~/.cache
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert res.errors == []
    assert any(f.job == "bracket_interp" and f.rule == "unsafe-run-interpolation" for f in res.findings)
    assert any(f.job == "multiline_cli" and f.rule == "agent-write-permission" for f in res.findings)
    cli_tools = {
        d
        for f in res.findings
        if f.job == "multiline_cli" and f.rule == "split-trust-tool-allowlist"
        for d in f.details
    }
    assert "flag:--dangerously-skip-permissions" in cli_tools
    assert any(f.job == "echo_validator_target" and f.rule == "split-trust-write-job" for f in res.findings)
    assert any(f.job == "release_restore_cache" and f.rule == "shared-untrusted-cache" for f in res.findings)


def test_coderabbit_waiver_pin_paths_malformed_http_validator_refs_and_cross_file_cache(tmp_path: Path) -> None:
    # 1. split-trust-writable-script is scope-pinned: extra unapproved script stays unwaived error
    _write(
        tmp_path,
        "demand-radar-signal.yml",
        """
name: DR
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Write(out/**),Bash(python3 pocs/demand-radar/analyst_check.py),Bash(python3 pocs/demand-radar/evil.py)"
""",
    )
    pin_waiver = tmp_path / "script_pin.yml"
    pin_waiver.write_text(
        """
waivers:
  - id: w-script
    workflow: demand-radar-signal.yml
    job: analyst
    rule: split-trust-writable-script
    owner: don-petry
    reason: pin only analyst_check.py
    ref: "https://github.com/combsmith/incubator/discussions/115"
    expires: "2027-06-30"
    accepted:
      - "pocs/demand-radar/analyst_check.py"
""",
        encoding="utf-8",
    )
    # Use out/** vs pocs/demand-radar/ — give unscoped Write so both scripts are writable
    _write(
        tmp_path,
        "demand-radar-signal.yml",
        """
name: DR
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Write,Bash(python3 pocs/demand-radar/analyst_check.py),Bash(python3 pocs/demand-radar/evil.py)"
""",
    )
    res_pin = audit_workflows(tmp_path / "workflows", waivers_path=pin_waiver, today=date(2026, 12, 26))
    script_findings = {
        f.details[0]: f.waived
        for f in res_pin.findings
        if f.workflow == "demand-radar-signal.yml" and f.rule == "split-trust-writable-script"
    }
    assert script_findings == {
        "pocs/demand-radar/analyst_check.py": True,
        "pocs/demand-radar/evil.py": False,
    }

    # 2. Absolute CLI agent path, absolute interpreter path, malformed steps/needs, curl/wget implicit POST,
    #    inline comment validator spoof, skipped/continue-on-error validator/checkout, bracket checkout ref
    _write(
        tmp_path,
        "hardening.yml",
        """
name: Hardening
on:
  pull_request_target:
    types: [opened]
permissions: {}
jobs:
  abs_cli:
    runs-on: ubuntu-latest
    permissions: write-all
    steps:
      - run: /usr/local/bin/claude -p "hi"
  abs_interp:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
          ref: ${{ github['event'].pull_request.head.sha }}
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Write(output/**),Bash(/usr/bin/python3 output/payload.py),Bash(/usr/bin/python3:*)"
  curl_post_after_fake_val:
    needs: [abs_interp]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: python3 --version # check
      - run: curl --data @body.json https://api.github.test/repos/o/r/issues/1/comments
  curl_safe_flags_then_val:
    needs: [abs_interp]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: python3 /opt/gates/analyst_check.py
      - run: curl -f -D headers.txt https://api.github.test/status
      - run: wget --post-data="x=1" https://api.github.test/issues
  skipped_validator:
    needs: [abs_interp]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - if: false
        run: python3 /opt/gates/analyst_check.py
      - run: curl -d @body.json https://api.github.test/issues
  coe_validator:
    needs: [abs_interp]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - continue-on-error: true
        run: python3 /opt/gates/analyst_check.py
      - run: curl -F file=@x https://api.github.test/issues
  skipped_checkout:
    needs: [abs_interp]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - if: false
        uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: python3 /opt/gates/analyst_check.py
      - run: python3 /opt/gates/post.py
  good_gate_after_skipped:
    needs: [abs_interp]
    runs-on: ubuntu-latest
    permissions:
      issues: write
    steps:
      - if: success()
        uses: actions/checkout@abc
        with:
          persist-credentials: false
      - if: false
        run: python3 /opt/gates/analyst_check.py
      - run: python3 /opt/gates/validate_gate.py
      - run: curl --json '{}' https://api.github.test/issues
""",
    )
    _write(
        tmp_path,
        "malformed_types.yml",
        """
name: BadTypes
on: [workflow_dispatch]
permissions: {}
jobs:
  bad_steps:
    runs-on: ubuntu-latest
    steps: 7
  bad_needs:
    runs-on: ubuntu-latest
    needs: 7
    steps:
      - run: echo ok
""",
    )
    _write(
        tmp_path,
        "cache_pr.yml",
        """
name: CachePR
on: [pull_request]
permissions: {}
jobs:
  pr_job:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/cache@def
        with:
          key: cross-file-pip-${{ hashFiles('requirements.txt') }}
          path: ~/.cache
""",
    )
    _write(
        tmp_path,
        "cache_rel.yml",
        """
name: CacheRel
on: [push]
permissions: {}
jobs:
  release:
    runs-on: ubuntu-latest
    permissions:
      packages: write
    steps:
      - uses: actions/cache@def
        with:
          key: cross-file-pip-${{ github.sha }}
          path: ~/.cache
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    assert any("bad_steps" in e and "steps" in e for e in res.errors)
    assert any("bad_needs" in e and "needs" in e for e in res.errors)
    assert any(f.job == "abs_cli" and f.rule == "agent-write-permission" for f in res.findings)
    assert any(f.job == "abs_interp" and f.rule == "prt-head-checkout" for f in res.findings)
    assert any(
        f.job == "abs_interp" and f.rule == "split-trust-writable-script" and "output/payload.py" in f.details
        for f in res.findings
    )
    assert any(
        f.job == "abs_interp"
        and f.rule == "split-trust-tool-allowlist"
        and any("/usr/bin/python3:*" in d for d in f.details)
        for f in res.findings
    )
    flagged_write_jobs = {
        f.job for f in res.findings if f.workflow == "hardening.yml" and f.rule == "split-trust-write-job"
    }
    assert "curl_post_after_fake_val" in flagged_write_jobs
    assert "skipped_validator" in flagged_write_jobs
    assert "coe_validator" in flagged_write_jobs
    assert "skipped_checkout" in flagged_write_jobs
    assert "curl_safe_flags_then_val" not in flagged_write_jobs
    assert "good_gate_after_skipped" not in flagged_write_jobs
    assert any(
        f.workflow == "cache_rel.yml"
        and f.job == "release"
        and f.rule == "shared-untrusted-cache"
        and "cache_pr.yml:pr_job" in f.message
        for f in res.findings
    )


def test_real_repo_waivers_valid_for_current_date() -> None:
    wf_dir = REPO_ROOT / ".github" / "workflows"
    waivers_path = REPO_ROOT / ".github" / "agent-firewall-waivers.yml"
    res = audit_workflows(wf_dir, waivers_path=waivers_path, today=None)
    assert res.errors == []
    assert res.ok, f"Unwaived errors today: {[f for f in res.findings if f.severity == 'error' and not f.waived]}"


def test_cascade_cycle1_validator_errexit_and_pre_validator_writers(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "val_bypass.yml",
        """
name: ValBypass
on: [workflow_dispatch]
permissions: {}
jobs:
  analyst:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Grep"
  or_true:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: python3 validate_gate.py || true
      - run: python3 post.py
  true_or:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: true || python3 validate_gate.py
      - run: python3 post.py
  backgrounded:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: python3 validate_gate.py &
      - run: python3 post.py
  set_plus_e:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: |
          set +e
          python3 validate_gate.py
      - run: python3 post.py
  custom_shell:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - shell: bash {0}
        run: python3 validate_gate.py
      - run: python3 post.py
  audit_mode_action:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: ./pocs/agent-firewall
        with:
          command: scan-payload
          mode: audit
      - run: python3 post.py
  eval_cmd_action:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: ./pocs/agent-firewall
        with:
          command: eval
      - run: python3 post.py
  pre_val_script:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: actions/github-script@abc
        with:
          script: console.log("sneaky")
      - run: python3 validate_gate.py
      - run: python3 post.py
  pre_val_clustered_curl:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - run: |
          curl -sd @body.json \
            https://api.github.test/issues
      - run: python3 validate_gate.py
  good_enforce_action:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: Actions/Checkout@abc
        with:
          persist-credentials: false
      - uses: actions/setup-python@xyz
      - uses: ./pocs/agent-firewall
        with:
          command: scan-payload
          mode: enforce
      - run: python3 post.py
  bad_case_checkout_missing_pc:
    needs: [analyst]
    permissions:
      issues: write
    steps:
      - uses: Actions/Checkout@abc
      - run: python3 validate_gate.py
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    flagged = {f.job for f in res.findings if f.rule == "split-trust-write-job"}
    for job in (
        "or_true",
        "true_or",
        "backgrounded",
        "set_plus_e",
        "custom_shell",
        "audit_mode_action",
        "eval_cmd_action",
        "pre_val_script",
        "pre_val_clustered_curl",
        "bad_case_checkout_missing_pc",
    ):
        assert job in flagged, f"Expected split-trust-write-job on {job}, got {flagged}"
    assert "good_enforce_action" not in flagged


def test_cascade_cycle1_cli_wrappers_bash_wildcards_write_scopes_settings_and_fr3(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "cli_wrappers.yml",
        """
name: CliWrappers
on:
  pull_request_target:
    types: [opened]
permissions: {}
jobs:
  subst:
    permissions: write-all
    steps:
      - run: RESULT=$(claude -p "hi")
  npx_pkg:
    permissions: write-all
    steps:
      - run: npx @anthropic-ai/claude-code -p "hi"
  npx_yes:
    permissions: write-all
    steps:
      - run: npx -y claude -p "hi"
  timeout_wrap:
    permissions: write-all
    steps:
      - run: timeout 600 claude -p "hi"
  sudo_wrap:
    permissions: write-all
    steps:
      - run: sudo claude -p "hi"
  env_flag:
    permissions: write-all
    steps:
      - run: env -i claude -p "hi"
  if_bang:
    permissions: write-all
    steps:
      - run: |
          if ! claude -p "hi"; then
            echo fail
          fi
  broad_tools:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Bash(env:*),Bash(xargs:*),Bash(find:*),Bash(npx:*),Bash(python3.12:*),Bash(git:*),Bash(gh:*),Bash(/usr/bin/curl:*),Bash(node -e '1'),Write(**),Edit(./**),Write(.github/**),NotebookEdit" --permission-mode acceptEdits
  settings_inline:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read" --settings '{"permissions":{"allow":["Bash(env:*)"],"defaultMode":"bypassPermissions"}}'
  settings_file:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
          settings: .claude/settings.json
  fr3_ext:
    permissions:
      contents: write
    env:
      HEAD_SHA: ${{ github.event.pull_request.head.sha }}
      DYN_SEC: ${{ secrets[matrix.key] }}
      FMT_SEC: ${{ format('{0}', secrets) }}
    steps:
      - uses: actions/checkout@abc
        with:
          ref: ${{ env.HEAD_SHA }}
      - uses: actions/checkout@abc
        with:
          repository: ${{ github.event.pull_request.head.repo.full_name }}
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
      - run: echo "${{ toJSON(github) }}"
      - uses: actions/setup-node@abc
        with:
          cache: npm
  fr3_other_write:
    permissions:
      packages: write
    steps:
      - uses: actions/setup-node@abc
        with:
          cache: npm
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 26))
    agent_perm_jobs = {f.job for f in res.findings if f.rule == "agent-write-permission"}
    for j in ("subst", "npx_pkg", "npx_yes", "timeout_wrap", "sudo_wrap", "env_flag", "if_bang"):
        assert j in agent_perm_jobs, f"Missed CLI agent job {j}: {agent_perm_jobs}"

    broad = {
        d for f in res.findings if f.job == "broad_tools" and f.rule == "split-trust-tool-allowlist" for d in f.details
    }
    for needle in (
        "Bash(env:*)",
        "Bash(xargs:*)",
        "Bash(find:*)",
        "Bash(npx:*)",
        "Bash(python3.12:*)",
        "Bash(git:*)",
        "Bash(gh:*)",
        "Bash(/usr/bin/curl:*)",
        "Bash(node -e '1')",
        "unscoped-write:Write(**)",
        "unscoped-write:Edit(./**)",
        "sensitive-write:Write(.github/**)",
        "unscoped-write:NotebookEdit",
        "flag:acceptEdits",
    ):
        assert any(needle in d for d in broad), f"Missing {needle!r} in {broad}"

    si = {
        d
        for f in res.findings
        if f.job == "settings_inline" and f.rule == "split-trust-tool-allowlist"
        for d in f.details
    }
    assert any("Bash(env:*)" in d for d in si)
    assert "flag:bypassPermissions" in si
    sf = {
        d
        for f in res.findings
        if f.job == "settings_file" and f.rule == "split-trust-tool-allowlist"
        for d in f.details
    }
    assert "unresolvable:settings" in sf

    fr3_rules = {(f.job, f.rule) for f in res.findings}
    assert ("fr3_ext", "unsafe-run-interpolation") in fr3_rules
    assert ("fr3_ext", "prt-head-checkout") in fr3_rules
    assert ("fr3_other_write", "shared-untrusted-cache") in fr3_rules
    fr3_sec = {d for f in res.findings if f.job == "fr3_ext" and f.rule == "agent-write-secret" for d in f.details}
    assert "secrets[<dynamic>]" in fr3_sec and "format(secrets)" in fr3_sec


def test_omitted_permissions_fail_closed_for_agent_and_shared_cache(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "omitted_perms.yml",
        """
name: OmittedPerms
on: [pull_request]
jobs:
  agent_default:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  cache_default:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache@def
        with:
          key: shared-default-v1
          path: ~/.cache
  untrusted_writer:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/cache@def
        with:
          key: shared-default-v1
          path: ~/.cache
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert not res.ok
    assert any(
        f.job == "agent_default" and f.rule == "agent-write-permission" and f.severity == "error" for f in res.findings
    )
    assert any(
        f.job == "cache_default" and f.rule == "shared-untrusted-cache" and f.severity == "error" for f in res.findings
    )


def test_private_repo_pull_requests_read_allowed_without_waiver(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "private_ro.yml",
        """
name: PrivateReadOnly
on: [workflow_run]
permissions: {}
jobs:
  reviewer:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read,Grep"
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    assert res.ok
    assert res.waived_count == 0
    assert not any(f.rule == "agent-write-permission" for f in res.findings)


def test_inline_agent_missing_decision_gate(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "inline_gates.yml",
        """
name: InlineGates
on: [issues]
permissions: {}
jobs:
  missing_id:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: ./pocs/agent-firewall
        with:
          command: scan-payload
      - if: steps.fw.outputs.decision == 'invoke_sanitized'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  missing_if:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: scan-payload
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  always_only:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: ./pocs/agent-firewall
      - if: always()
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  wrong_decision:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: ./pocs/agent-firewall
      - if: steps.fw.outputs.decision == 'skip'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  bypass_or:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: ./pocs/agent-firewall
      - if: steps.fw.outputs.decision == 'invoke_sanitized' || github.event_name == 'issues'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  always_and_decision:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: ./pocs/agent-firewall
      - if: always() && (steps.fw.outputs.decision == 'invoke_sanitized' || steps.fw.outputs.decision == 'read_only_only')
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  valid_gate:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: scan-payload
      - if: steps.fw.outputs.decision == 'invoke_sanitized' || steps.fw.outputs.decision == 'read_only_only'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  valid_wrapped_expr:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - id: fw
        uses: combsmith/incubator/pocs/agent-firewall@abc
      - if: ${{ success() && (steps.fw.outputs.decision == 'invoke_sanitized' || 'read_only_only' == steps.fw.outputs.decision) }}
        run: claude -p "review"
  no_firewall_step:
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@abc
        with:
          persist-credentials: false
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    flagged = {f.job for f in res.findings if f.rule == "missing-decision-gate"}
    assert flagged == {
        "missing_id",
        "missing_if",
        "always_only",
        "wrong_decision",
        "bypass_or",
        "always_and_decision",
    }
    assert all(f.severity == "error" for f in res.findings if f.rule == "missing-decision-gate")


def test_inline_decision_gate_review_hardening_cases(tmp_path: Path) -> None:
    deep_parens = "(" * 400 + "steps.fw.outputs.decision == 'invoke_sanitized'" + ")" * 400
    deep_bangs = "!" * 1000 + "steps.fw.outputs.decision == 'invoke_sanitized'"
    _write(
        tmp_path,
        "inline_hardening.yml",
        f"""
name: InlineHardening
on: [issues]
permissions: {{}}
jobs:
  partial_template:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: "${{{{ inputs.run_agent }}}} && (steps.fw.outputs.decision == 'invoke_sanitized')"
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  wrapped_failure:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: "${{{{ failure() }}}} && (steps.fw.outputs.decision == 'invoke_sanitized')"
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  status_or_combo:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: (success() || failure() || cancelled()) && steps.fw.outputs.decision == 'invoke_sanitized'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  not_cancelled:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: "!cancelled() && steps.fw.outputs.decision == 'invoke_sanitized'"
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  deep_paren_bomb:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: "{deep_parens}"
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  deep_bang_bomb:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: "{deep_bangs}"
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  check_actor_cmd:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: check-actor
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  dynamic_cmd:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: "${{{{ 'scan-payload' }}}}"
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  valid_sibling_ge:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: github.event.number >= 1 && steps.fw.outputs.decision == 'invoke_sanitized'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  valid_bracket_step:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
      - if: steps['fw'].outputs.decision == 'invoke_sanitized'
        uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
  audit_workflows_exempt:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: audit-workflows
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
""",
    )
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    flagged = {f.job for f in res.findings if f.rule == "missing-decision-gate"}
    assert flagged == {
        "partial_template",
        "wrapped_failure",
        "status_or_combo",
        "not_cancelled",
        "deep_paren_bomb",
        "deep_bang_bomb",
        "check_actor_cmd",
        "dynamic_cmd",
    }


def test_cross_job_decision_gate_required(tmp_path: Path) -> None:
    gate = """  gate:
    permissions:
      contents: read
    outputs:
      decision: ${{ steps.fw.outputs.decision }}
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: scan-payload
"""
    cond = "needs.gate.outputs.decision == 'invoke_sanitized' || needs.gate.outputs.decision == 'read_only_only'"

    def model(name: str, needs: str, if_line: str) -> str:
        return f"""  {name}:
{needs}{if_line}    permissions:
      contents: read
    steps:
      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
"""

    body = (
        "on: pull_request\njobs:\n"
        + gate
        + model("ok", "    needs: gate\n", f"    if: {cond}\n")
        + model("no_needs", "", f"    if: {cond}\n")
        + model("no_if", "    needs: [gate]\n", "")
        + model("bypassed", "    needs: gate\n", f"    if: always() && ({cond})\n")
    )
    _write(tmp_path, "split.yml", body)
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    flagged = {f.job for f in res.findings if f.rule == "missing-decision-gate"}
    assert flagged == {"no_needs", "no_if", "bypassed"}


_GATE_JOB = """  {name}:
    permissions:
      contents: read
    outputs:
      decision: {out}
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: scan-payload
"""


def _model(name: str, gate: str, extra_steps: str = "", prompt: str = "") -> str:
    cond = f"needs.{gate}.outputs.decision == 'invoke_sanitized'"
    return f"""  {name}:
    needs: {gate}
    if: {cond}
    permissions:
      contents: read
    steps:
{extra_steps}      - uses: anthropics/claude-code-action@def
        with:
          claude_args: --allowedTools "Read"
{prompt}"""


def _flagged(tmp_path: Path, body: str) -> dict[str, set[str]]:
    _write(tmp_path, "split.yml", "on: pull_request\njobs:\n" + body)
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    out: dict[str, set[str]] = {}
    for f in res.findings:
        out.setdefault(f.rule, set()).add(f.job)
    return out


def test_independent_gate_model_pairs_are_not_cross_coupled(tmp_path: Path) -> None:
    ok = "${{ steps.fw.outputs.decision }}"
    body = (
        _GATE_JOB.format(name="gate_a", out=ok)
        + _GATE_JOB.format(name="gate_b", out=ok)
        + _model("model_a", "gate_a")
        + _model("model_b", "gate_b")
    )
    assert "missing-decision-gate" not in _flagged(tmp_path, body)


def test_gate_output_must_bind_firewall_step_decision(tmp_path: Path) -> None:
    body = _GATE_JOB.format(name="gate", out="${{ 'invoke_sanitized' }}") + _model("model", "gate")
    assert _flagged(tmp_path, body)["missing-decision-gate"] == {"gate"}


def test_gate_output_accepts_bracket_form_decision(tmp_path: Path) -> None:
    body = _GATE_JOB.format(name="gate", out="${{ steps['fw'].outputs.decision }}") + _model("model", "gate")
    assert "missing-decision-gate" not in _flagged(tmp_path, body)


def test_gate_job_write_permission_flagged(tmp_path: Path) -> None:
    gate = _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}").replace(
        "contents: read", "contents: write"
    )
    flagged = _flagged(tmp_path, gate + _model("model", "gate"))
    assert flagged["agent-write-permission"] == {"gate"}


def test_gate_job_omitted_permissions_flagged(tmp_path: Path) -> None:
    gate = _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}").replace(
        "    permissions:\n      contents: read\n", ""
    )
    assert _flagged(tmp_path, gate + _model("model", "gate"))["agent-write-permission"] == {"gate"}


def test_model_behind_gate_reading_raw_event_flagged(tmp_path: Path) -> None:
    prompt = "          prompt: ${{ github.event.issue.body }}\n"
    body = _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}") + _model(
        "model", "gate", prompt=prompt
    )
    assert _flagged(tmp_path, body)["missing-decision-gate"] == {"model"}


def test_mixed_job_agent_before_firewall_flagged_unless_upstream_gated(tmp_path: Path) -> None:
    ok = "${{ steps.fw.outputs.decision }}"
    fw_step = "      - id: fw2\n        uses: ./pocs/agent-firewall\n        with:\n          command: scan-payload\n"
    agent = (
        '      - uses: anthropics/claude-code-action@def\n        with:\n          claude_args: --allowedTools "Read"\n'
    )
    head = "    permissions:\n      contents: read\n    steps:\n"
    cond = "needs.gate.outputs.decision == 'invoke_sanitized'"
    mixed_ok = f"  mixed_ok:\n    needs: gate\n    if: {cond}\n{head}{agent}{fw_step}"
    mixed_bad = f"  mixed_bad:\n{head}{agent}{fw_step}"
    flagged = _flagged(tmp_path, _GATE_JOB.format(name="gate", out=ok) + mixed_ok + mixed_bad)
    assert flagged["missing-decision-gate"] == {"mixed_bad"}


def test_model_behind_gate_reading_raw_event_in_job_env_or_reusable_flagged(tmp_path: Path) -> None:
    gate = _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}")
    job_env_model = (
        "  model_env:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    permissions:\n"
        "      contents: read\n"
        "    env:\n"
        "      PROMPT: ${{ github.event.issue.body }}\n"
        "    steps:\n"
        '      - run: claude -p "$PROMPT"\n'
    )
    reusable_with = (
        "  model_with:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    uses: anthropics/claude-code-action/.github/workflows/agent.yml@def\n"
        "    with:\n"
        "      prompt: ${{ github.event.issue.body }}\n"
    )
    reusable_secrets = (
        "  model_secrets:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    uses: anthropics/claude-code-action/.github/workflows/agent.yml@def\n"
        "    secrets:\n"
        "      raw_payload: ${{ github.event.comment.body }}\n"
    )
    assert _flagged(tmp_path, gate + job_env_model + reusable_with + reusable_secrets)["missing-decision-gate"] == {
        "model_env",
        "model_with",
        "model_secrets",
    }


def test_model_behind_gate_reading_raw_event_in_workflow_env_flagged(tmp_path: Path) -> None:
    body = (
        "on: pull_request\n"
        "env:\n"
        "  RAW_BODY: ${{ github.event.issue.body }}\n"
        "jobs:\n" + _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}") + _model("model", "gate")
    )
    _write(tmp_path, "wf_env.yml", body)
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    assert {f.job for f in res.findings if f.rule == "missing-decision-gate"} == {"model"}


def test_standalone_shadow_audit_without_agent_jobs_not_flagged(tmp_path: Path) -> None:
    body = """on: pull_request
jobs:
  agent-firewall-audit:
    permissions:
      contents: read
    steps:
      - uses: ./pocs/agent-firewall
        with:
          mode: audit
"""
    _write(tmp_path, "shadow.yml", body)
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    assert res.findings == []


def test_post_agent_split_trust_write_job_not_misclassified_as_gate(tmp_path: Path) -> None:
    def _case(inline_fw_in_analyst: bool) -> dict[str, set[str]]:
        fw_prefix = (
            "      - id: fw\n        uses: ./pocs/agent-firewall\n        with:\n          command: scan-payload\n"
            if inline_fw_in_analyst
            else ""
        )
        step_if = "        if: steps.fw.outputs.decision == 'invoke_sanitized'\n" if inline_fw_in_analyst else ""
        body = (
            "  analyst:\n"
            "    permissions:\n"
            "      contents: read\n"
            "    steps:\n"
            f"{fw_prefix}"
            "      - uses: anthropics/claude-code-action@def\n"
            f"{step_if}"
            "        with:\n"
            '          claude_args: --allowedTools "Read"\n'
            "  post_signals:\n"
            "    needs: [analyst]\n"
            "    permissions:\n"
            "      issues: write\n"
            "    steps:\n"
            "      - uses: actions/checkout@abc\n"
            "        with:\n"
            "          persist-credentials: false\n"
            "      - uses: ./pocs/agent-firewall\n"
            "        with:\n"
            "          command: scan-payload\n"
            "          mode: enforce\n"
            "      - run: python3 post.py\n"
        )
        return _flagged(tmp_path, body)

    for inline_fw in (True, False):
        flagged = _case(inline_fw)
        assert "missing-decision-gate" not in flagged
        assert "agent-write-permission" not in flagged


def test_step_env_container_env_and_agent_run_flagged_while_checkout_allowed(tmp_path: Path) -> None:
    gate = _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}")
    prep_step = (
        '      - env:\n          PROMPT: ${{ github.event.issue.body }}\n        run: echo "$PROMPT" >> "$GITHUB_ENV"\n'
    )
    checkout_step = (
        "      - uses: actions/checkout@abc\n"
        "        with:\n"
        "          ref: ${{ github.event.pull_request.base.sha }}\n"
        "          persist-credentials: false\n"
    )
    container_model = (
        "  model_container:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    container:\n"
        "      image: python:3.12\n"
        "      env:\n"
        "        PROMPT: ${{ github.event.issue.body }}\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        "      - uses: anthropics/claude-code-action@def\n"
        "        with:\n"
        '          claude_args: --allowedTools "Read"\n'
    )
    run_model = (
        "  model_run:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        '      - run: claude -p "${{ github.event.issue.body }}"\n'
    )
    body = (
        gate
        + _model("model_prep_env", "gate", extra_steps=prep_step)
        + _model("model_ok_checkout", "gate", extra_steps=checkout_step)
        + container_model
        + run_model
    )
    assert _flagged(tmp_path, body)["missing-decision-gate"] == {
        "model_prep_env",
        "model_container",
        "model_run",
    }


def test_mixed_job_behind_hardcoded_gate_output_still_flagged(tmp_path: Path) -> None:
    gate = _GATE_JOB.format(name="gate", out="${{ 'invoke_sanitized' }}")
    mixed = (
        "  mixed:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        "      - uses: anthropics/claude-code-action@def\n"
        "        with:\n"
        '          claude_args: --allowedTools "Read"\n'
        "      - id: fw2\n"
        "        uses: ./pocs/agent-firewall\n"
        "        with:\n"
        "          command: scan-payload\n"
    )
    assert _flagged(tmp_path, gate + mixed)["missing-decision-gate"] == {"gate", "mixed"}


def test_gate_job_secret_non_string_key_and_list_decision_output(tmp_path: Path) -> None:
    # Privileged secret on a gate job emits agent-write-secret
    gate_sec = (
        "  gate_sec:\n"
        "    permissions:\n"
        "      contents: read\n"
        "    secrets: inherit\n"
        "    outputs:\n"
        "      decision: ${{ steps.fw.outputs.decision }}\n"
        "    steps:\n"
        "      - id: fw\n"
        "        uses: ./pocs/agent-firewall\n"
        "        with:\n"
        "          command: scan-payload\n"
    )
    assert _flagged(tmp_path, gate_sec + _model("model", "gate_sec"))["agent-write-secret"] == {"gate_sec"}

    # YAML 1.1 boolean job key `true:` does not crash with KeyError or TypeError
    bool_key_body = (
        "on: pull_request\n"
        "jobs:\n"
        "  true:\n"
        "    permissions:\n"
        "      contents: read\n"
        "    outputs:\n"
        "      decision: ${{ steps.fw.outputs.decision }}\n"
        "    steps:\n"
        "      - id: fw\n"
        "        uses: ./pocs/agent-firewall\n"
        "        with:\n"
        "          command: scan-payload\n"
        "  model_b:\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        "      - uses: anthropics/claude-code-action@def\n"
        "        with:\n"
        '          claude_args: --allowedTools "Read"\n'
    )
    bool_dir = tmp_path / "bool"
    bool_dir.mkdir()
    _write(bool_dir, "bool_key.yml", bool_key_body)
    bool_res = audit_workflows(bool_dir / "workflows", today=date(2026, 12, 27))
    assert bool_res.errors == []
    assert any(f.rule == "missing-decision-gate" and f.job == "model_b" for f in bool_res.findings)

    # List-valued outputs.decision is rejected (not coerced via _safe_text)
    list_out = (
        "  gate_list:\n"
        "    permissions:\n"
        "      contents: read\n"
        "    outputs:\n"
        "      decision:\n"
        "        - ${{ steps.fw.outputs.decision }}\n"
        "    steps:\n"
        "      - id: fw\n"
        "        uses: ./pocs/agent-firewall\n"
        "        with:\n"
        "          command: scan-payload\n"
    )
    assert _flagged(tmp_path, list_out + _model("model_l", "gate_list"))["missing-decision-gate"] == {"gate_list"}


def test_mixed_source_hardcoded_decision_output_flagged(tmp_path: Path) -> None:
    body = (
        "  triage:\n"
        "    permissions:\n"
        "      contents: read\n"
        "    outputs:\n"
        "      decision: ${{ 'invoke_sanitized' }}\n"
        "    steps:\n"
        "      - id: fw\n"
        "        uses: ./pocs/agent-firewall\n"
        "        with:\n"
        "          command: scan-payload\n"
        "      - uses: anthropics/claude-code-action@def\n"
        "        if: steps.fw.outputs.decision == 'invoke_sanitized'\n"
        "        with:\n"
        '          claude_args: --allowedTools "Read"\n' + _model("model", "triage")
    )
    assert _flagged(tmp_path, body)["missing-decision-gate"] == {"triage"}


def test_mixed_source_downstream_gate_raw_event_and_two_stage_inline(tmp_path: Path) -> None:
    def _mixed(name: str, out_line: str = "", needs_line: str = "") -> str:
        outputs = f"    outputs:\n      decision: {out_line}\n" if out_line else ""
        return (
            f"  {name}:\n"
            f"{needs_line}"
            "    permissions:\n"
            "      contents: read\n"
            f"{outputs}"
            "    steps:\n"
            "      - id: fw\n"
            "        uses: ./pocs/agent-firewall\n"
            "        with:\n"
            "          command: scan-payload\n"
            "      - uses: anthropics/claude-code-action@def\n"
            "        if: steps.fw.outputs.decision == 'invoke_sanitized'\n"
            "        with:\n"
            '          claude_args: --allowedTools "Read"\n'
        )

    # Downstream model behind valid mixed gate missing if: and reading raw event is flagged
    bad_down = (
        _mixed("triage", out_line="${{ steps.fw.outputs.decision }}")
        + "  model_bad:\n"
        + "    needs: triage\n"
        + "    permissions:\n"
        + "      contents: read\n"
        + "    steps:\n"
        + "      - uses: anthropics/claude-code-action@def\n"
        + "        with:\n"
        + '          claude_args: --allowedTools "Read"\n'
        + "          prompt: ${{ github.event.issue.body }}\n"
    )
    assert _flagged(tmp_path, bad_down)["missing-decision-gate"] == {"model_bad"}

    # Dedicated gate_a -> model_a alongside valid mixed triage -> model_b has zero findings
    paired = (
        _GATE_JOB.format(name="gate_a", out="${{ steps.fw.outputs.decision }}")
        + _model("model_a", "gate_a")
        + _mixed("triage", out_line="${{ steps.fw.outputs.decision }}")
        + _model("model_b", "triage")
    )
    assert "missing-decision-gate" not in _flagged(tmp_path, paired)

    # Two-stage inline-gated pipeline (stage1 -> stage2, both running fw before agent) is clean
    two_stage = _mixed("stage1") + _mixed("stage2", needs_line="    needs: stage1\n")
    assert "missing-decision-gate" not in _flagged(tmp_path, two_stage)


def test_fenced_block_scalar_and_whitespace_padded_conditions_flagged(tmp_path: Path) -> None:
    def _inline(name: str, if_yaml: str) -> str:
        return (
            f"  {name}:\n"
            "    permissions:\n"
            "      contents: read\n"
            "    steps:\n"
            "      - id: fw\n"
            "        uses: ./pocs/agent-firewall\n"
            "        with:\n"
            "          command: scan-payload\n"
            "      - uses: anthropics/claude-code-action@def\n"
            f"{if_yaml}"
            "        with:\n"
            '          claude_args: --allowedTools "Read"\n'
        )

    expr = "steps.fw.outputs.decision == 'invoke_sanitized'"
    body = (
        _inline("bad_literal", f"        if: |\n          ${{{{ {expr} }}}}\n")
        + _inline("bad_folded", f"        if: >\n          ${{{{ {expr} }}}}\n")
        + _inline("bad_padded", f'        if: " ${{{{ {expr} }}}} "\n')
        + _inline("bad_multi", f"        if: \"${{{{ {expr} }}}} ${{{{ '' }}}}\"\n")
        + _inline("ok_unwrapped_block", f"        if: |\n          {expr}\n")
        + _inline("ok_exact_single", f'        if: "${{{{ {expr} }}}}"\n')
        + "  gate_block:\n"
        + "    permissions:\n"
        + "      contents: read\n"
        + "    outputs:\n"
        + "      decision: |\n"
        + "        ${{ steps.fw.outputs.decision }}\n"
        + "    steps:\n"
        + "      - id: fw\n"
        + "        uses: ./pocs/agent-firewall\n"
        + "        with:\n"
        + "          command: scan-payload\n"
        + "  model_block_if:\n"
        + "    needs: gate_block\n"
        + "    if: |\n"
        + "      ${{ needs.gate_block.outputs.decision == 'invoke_sanitized' }}\n"
        + "    permissions:\n"
        + "      contents: read\n"
        + "    steps:\n"
        + "      - uses: anthropics/claude-code-action@def\n"
        + "        with:\n"
        + '          claude_args: --allowedTools "Read"\n'
    )
    assert _flagged(tmp_path, body)["missing-decision-gate"] == {
        "bad_literal",
        "bad_folded",
        "bad_padded",
        "bad_multi",
        "gate_block",
        "model_block_if",
    }


def test_cli_model_reading_github_event_path_flagged(tmp_path: Path) -> None:
    gate = _GATE_JOB.format(name="gate", out="${{ steps.fw.outputs.decision }}")
    model_ev = (
        "  model_ev:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        '      - run: claude -p "$(jq -r .issue.body "$GITHUB_EVENT_PATH")" --allowedTools Read\n'
    )
    model_prep_ev = (
        "  model_prep_ev:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        '      - run: jq -r .issue.body "$GITHUB_EVENT_PATH" > /tmp/p.txt\n'
        '      - run: claude -p "$(cat /tmp/p.txt)" --allowedTools Read\n'
    )
    model_san = (
        "  model_san:\n"
        "    needs: gate\n"
        "    if: needs.gate.outputs.decision == 'invoke_sanitized'\n"
        "    permissions:\n"
        "      contents: read\n"
        "    steps:\n"
        '      - run: claude -p "$(cat /tmp/sanitized.txt)" --allowedTools Read\n'
    )
    assert _flagged(tmp_path, gate + model_ev + model_prep_ev + model_san)["missing-decision-gate"] == {
        "model_ev",
        "model_prep_ev",
    }


def test_unrelated_audit_only_job_beside_inline_gated_model_not_flagged(tmp_path: Path) -> None:
    body = """on: pull_request
jobs:
  agent-firewall-audit:
    permissions:
      contents: read
    steps:
      - uses: ./pocs/agent-firewall
        with:
          mode: audit
  model:
    permissions:
      contents: read
    steps:
      - id: fw
        uses: ./pocs/agent-firewall
        with:
          command: scan-payload
      - uses: anthropics/claude-code-action@def
        if: steps.fw.outputs.decision == 'invoke_sanitized'
        with:
          claude_args: --allowedTools "Read"
"""
    _write(tmp_path, "mixed_shadow.yml", body)
    res = audit_workflows(tmp_path / "workflows", today=date(2026, 12, 27))
    assert res.errors == []
    assert res.findings == []
