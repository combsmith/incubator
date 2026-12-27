"""Strict `.slopguard.yml` policy and blocklist loader (FR-4, FR-10)."""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import yaml

VALID_ECOSYSTEMS = frozenset({"pip", "npm", "cargo", "go", "github_actions", "install_url"})
PACKAGE_ECOSYSTEMS = frozenset({"pip", "npm", "cargo", "go"})
VALID_RULE_IDS = frozenset({"SG001", "SG002", "SG003", "SG004", "SG005", "SG006", "SG007", "SG008"})
VALID_SEVERITIES = frozenset({"block", "warn", "off"})
ALLOWED_TOP_KEYS = frozenset(
    {
        "allowlists",
        "internal_prefixes",
        "allow_cross_registry",
        "trusted_orgs",
        "min_age_days",
        "min_downloads",
        "established_min_age_days",
        "established_min_downloads",
        "rules",
        "blocklist_paths",
        "skip_local_actions",
        "skip_docker_actions",
    }
)
DEFAULT_ALLOW_CROSS_REGISTRY = frozenset({"requests", "yaml", "redis", "semver", "dotenv", "toml"})
DEFAULT_MIN_AGE_DAYS = {"pip": 30, "npm": 30, "cargo": 30, "go": 30}
DEFAULT_MIN_DOWNLOADS = {"pip": 100, "npm": 100, "cargo": 100, "go": 0}
DEFAULT_RULES = {
    "SG001": "block",
    "SG002": "block",
    "SG003": "block",
    "SG004": "warn",
    "SG005": "warn",
    "SG006": "warn",
    "SG007": "warn",
    "SG008": "warn",
}
BUNDLED_BLOCKLIST = Path(__file__).resolve().parent / "data" / "blocklist.json"
_NORM_RE = re.compile(r"[-_.]+")


class PolicyError(Exception):
    """Raised when `.slopguard.yml` or a blocklist file is invalid."""


def canonicalize_name(ecosystem: str, name: str) -> str:
    s = name.strip()
    if ecosystem == "pip":
        return _NORM_RE.sub("-", s).lower()
    if ecosystem == "cargo":
        return s.lower().replace("_", "-")
    return s if ecosystem == "go" else s.lower()


def _str_list(val: Any, ctx: str) -> list[str]:
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise PolicyError(f"Expected list of strings for {ctx}")
    return [x.strip() for x in val if x.strip()]


def _non_neg_int(val: Any, ctx: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise PolicyError(f"Expected integer for {ctx}")
    if val < 0:
        raise PolicyError(f"Expected non-negative integer for {ctx}")
    return val


def _eco_str_map(raw: Any, ctx: str) -> dict[str, list[str]]:
    if not isinstance(raw, dict):
        raise PolicyError(f"Expected mapping for {ctx}")
    out: dict[str, list[str]] = {}
    for eco, items in raw.items():
        if eco not in VALID_ECOSYSTEMS:
            raise PolicyError(f"Invalid ecosystem {eco!r} in {ctx}")
        out[eco] = _str_list(items, f"{ctx}.{eco}")
    return out


def _eco_int_map(raw: Any, ctx: str, defaults: dict[str, int]) -> dict[str, int]:
    if not isinstance(raw, dict):
        raise PolicyError(f"Expected mapping for {ctx}")
    out = dict(defaults)
    for eco, val in raw.items():
        if eco not in PACKAGE_ECOSYSTEMS:
            raise PolicyError(f"Invalid ecosystem {eco!r} in {ctx}")
        out[eco] = _non_neg_int(val, f"{ctx}.{eco}")
    return out


def _parse_rules(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise PolicyError("Expected mapping for rules")
    out = dict(DEFAULT_RULES)
    for rid, sev in raw.items():
        if rid not in VALID_RULE_IDS:
            raise PolicyError(f"Unknown rule ID {rid!r}")
        if sev not in VALID_SEVERITIES:
            raise PolicyError(f"Invalid severity {sev!r} for {rid}")
        if rid == "SG008" and sev != "warn":
            raise PolicyError(f"Rule SG008 severity must be 'warn', got {sev!r}")
        out[rid] = sev
    return out


def normalize_repo_rel(entry: str, label: str = "blocklist_paths") -> str:
    """Lexically normalize a repo-relative POSIX path without following working-tree symlinks."""
    if "\x00" in entry:
        raise PolicyError(f"Null byte in {label}")
    if entry.startswith(("/", "\\")) or PurePosixPath(entry).is_absolute() or PureWindowsPath(entry).is_absolute():
        raise PolicyError(f"Absolute paths are not allowed for {label}: {entry}")
    subject = "Blocklist" if label == "blocklist_paths" else label
    parts: list[str] = []
    for part in entry.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                raise PolicyError(f"{subject} path outside repo root: {entry}")
            parts.pop()
            continue
        parts.append(part)
    if not parts:
        raise PolicyError(f"Invalid {label} path: {entry}")
    return "/".join(parts)


def _normalize_bl_rel(entry: str) -> str:
    return normalize_repo_rel(entry, "blocklist_paths")


def _resolve_bl(entry: str, root: Path) -> Path:
    if "\x00" in entry:
        raise PolicyError("Null byte in blocklist_paths")
    cand = Path(entry)
    if cand.is_absolute():
        raise PolicyError(f"Absolute paths are not allowed for blocklist_paths: {entry}")
    resolved = (root / cand).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PolicyError(f"Blocklist path outside repo root: {entry}") from exc
    return resolved


def load_blocklist_from_text(text: str, source: str = "<blocklist>") -> set[tuple[str, str]]:
    """Parse and validate a JSON hallucination blocklist from raw text."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PolicyError(f"Failed to load blocklist {source}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise PolicyError(f"Invalid blocklist schema in {source}")
    entries: set[tuple[str, str]] = set()
    for idx, item in enumerate(data["entries"]):
        if not isinstance(item, dict):
            raise PolicyError(f"Invalid blocklist entry #{idx}")
        eco, name = item.get("ecosystem"), item.get("name")
        if not isinstance(eco, str) or eco not in VALID_ECOSYSTEMS or not isinstance(name, str) or not name.strip():
            raise PolicyError(f"Invalid blocklist entry #{idx} in {source}")
        entries.add((eco, canonicalize_name(eco, name)))
    return entries


def load_blocklist(path: Path) -> set[tuple[str, str]]:
    """Load and validate a JSON hallucination blocklist file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PolicyError(f"Failed to load blocklist {path}: {exc}") from exc
    return load_blocklist_from_text(text, source=str(path))


@dataclass(frozen=True)
class Policy:
    allowlists: dict[str, frozenset[str]] = field(default_factory=dict)
    internal_prefixes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    allow_cross_registry: frozenset[str] = DEFAULT_ALLOW_CROSS_REGISTRY
    trusted_orgs: frozenset[str] = field(default_factory=frozenset)
    min_age_days: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_MIN_AGE_DAYS))
    min_downloads: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_MIN_DOWNLOADS))
    established_min_age_days: int = 365
    established_min_downloads: int = 10000
    rules: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_RULES))
    blocklist: frozenset[tuple[str, str]] = field(default_factory=frozenset)
    skip_local_actions: bool = True
    skip_docker_actions: bool = True

    def is_allowlisted(self, ecosystem: str, name: str) -> bool:
        return canonicalize_name(ecosystem, name) in self.allowlists.get(ecosystem, frozenset())

    def matches_internal_prefix(self, ecosystem: str, name: str) -> bool:
        target = canonicalize_name(ecosystem, name)
        for raw in self.internal_prefixes.get(ecosystem, ()):
            p = canonicalize_name(ecosystem, raw)
            if fnmatch.fnmatchcase(target, p) if "*" in p else target.startswith(p):
                return True
        return False

    def is_trusted_org(self, name_or_owner: str) -> bool:
        return bool(self.trusted_orgs) and name_or_owner.split("/", 1)[0].strip().lower() in self.trusted_orgs

    def is_blocklisted(self, ecosystem: str, name: str) -> bool:
        return (ecosystem, canonicalize_name(ecosystem, name)) in self.blocklist

    def rule_severity(self, rule_id: str) -> str:
        return self.rules.get(rule_id, "warn")


def default_policy(repo_root: Path | None = None) -> Policy:
    del repo_root
    bl = frozenset(load_blocklist(BUNDLED_BLOCKLIST)) if BUNDLED_BLOCKLIST.is_file() else frozenset()
    return Policy(blocklist=bl)


def _parse_policy_data(
    data: Any,
    cfg_label: str,
    root: Path,
    bl: set[tuple[str, str]],
    blocklist_reader: Callable[[str], str | None] | None = None,
) -> Policy:
    if data is None:
        return Policy(blocklist=frozenset(bl))
    if not isinstance(data, dict):
        raise PolicyError(f"Policy file {cfg_label} must contain a YAML mapping")
    unknown = sorted(str(k) for k in data if k not in ALLOWED_TOP_KEYS)
    if unknown:
        raise PolicyError(f"Unknown policy key(s): {', '.join(unknown)}")

    allow_raw = _eco_str_map(data["allowlists"], "allowlists") if "allowlists" in data else {}
    pref_raw = _eco_str_map(data["internal_prefixes"], "internal_prefixes") if "internal_prefixes" in data else {}
    cross = DEFAULT_ALLOW_CROSS_REGISTRY | (
        frozenset(canonicalize_name("pip", x) for x in _str_list(data["allow_cross_registry"], "allow_cross_registry"))
        if "allow_cross_registry" in data
        else frozenset()
    )
    trusted = (
        frozenset(x.lower() for x in _str_list(data["trusted_orgs"], "trusted_orgs"))
        if "trusted_orgs" in data
        else frozenset()
    )
    for entry in _str_list(data.get("blocklist_paths", []), "blocklist_paths"):
        if blocklist_reader is not None:
            rel = _normalize_bl_rel(entry)
            raw_bl = blocklist_reader(rel)
            if raw_bl is None:
                raise PolicyError(f"Blocklist not found in base ref: {entry}")
            bl.update(load_blocklist_from_text(raw_bl, source=rel))
        else:
            bl.update(load_blocklist(_resolve_bl(entry, root)))
    skip_local = data.get("skip_local_actions", True)
    skip_docker = data.get("skip_docker_actions", True)
    if not isinstance(skip_local, bool) or not isinstance(skip_docker, bool):
        raise PolicyError("skip_local_actions and skip_docker_actions must be booleans")

    return Policy(
        allowlists={e: frozenset(canonicalize_name(e, x) for x in v) for e, v in allow_raw.items()},
        internal_prefixes={e: tuple(v) for e, v in pref_raw.items()},
        allow_cross_registry=cross,
        trusted_orgs=trusted,
        min_age_days=_eco_int_map(data["min_age_days"], "min_age_days", DEFAULT_MIN_AGE_DAYS)
        if "min_age_days" in data
        else dict(DEFAULT_MIN_AGE_DAYS),
        min_downloads=_eco_int_map(data["min_downloads"], "min_downloads", DEFAULT_MIN_DOWNLOADS)
        if "min_downloads" in data
        else dict(DEFAULT_MIN_DOWNLOADS),
        established_min_age_days=_non_neg_int(data["established_min_age_days"], "established_min_age_days")
        if "established_min_age_days" in data
        else 365,
        established_min_downloads=_non_neg_int(data["established_min_downloads"], "established_min_downloads")
        if "established_min_downloads" in data
        else 10000,
        rules=_parse_rules(data["rules"]) if "rules" in data else dict(DEFAULT_RULES),
        blocklist=frozenset(bl),
        skip_local_actions=skip_local,
        skip_docker_actions=skip_docker,
    )


def load_policy_from_text(
    text: str,
    repo_root: Path | None = None,
    source: str = "<policy>",
    blocklist_reader: Callable[[str], str | None] | None = None,
) -> Policy:
    """Parse `.slopguard.yml` from raw YAML text strictly (used for `--base` policy loading)."""
    root = (repo_root or Path.cwd()).resolve()
    bl = set(load_blocklist(BUNDLED_BLOCKLIST)) if BUNDLED_BLOCKLIST.is_file() else set()
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise PolicyError(f"Failed to parse YAML policy {source}: {exc}") from exc
    return _parse_policy_data(data, source, root, bl, blocklist_reader=blocklist_reader)


def load_policy(path: Path | None = None, repo_root: Path | None = None) -> Policy:
    """Load `.slopguard.yml` strictly, falling back to defaults when absent."""
    root = (repo_root or Path.cwd()).resolve()
    bl = set(load_blocklist(BUNDLED_BLOCKLIST)) if BUNDLED_BLOCKLIST.is_file() else set()
    cfg = path or (root / ".slopguard.yml")
    if path is None:
        if not cfg.exists() and not cfg.is_symlink():
            return Policy(blocklist=frozenset(bl))
        try:
            cfg.resolve().relative_to(root)
        except ValueError as exc:
            raise PolicyError(f"Policy path outside repo root: {cfg}") from exc
    if not cfg.is_file():
        raise PolicyError(f"Policy file not found: {cfg}")
    try:
        data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PolicyError(f"Failed to parse YAML policy {cfg}: {exc}") from exc
    return _parse_policy_data(data, str(cfg), root, bl)
