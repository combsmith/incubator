"""Tests for Layer 1 workflow privilege-separation auditor (FR-1 through FR-3)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from workflow_audit import audit_workflows, compute_effective_permissions, load_waivers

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
