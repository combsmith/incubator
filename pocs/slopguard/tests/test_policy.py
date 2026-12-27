from __future__ import annotations

import json
from pathlib import Path

import pytest

from policy import PolicyError, default_policy, load_blocklist, load_policy, load_policy_from_text


def test_default_policy_loads_bundled_blocklist() -> None:
    p = default_policy()
    assert p.is_blocklisted("npm", "react-codeshift")
    assert p.is_blocklisted("pip", "SLOPGUARD_SEED_PHANTOM_PY")
    assert p.is_blocklisted("go", "example.invalid/slopguard/phantom-go")
    assert not p.is_blocklisted("pip", "requests")
    assert p.min_age_days["pip"] == 30 and p.min_downloads["npm"] == 100
    assert p.rule_severity("SG001") == "block" and p.rule_severity("SG006") == "warn"
    assert "requests" in p.allow_cross_registry


def test_load_policy_valid_yaml_and_defaults(tmp_path: Path) -> None:
    assert load_policy(None, repo_root=tmp_path).min_age_days["cargo"] == 30
    (tmp_path / "bl.json").write_text(
        json.dumps({"entries": [{"ecosystem": "pip", "name": "evil-x"}]}), encoding="utf-8"
    )
    cfg = tmp_path / ".slopguard.yml"
    cfg.write_text(
        "allowlists:\n  pip: [internal_ok]\n  github_actions: [myorg/act@v1]\n"
        "internal_prefixes:\n  npm: ['@myorg/*']\n  pip: [myorg-]\n  go: [go.internal.example/]\n"
        "allow_cross_registry: [myshared]\ntrusted_orgs: [Combsmith]\n"
        "min_age_days:\n  npm: 14\nmin_downloads:\n  cargo: 250\n"
        "established_min_age_days: 180\nestablished_min_downloads: 5000\n"
        "rules:\n  SG005: 'off'\n  SG007: warn\nblocklist_paths: [bl.json]\n"
        "skip_local_actions: false\nskip_docker_actions: true\n",
        encoding="utf-8",
    )
    p = load_policy(cfg, repo_root=tmp_path)
    assert p.is_allowlisted("pip", "internal-ok") and p.is_allowlisted("github_actions", "myorg/act@v1")
    assert p.matches_internal_prefix("npm", "@myorg/ui") and p.matches_internal_prefix("pip", "myorg-a")
    assert p.matches_internal_prefix("pip", "myorg_a") and p.matches_internal_prefix("pip", "myorg.a")
    assert p.matches_internal_prefix("go", "go.internal.example/s") and not p.matches_internal_prefix("npm", "lodash")
    assert "myshared" in p.allow_cross_registry and p.is_trusted_org("COMBSMITH/priv") and not p.is_trusted_org("x")
    assert p.min_age_days["npm"] == 14 and p.min_downloads["cargo"] == 250
    assert p.established_min_age_days == 180 and p.established_min_downloads == 5000
    assert p.rule_severity("SG005") == "off" and p.is_blocklisted("pip", "evil-x")
    assert not p.skip_local_actions and p.skip_docker_actions


@pytest.mark.parametrize(
    ("body", "match"),
    [
        ("unknown_key: true\n", "Unknown"),
        ("- list\n", "mapping"),
        ("allowlists:\n  maven: [a]\n", "ecosystem"),
        ("rules:\n  SG999: warn\n", "rule"),
        ("rules:\n  SG001: ignore\n", "severity"),
        ("min_age_days:\n  pip: -5\n", "non-negative"),
        ("min_age_days:\n  pip: true\n", "integer"),
        ("allowlists: [unclosed\n", "YAML"),
        ("blocklist_paths: [../out.json]\n", "outside"),
        ("blocklist_paths: [/etc/passwd]\n", "Absolute"),
        ("rules:\n  SG008: 'off'\n", "SG008"),
        ("rules:\n  SG008: block\n", "SG008"),
    ],
)
def test_load_policy_validation_errors(tmp_path: Path, body: str, match: str) -> None:
    cfg = tmp_path / ".slopguard.yml"
    cfg.write_text(body, encoding="utf-8")
    with pytest.raises(PolicyError, match=match):
        load_policy(cfg, repo_root=tmp_path)


def test_load_policy_rejects_symlink_outside_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside.yml"
    outside.write_text("trusted_orgs: [evil]\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".slopguard.yml").symlink_to(outside)
    with pytest.raises(PolicyError, match="outside"):
        load_policy(None, repo_root=repo)


def test_load_blocklist_errors(tmp_path: Path) -> None:
    bad1 = tmp_path / "b1.json"
    bad1.write_text("{bad", encoding="utf-8")
    with pytest.raises(PolicyError, match="blocklist"):
        load_blocklist(bad1)
    bad2 = tmp_path / "b2.json"
    bad2.write_text(json.dumps({"entries": [{"ecosystem": "pip"}]}), encoding="utf-8")
    with pytest.raises(PolicyError, match="entry"):
        load_blocklist(bad2)


def test_load_policy_from_text_lexical_blocklist_ignores_worktree_symlink(tmp_path: Path) -> None:
    (tmp_path / "other.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    (tmp_path / "custom-bl.json").symlink_to(tmp_path / "other.json")
    seen: list[str] = []

    def _reader(rel: str) -> str | None:
        seen.append(rel)
        return json.dumps({"entries": [{"ecosystem": "pip", "name": "from-base-bl"}]})

    p = load_policy_from_text(
        "blocklist_paths: [custom-bl.json, sub/../real.json]\n",
        repo_root=tmp_path,
        blocklist_reader=_reader,
    )
    assert seen == ["custom-bl.json", "real.json"]
    assert p.is_blocklisted("pip", "from-base-bl")

    for bad in ("../escape.json", "sub/../../escape.json", "/etc/passwd"):
        with pytest.raises(PolicyError):
            load_policy_from_text(f"blocklist_paths: ['{bad}']\n", repo_root=tmp_path, blocklist_reader=_reader)
