"""Layer 3 — Author permission lookup, bot allowlist, trust-tier matrix, and fail-closed quarantine (FR-8..FR-11)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from normalizer import (
    DEFAULT_GITHUB_API_URL,
    DEFAULT_MAX_PAYLOAD_BYTES,
    DEFAULT_MAX_RAW_BYTES,
    OWNER_REPO_RE,
    ActorIdentity,
    FirewallError,
    https_get_json,
)
from scanner import ClassifierConfig, ScanResult, validate_scan_result

HUMAN_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_]|-(?=[A-Za-z0-9_])){0,38}$")
BOT_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_]|-(?=[A-Za-z0-9_])){0,38}(?:\[bot\]|\[beta\])?$")
TRUST_ORDER: tuple[str, ...] = (
    "external_data_feed",
    "unknown_bot",
    "external_contributor",
    "verified_bot",
    "trusted_maintainer",
)
UNTRUSTED_TIERS = frozenset({"external_data_feed", "unknown_bot", "external_contributor", "verified_bot"})
ACTION_ORDER: tuple[str, ...] = (
    "invoke_sanitized",
    "read_only_only",
    "skip",
    "quarantine",
)
VALID_MODES = frozenset({"enforce", "audit"})
PERMISSION_MAX_BYTES = 64 * 1024

PermissionFetcher = Callable[[str, str, str], tuple[int, dict[str, Any] | None]]


@dataclass(frozen=True)
class Policy:
    """Parsed Layer 2-4 policy configuration."""

    mode: str
    ambiguous_threshold: int
    block_threshold: int
    max_raw_bytes: int
    max_payload_bytes: int
    bot_allowlist: frozenset[str]
    tier_actions: dict[str, str]
    classifier: ClassifierConfig


@dataclass(frozen=True)
class GateDecision:
    """Resolved trust tier and most-restrictive policy action."""

    trust_tier: str
    decision: str
    actor_tiers: dict[str, str]
    verdict: str
    score: int
    rule_ids: list[str]


def _parse_thresholds(raw_thresholds: Any) -> tuple[int, int]:
    if raw_thresholds is not None and not isinstance(raw_thresholds, dict):
        raise FirewallError("invalid_policy", "thresholds must be a mapping")
    thresholds: dict[str, Any] = raw_thresholds or {}
    ambiguous = thresholds.get("ambiguous", 25)
    block = thresholds.get("block", 60)
    if (
        not isinstance(ambiguous, int)
        or isinstance(ambiguous, bool)
        or not isinstance(block, int)
        or isinstance(block, bool)
        or not (0 <= ambiguous <= block <= 100)
    ):
        raise FirewallError("invalid_policy", "thresholds must satisfy 0 <= ambiguous <= block <= 100")
    return ambiguous, block


def _parse_limits(raw_limits: Any) -> tuple[int, int]:
    if raw_limits is not None and not isinstance(raw_limits, dict):
        raise FirewallError("invalid_policy", "limits must be a mapping")
    limits: dict[str, Any] = raw_limits or {}
    max_raw = limits.get("max_raw_bytes", DEFAULT_MAX_RAW_BYTES)
    max_pay = limits.get("max_payload_bytes", DEFAULT_MAX_PAYLOAD_BYTES)
    if (
        not isinstance(max_raw, int)
        or isinstance(max_raw, bool)
        or max_raw <= 0
        or not isinstance(max_pay, int)
        or isinstance(max_pay, bool)
        or max_pay <= 0
    ):
        raise FirewallError("invalid_policy", "limits must be positive integers")
    return max_raw, max_pay


def _parse_classifier(raw_cls: Any) -> ClassifierConfig:
    if raw_cls is not None and not isinstance(raw_cls, dict):
        raise FirewallError("invalid_policy", "classifier must be a mapping")
    cls_raw: dict[str, Any] = raw_cls or {}
    cls_enabled = cls_raw.get("enabled", False)
    cls_env = cls_raw.get("api_key_env", "AGENT_FIREWALL_CLASSIFIER_API_KEY")
    cls_timeout = cls_raw.get("timeout_seconds", 5.0)
    if not isinstance(cls_enabled, bool):
        raise FirewallError("invalid_policy", "classifier.enabled must be a boolean")
    if not isinstance(cls_env, str) or not cls_env.strip():
        raise FirewallError("invalid_policy", "classifier.api_key_env must be a non-empty string")
    if not isinstance(cls_timeout, (int, float)) or isinstance(cls_timeout, bool) or cls_timeout <= 0:
        raise FirewallError("invalid_policy", "classifier.timeout_seconds must be a positive number")
    return ClassifierConfig(enabled=cls_enabled, api_key_env=cls_env.strip(), timeout_seconds=float(cls_timeout))


class _NoDuplicateKeysLoader(yaml.SafeLoader):
    """SafeLoader subclass that rejects duplicate literal keys in YAML mappings."""


def _construct_mapping_no_duplicates(
    loader: _NoDuplicateKeysLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _value_node in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=True)
        try:
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
        except TypeError as exc:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found unhashable mapping key",
                key_node.start_mark,
            ) from exc
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_NoDuplicateKeysLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_no_duplicates,
)


def load_policy(path: Path | None) -> Policy:
    """Load and validate YAML policy file; missing or invalid policy fails closed."""
    if path is None or not path.is_file():
        raise FirewallError("missing_policy", f"Policy file not found: {path}")
    try:
        loader = _NoDuplicateKeysLoader(path.read_text(encoding="utf-8"))
        try:
            raw = loader.get_single_data()
        finally:
            loader.dispose()
    except (OSError, yaml.YAMLError) as exc:
        raise FirewallError("invalid_policy", f"Unable to parse policy file: {exc}") from exc
    if not isinstance(raw, dict):
        raise FirewallError("invalid_policy", "Policy root must be a YAML mapping")
    mode = str(raw.get("mode", "enforce"))
    if mode not in VALID_MODES:
        raise FirewallError("invalid_policy", f"Unsupported mode: {mode!r}")
    allowlist_raw = raw.get("bot_allowlist")
    if not isinstance(allowlist_raw, list) or not all(isinstance(b, str) and b for b in allowlist_raw):
        raise FirewallError("invalid_policy", "bot_allowlist must be a list of non-empty strings")
    tiers_raw = raw.get("tier_actions")
    if not isinstance(tiers_raw, dict):
        raise FirewallError("invalid_policy", "tier_actions mapping is required")
    tier_actions: dict[str, str] = {}
    for tier in TRUST_ORDER:
        action = tiers_raw.get(tier)
        if not isinstance(action, str) or action not in ACTION_ORDER:
            raise FirewallError("invalid_policy", f"Invalid or missing action for tier '{tier}': {action!r}")
        tier_actions[tier] = action
    if tier_actions["external_data_feed"] == "invoke_sanitized":
        raise FirewallError("invalid_policy", "external_data_feed must never map to invoke_sanitized")
    if extra_tiers := set(tiers_raw) - set(TRUST_ORDER):
        raise FirewallError("invalid_policy", f"Unknown trust tiers in policy: {sorted(extra_tiers)}")
    ambiguous, block = _parse_thresholds(raw.get("thresholds"))
    max_raw, max_pay = _parse_limits(raw.get("limits"))
    return Policy(
        mode=mode,
        ambiguous_threshold=ambiguous,
        block_threshold=block,
        max_raw_bytes=max_raw,
        max_payload_bytes=max_pay,
        bot_allowlist=frozenset(allowlist_raw),
        tier_actions=tier_actions,
        classifier=_parse_classifier(raw.get("classifier")),
    )


def is_bot_identity(actor: ActorIdentity) -> bool:
    """Return True if actor has Bot type or `[bot]`/`[beta]` login suffix."""
    lower = actor.login.lower()
    return actor.actor_type.lower() == "bot" or lower.endswith("[bot]") or lower.endswith("[beta]")


def default_permission_fetcher(owner: str, repo: str, login: str) -> tuple[int, dict[str, Any] | None]:
    """Query collaborator permission endpoint over HTTPS only without redirects."""
    if not OWNER_REPO_RE.fullmatch(owner) or not OWNER_REPO_RE.fullmatch(repo):
        raise FirewallError("permission_api_error", "Invalid repository owner or name")
    api_url = os.environ.get("GITHUB_API_URL", DEFAULT_GITHUB_API_URL).rstrip("/")
    return https_get_json(
        f"{api_url}/repos/{owner}/{repo}/collaborators/{login}/permission",
        "permission_api_error",
        max_bytes=PERMISSION_MAX_BYTES,
    )


def _classify_actor(
    actor: ActorIdentity,
    policy: Policy,
    owner: str,
    repo: str,
    fetcher: PermissionFetcher,
    human_cache: dict[str, str],
) -> str:
    if is_bot_identity(actor):
        if not BOT_LOGIN_RE.fullmatch(actor.login):
            raise FirewallError("invalid_login", "Bot login failed strict validation pattern")
        return "verified_bot" if actor.login in policy.bot_allowlist else "unknown_bot"
    if not HUMAN_LOGIN_RE.fullmatch(actor.login):
        raise FirewallError("invalid_login", "Human login failed strict validation pattern")
    if actor.login in human_cache:
        return human_cache[actor.login]
    try:
        status, body = fetcher(owner, repo, actor.login)
    except FirewallError:
        raise
    except Exception as exc:
        raise FirewallError("permission_api_error", f"Permission API error: {type(exc).__name__}") from exc
    if status != 200 or not isinstance(body, dict):
        raise FirewallError("permission_api_error", f"Collaborator permission API returned status {status}")
    perm = body.get("permission")
    if perm in {"admin", "write"}:
        tier = "trusted_maintainer"
    elif perm in {"read", "none"}:
        tier = "external_contributor"
    else:
        raise FirewallError("invalid_permission_response", f"Unexpected permission value: {perm!r}")
    human_cache[actor.login] = tier
    return tier


def resolve_trust_and_decision(
    *,
    actors: list[ActorIdentity],
    has_unattributed_feed: bool,
    scan: ScanResult,
    policy: Policy,
    owner: str,
    repo: str,
    permission_fetcher: PermissionFetcher | None = None,
) -> GateDecision:
    """Resolve minimum trust tier across all identities and pick most restrictive policy action."""
    validated_scan = validate_scan_result(scan)
    fetcher = permission_fetcher or default_permission_fetcher
    actor_tiers: dict[str, str] = {}
    human_cache: dict[str, str] = {}
    if has_unattributed_feed or not actors:
        actor_tiers["<external_data_feed>"] = "external_data_feed"
    for actor in actors:
        actor_tiers[actor.login] = _classify_actor(actor, policy, owner, repo, fetcher, human_cache)

    min_tier = min(actor_tiers.values(), key=TRUST_ORDER.index)
    tier_action = max((policy.tier_actions[t] for t in actor_tiers.values()), key=ACTION_ORDER.index)

    if validated_scan.verdict == "block":
        decision = "quarantine"
    elif validated_scan.verdict == "ambiguous" and min_tier in UNTRUSTED_TIERS and tier_action != "skip":
        decision = "quarantine"
    else:
        decision = tier_action

    return GateDecision(
        trust_tier=min_tier,
        decision=decision,
        actor_tiers=actor_tiers,
        verdict=validated_scan.verdict,
        score=validated_scan.score,
        rule_ids=validated_scan.rule_ids,
    )


def build_quarantine_record(
    *,
    run_id: str,
    raw_sha256: str,
    rule_ids: list[str],
    trust_tier: str,
    decision: str,
    mode: str,
    error_class: str,
    score: int,
    verdict: str,
) -> dict[str, Any]:
    """Build secret-safe JSON quarantine/audit record (hashes and rule IDs only)."""
    return {
        "run_id": run_id,
        "raw_sha256": raw_sha256,
        "rule_ids": list(rule_ids),
        "trust_tier": trust_tier,
        "decision": decision,
        "mode": mode,
        "error_class": error_class,
        "score": score,
        "verdict": verdict,
        "timestamp": datetime.now(UTC).isoformat(),
    }
