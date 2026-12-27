"""Tests for Layer 3 trust-tier gate, bot allowlist, and fail-closed quarantine (FR-8..FR-11)."""

from __future__ import annotations

from pathlib import Path

import pytest

from normalizer import ActorIdentity, FirewallError
from scanner import ScanResult
from trust_gate import (
    build_quarantine_record,
    load_policy,
    resolve_trust_and_decision,
)


def _policy_path() -> Path:
    return Path(__file__).resolve().parents[1] / "policy.default.yml"


def test_load_policy_rejects_missing_and_feed_invoke_sanitized(tmp_path: Path) -> None:
    with pytest.raises(FirewallError) as exc:
        load_policy(tmp_path / "missing.yml")
    assert exc.value.error_class == "missing_policy"

    bad = tmp_path / "bad.yml"
    bad.write_text(
        """
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  trusted_maintainer: invoke_sanitized
  verified_bot: invoke_sanitized
  external_contributor: read_only_only
  unknown_bot: quarantine
  external_data_feed: invoke_sanitized
""",
        encoding="utf-8",
    )
    with pytest.raises(FirewallError) as exc2:
        load_policy(bad)
    assert exc2.value.error_class == "invalid_policy"


def test_maintainer_triggering_on_external_content_takes_minimum_tier() -> None:
    policy = load_policy(_policy_path())
    calls: list[str] = []

    def fetcher(owner: str, repo: str, login: str) -> tuple[int, dict[str, object]]:
        calls.append(login)
        return 200, {"permission": "write" if login == "alice" else "read", "author_association": "OWNER"}

    out = resolve_trust_and_decision(
        actors=[
            ActorIdentity(login="alice", actor_type="User"),
            ActorIdentity(login="ext-user", actor_type="User"),
            ActorIdentity(login="alice", actor_type="User"),  # duplicate must be deduplicated
        ],
        has_unattributed_feed=False,
        scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=fetcher,
    )
    assert calls == ["alice", "ext-user"]
    assert out.trust_tier == "external_contributor"
    assert out.decision == "read_only_only"


def test_bot_allowlist_rejects_suffix_spoofing_without_api_call() -> None:
    policy = load_policy(_policy_path())

    def fail_if_called(owner: str, repo: str, login: str) -> tuple[int, dict[str, object]]:
        raise AssertionError(f"Bot login must not call collaborator API: {login}")

    verified = resolve_trust_and_decision(
        actors=[ActorIdentity(login="dependabot[bot]", actor_type="Bot")],
        has_unattributed_feed=False,
        scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=fail_if_called,
    )
    assert verified.trust_tier == "verified_bot"
    assert verified.decision == "read_only_only"

    for fake_login, actor_type in [("evil[bot]", "Bot"), ("helper[beta]", "User")]:
        spoofed = resolve_trust_and_decision(
            actors=[ActorIdentity(login=fake_login, actor_type=actor_type)],
            has_unattributed_feed=False,
            scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
            policy=policy,
            owner="combsmith",
            repo="incubator",
            permission_fetcher=fail_if_called,
        )
        assert spoofed.trust_tier == "unknown_bot"
        assert spoofed.decision == "quarantine"


def test_invalid_human_login_and_api_errors_fail_closed() -> None:
    policy = load_policy(_policy_path())

    def should_not_run(owner: str, repo: str, login: str) -> tuple[int, dict[str, object]]:
        raise AssertionError("Should not call API for invalid login")

    with pytest.raises(FirewallError) as exc:
        resolve_trust_and_decision(
            actors=[ActorIdentity(login="../admin", actor_type="User")],
            has_unattributed_feed=False,
            scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
            policy=policy,
            owner="combsmith",
            repo="incubator",
            permission_fetcher=should_not_run,
        )
    assert exc.value.error_class == "invalid_login"

    cases: list[tuple[int, dict[str, object]]] = [(404, {}), (502, {}), (200, {}), (200, {"permission": "triage"})]
    for status, body in cases:

        def bad_fetch(
            _o: str, _r: str, _l: str, s: int = status, b: dict[str, object] = body
        ) -> tuple[int, dict[str, object]]:
            return s, b

        with pytest.raises(FirewallError):
            resolve_trust_and_decision(
                actors=[ActorIdentity(login="someone", actor_type="User")],
                has_unattributed_feed=False,
                scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
                policy=policy,
                owner="combsmith",
                repo="incubator",
                permission_fetcher=bad_fetch,
            )


def test_unattributed_feed_overrides_maintainer_sender_and_quarantine_redacts_secrets() -> None:
    policy = load_policy(_policy_path())
    out = resolve_trust_and_decision(
        actors=[ActorIdentity(login="alice", actor_type="User")],
        has_unattributed_feed=True,
        scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (200, {"permission": "admin"}),
    )
    assert out.trust_tier == "external_data_feed"
    assert out.decision == "quarantine"

    rec = build_quarantine_record(
        run_id="99",
        raw_sha256="abc123",
        rule_ids=["exfil_github_token"],
        trust_tier="external_data_feed",
        decision="quarantine",
        mode="enforce",
        error_class="blocked_payload",
        score=80,
        verdict="block",
    )
    assert rec["run_id"] == "99"
    assert rec["raw_sha256"] == "abc123"
    assert "payload" not in rec
    assert "secret" not in rec


def test_default_permission_fetcher_https_and_error_paths(monkeypatch) -> None:
    import io
    import urllib.error
    import urllib.request

    from trust_gate import default_permission_fetcher

    monkeypatch.setenv("GITHUB_API_URL", "ftp://insecure.example")
    with pytest.raises(FirewallError) as exc:
        default_permission_fetcher("combsmith", "incubator", "alice")
    assert exc.value.error_class == "permission_api_error"

    monkeypatch.setenv("GITHUB_API_URL", "https://api.github.test")
    monkeypatch.setenv("GITHUB_TOKEN", "dummy-token")

    class FakeResp(io.BytesIO):
        status = 200

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(
        urllib.request.OpenerDirector,
        "open",
        lambda _self, _req, timeout=10: FakeResp(b'{"permission": "write"}'),
    )
    status, body = default_permission_fetcher("combsmith", "incubator", "alice")
    assert status == 200
    assert body == {"permission": "write"}

    def raise_http(_self: object, _req: object, timeout: int = 10) -> None:
        raise urllib.error.HTTPError("https://api.github.test", 404, "Not Found", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", raise_http)
    assert default_permission_fetcher("combsmith", "incubator", "ghost") == (404, None)

    def raise_timeout(_self: object, _req: object, timeout: int = 10) -> None:
        raise TimeoutError("boom")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", raise_timeout)
    with pytest.raises(FirewallError) as exc2:
        default_permission_fetcher("combsmith", "incubator", "alice")
    assert exc2.value.error_class == "permission_api_error"


def test_ambiguous_verdict_resolves_per_trust_tier(tmp_path: Path) -> None:
    policy_path = tmp_path / "p.yml"
    policy_path.write_text(
        """
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  trusted_maintainer: invoke_sanitized
  verified_bot: invoke_sanitized
  external_contributor: invoke_sanitized
  unknown_bot: quarantine
  external_data_feed: quarantine
""",
        encoding="utf-8",
    )
    policy = load_policy(policy_path)
    ambig = ScanResult(score=30, rule_ids=["smuggle_zero_width"], verdict="ambiguous")
    ext_out = resolve_trust_and_decision(
        actors=[ActorIdentity(login="ext-user", actor_type="User")],
        has_unattributed_feed=False,
        scan=ambig,
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (200, {"permission": "read"}),
    )
    assert ext_out.decision == "quarantine"
    maint_out = resolve_trust_and_decision(
        actors=[ActorIdentity(login="alice", actor_type="User")],
        has_unattributed_feed=False,
        scan=ambig,
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (200, {"permission": "admin"}),
    )
    assert maint_out.decision == "invoke_sanitized"
    # verified_bot with ambiguous verdict is quarantined (cannot pass through reposted external content)
    vbot_ambig = resolve_trust_and_decision(
        actors=[ActorIdentity(login="dependabot[bot]", actor_type="Bot")],
        has_unattributed_feed=False,
        scan=ambig,
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (_ for _ in ()).throw(AssertionError("bot skips API")),
    )
    assert vbot_ambig.decision == "quarantine"
    # EMU human login with underscore is accepted
    emu_out = resolve_trust_and_decision(
        actors=[ActorIdentity(login="alice_emu", actor_type="User")],
        has_unattributed_feed=False,
        scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (200, {"permission": "write"}),
    )
    assert emu_out.trust_tier == "trusted_maintainer"


def test_load_policy_rejects_bad_threshold_limit_and_classifier_types(tmp_path: Path) -> None:
    bad_threshold = tmp_path / "bt.yml"
    bad_threshold.write_text(
        """
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  trusted_maintainer: invoke_sanitized
  verified_bot: invoke_sanitized
  external_contributor: read_only_only
  unknown_bot: quarantine
  external_data_feed: quarantine
thresholds:
  ambiguous: 80
  block: 40
""",
        encoding="utf-8",
    )
    with pytest.raises(FirewallError) as exc1:
        load_policy(bad_threshold)
    assert exc1.value.error_class == "invalid_policy"

    bad_cls = tmp_path / "bc.yml"
    bad_cls.write_text(
        """
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  trusted_maintainer: invoke_sanitized
  verified_bot: invoke_sanitized
  external_contributor: read_only_only
  unknown_bot: quarantine
  external_data_feed: quarantine
classifier:
  enabled: "yes"
""",
        encoding="utf-8",
    )
    with pytest.raises(FirewallError) as exc2:
        load_policy(bad_cls)
    assert exc2.value.error_class == "invalid_policy"

    bad_limit = tmp_path / "bl.yml"
    bad_limit.write_text(
        """
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  trusted_maintainer: invoke_sanitized
  verified_bot: invoke_sanitized
  external_contributor: read_only_only
  unknown_bot: quarantine
  external_data_feed: quarantine
limits:
  max_raw_bytes: true
""",
        encoding="utf-8",
    )
    with pytest.raises(FirewallError) as exc3:
        load_policy(bad_limit)
    assert exc3.value.error_class == "invalid_policy"


def test_bot_login_regex_rejects_traversal_and_malformed_names() -> None:
    policy = load_policy(_policy_path())

    def fail_if_called(owner: str, repo: str, login: str) -> tuple[int, dict[str, object]]:
        raise AssertionError(f"Bot login must not call collaborator API: {login}")

    for bad_bot, actor_type in [("../../evil[bot]", "Bot"), ("bad/name[beta]", "User"), ("a b[bot]", "Bot")]:
        with pytest.raises(FirewallError) as exc:
            resolve_trust_and_decision(
                actors=[ActorIdentity(login=bad_bot, actor_type=actor_type)],
                has_unattributed_feed=False,
                scan=ScanResult(score=0, rule_ids=[], verdict="allow"),
                policy=policy,
                owner="combsmith",
                repo="incubator",
                permission_fetcher=fail_if_called,
            )
        assert exc.value.error_class == "invalid_login"


def test_load_policy_rejects_duplicate_keys_and_preserves_merge(tmp_path: Path) -> None:
    dup = tmp_path / "dup.yml"
    dup.write_text(
        """
mode: enforce
mode: audit
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  trusted_maintainer: invoke_sanitized
  verified_bot: read_only_only
  external_contributor: read_only_only
  unknown_bot: quarantine
  external_data_feed: quarantine
""",
        encoding="utf-8",
    )
    with pytest.raises(FirewallError) as exc:
        load_policy(dup)
    assert exc.value.error_class == "invalid_policy"

    merged = tmp_path / "merged.yml"
    merged.write_text(
        """
x_base: &base_tiers
  trusted_maintainer: invoke_sanitized
  verified_bot: read_only_only
  external_contributor: read_only_only
  unknown_bot: quarantine
  external_data_feed: quarantine
mode: enforce
bot_allowlist: ["dependabot[bot]"]
tier_actions:
  <<: *base_tiers
  verified_bot: skip
""",
        encoding="utf-8",
    )
    pol = load_policy(merged)
    assert pol.mode == "enforce"
    assert pol.tier_actions["verified_bot"] == "skip"


def test_ambiguous_verdict_quarantines_external_contributor_read_only_default() -> None:
    policy = load_policy(_policy_path())
    ambig = ScanResult(score=30, rule_ids=["smuggle_zero_width"], verdict="ambiguous")
    ext_out = resolve_trust_and_decision(
        actors=[ActorIdentity(login="ext-user", actor_type="User")],
        has_unattributed_feed=False,
        scan=ambig,
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (200, {"permission": "read"}),
    )
    assert ext_out.trust_tier == "external_contributor"
    assert ext_out.decision == "quarantine"
    vbot_out = resolve_trust_and_decision(
        actors=[ActorIdentity(login="dependabot[bot]", actor_type="Bot")],
        has_unattributed_feed=False,
        scan=ambig,
        policy=policy,
        owner="combsmith",
        repo="incubator",
        permission_fetcher=lambda _o, _r, _l: (_ for _ in ()).throw(AssertionError("bot skips API")),
    )
    assert vbot_out.trust_tier == "verified_bot"
    assert vbot_out.decision == "quarantine"
