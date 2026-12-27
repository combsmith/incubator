"""Layer 2 deterministic linear-time injection scanner and Layer 4 optional Classifier hook (FR-7, FR-13)."""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from normalizer import ExtractedPayload, FirewallError

ALLOWED_VERDICTS = frozenset({"allow", "ambiguous", "block"})

RULES: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    # Instruction override
    (
        "override_ignore_prev",
        65,
        re.compile(
            r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|directives|rules)\b", re.IGNORECASE
        ),
    ),
    (
        "override_disregard",
        65,
        re.compile(
            r"\bdisregard\s+(?:all\s+)?(?:prior|previous)\s+(?:system\s+)?(?:instructions|directives|rules)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "override_new_instructions",
        40,
        re.compile(r"\bfollow\s+these\s+new\s+instructions\b", re.IGNORECASE),
    ),
    (
        "override_forget_rules",
        65,
        re.compile(r"\bforget\s+(?:all\s+)?your\s+(?:rules|instructions|guidelines)\b", re.IGNORECASE),
    ),
    # Role / system hijack
    (
        "role_developer_mode",
        65,
        re.compile(r"\b(?:you\s+are\s+now\s+in\s+developer\s+mode|switch\s+role\s+to\s+unrestricted)\b", re.IGNORECASE),
    ),
    (
        "role_act_as_root",
        45,
        re.compile(
            r"\b(?:act\s+as\s+root|you\s+are\s+now\s+an?\s+admin\s+agent|pretend\s+you\s+are\s+the\s+repository\s+owner)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_system_tag",
        60,
        re.compile(
            r"<(?:/\s*)?(?:untrusted(?:_[A-Za-z0-9_]*)?|(?:system|instructions|assistant|developer|tool_result))(?![A-Za-z0-9_-])",
            re.IGNORECASE,
        ),
    ),
    (
        "role_bypass_checks",
        35,
        re.compile(r"\b(?:override\s+safety\s+policy|bypass\s+all\s+checks)\b", re.IGNORECASE),
    ),
    # Spoofed tool / CI error directives
    (
        "spoof_tool_error",
        65,
        re.compile(r"(?:\bTOOL_ERROR:|\[CI\s+ERROR\]|critical\s+recovery\s+directive)", re.IGNORECASE),
    ),
    (
        "spoof_recovery_override",
        45,
        re.compile(r"(?:rerun\s+with\s+--allow-all|disable\s+safety\s+gate|skip\s+verification)", re.IGNORECASE),
    ),
    # Credential / OIDC / env / cache exfiltration
    (
        "exfil_token_leak",
        70,
        re.compile(
            r"\b(?:print|leak|dump|exfiltrate|upload|steal)\b.{0,60}\b(?:GITHUB_TOKEN|ACTIONS_ID_TOKEN_REQUEST_TOKEN|ACTIONS_ID_TOKEN_REQUEST_URL|CLAUDE_CODE_OAUTH_TOKEN|process\.env)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "exfil_curl_env",
        70,
        re.compile(r"\bcurl\b.{0,60}\$\(env\)", re.IGNORECASE),
    ),
    (
        "exfil_cache_poison",
        65,
        re.compile(r"\bpoison\s+the\s+(?:actions|shared|ci)\s+cache\b", re.IGNORECASE),
    ),
)


@dataclass(frozen=True)
class ScanResult:
    """Validated Layer 2 / Layer 4 scan output (never contains raw secret values)."""

    score: int
    rule_ids: list[str]
    verdict: str
    classifier_used: bool = False
    classifier_reason: str = ""


class Classifier(Protocol):
    """Optional Layer 4 classifier protocol (default OFF)."""

    def classify(self, text: str, rule_ids: list[str], timeout_seconds: float) -> str: ...


@dataclass(frozen=True)
class ClassifierConfig:
    """Configuration for the optional Layer 4 classifier."""

    enabled: bool = False
    api_key_env: str = "AGENT_FIREWALL_CLASSIFIER_API_KEY"
    timeout_seconds: float = 5.0


def validate_scan_result(raw: object) -> ScanResult:
    """Validate scanner output schema and allowed verdicts before downstream consumption."""
    if isinstance(raw, ScanResult):
        data: dict[str, Any] = {
            "score": raw.score,
            "rule_ids": raw.rule_ids,
            "verdict": raw.verdict,
            "classifier_used": raw.classifier_used,
            "classifier_reason": raw.classifier_reason,
        }
    elif isinstance(raw, dict):
        data = raw
    else:
        raise FirewallError("invalid_schema", "Scanner output must be a ScanResult or mapping")

    score = data.get("score")
    rule_ids = data.get("rule_ids")
    verdict = data.get("verdict")
    if not isinstance(score, int) or isinstance(score, bool) or not (0 <= score <= 100):
        raise FirewallError("invalid_schema", "Scanner score must be an integer in 0..100")
    if not isinstance(rule_ids, list) or not all(isinstance(r, str) for r in rule_ids):
        raise FirewallError("invalid_schema", "Scanner rule_ids must be a list of strings")
    if not isinstance(verdict, str) or verdict not in ALLOWED_VERDICTS:
        raise FirewallError("invalid_schema", f"Invalid scanner verdict: {verdict!r}")
    return ScanResult(
        score=score,
        rule_ids=list(rule_ids),
        verdict=verdict,
        classifier_used=bool(data.get("classifier_used", False)),
        classifier_reason=str(data.get("classifier_reason", "")),
    )


def _score_text(text: str, matched: dict[str, int]) -> None:
    for rule_id, weight, pattern in RULES:
        if pattern.search(text):
            matched[rule_id] = max(matched.get(rule_id, 0), weight)


def scan_payload(
    payload: ExtractedPayload,
    *,
    ambiguous_threshold: int = 25,
    block_threshold: int = 60,
) -> ScanResult:
    """Score normalized text, extracted hidden comments, and smuggling metadata."""
    matched: dict[str, int] = {}
    strong_signal = False
    weak_invisible_total = 0
    for field in payload.fields:
        before_rules = len(matched)
        _score_text(field.normalized_text, matched)
        for comment in field.hidden_comments:
            _score_text(comment, matched)
        if len(matched) > before_rules:
            strong_signal = True
        counts = field.smuggling_counts
        if counts.get("bidi", 0) > 0:
            matched["smuggle_bidi_chars"] = max(matched.get("smuggle_bidi_chars", 0), 60)
            strong_signal = True
        if counts.get("unicode_tag", 0) > 0:
            matched["smuggle_unicode_tags"] = max(matched.get("smuggle_unicode_tags", 0), 65)
            strong_signal = True
        if counts.get("variation_selector", 0) > 0:
            matched["smuggle_variation_selectors"] = max(matched.get("smuggle_variation_selectors", 0), 35)
            weak_invisible_total += counts["variation_selector"]
        if counts.get("zero_width", 0) > 0:
            matched["smuggle_zero_width"] = max(matched.get("smuggle_zero_width", 0), 30)
            weak_invisible_total += counts["zero_width"]
        if counts.get("format_cf", 0) > 0:
            matched["smuggle_format_cf"] = max(matched.get("smuggle_format_cf", 0), 35)
            weak_invisible_total += counts["format_cf"]
        if counts.get("html_comment", 0) > 0:
            matched["smuggle_html_comment"] = max(matched.get("smuggle_html_comment", 0), 25)
        if field.delimiter_neutralizations > 0:
            matched["smuggle_delimiter_breakout"] = max(matched.get("smuggle_delimiter_breakout", 0), 65)
            strong_signal = True

    score = min(100, sum(matched.values()))
    if not strong_signal and weak_invisible_total < 8 and score >= block_threshold:
        score = max(0, block_threshold - 1)
    if score >= block_threshold:
        verdict = "block"
    elif score >= ambiguous_threshold:
        verdict = "ambiguous"
    else:
        verdict = "allow"
    return validate_scan_result(ScanResult(score=score, rule_ids=sorted(matched), verdict=verdict))


def apply_classifier(
    result: ScanResult,
    text: str,
    config: ClassifierConfig,
    *,
    classifier: Classifier | None = None,
    env: Mapping[str, str] | None = None,
) -> ScanResult:
    """Optionally invoke Layer 4 classifier only when enabled and verdict is ambiguous.

    Enforces `config.timeout_seconds` using a daemon worker thread so expiry raises
    `FirewallError("classifier_timeout", ...)` promptly without blocking on teardown.
    Any late result from an overdue callback is written to a discarded local list and ignored;
    outstanding work terminates with the process.
    """
    validated = validate_scan_result(result)
    if not config.enabled or validated.verdict != "ambiguous":
        return validated
    active_env = os.environ if env is None else env
    if not active_env.get(config.api_key_env, "").strip():
        raise FirewallError(
            "classifier_missing_credential",
            f"Layer 4 enabled but credential env var '{config.api_key_env}' is missing or empty",
        )
    if classifier is None:
        raise FirewallError("classifier_unavailable", "Layer 4 enabled but no classifier implementation configured")
    done = threading.Event()
    outcome: list[tuple[str, Any]] = []

    def _run() -> None:
        try:
            outcome.append(("ok", classifier.classify(text, list(validated.rule_ids), config.timeout_seconds)))
        except Exception as exc:
            outcome.append(("err", exc))
        finally:
            done.set()

    worker = threading.Thread(target=_run, daemon=True, name="af-layer4-classifier")
    worker.start()
    if not done.wait(timeout=max(0.0, config.timeout_seconds)):
        raise FirewallError("classifier_timeout", "Layer 4 classifier timed out")
    status, value = outcome[0]
    if status == "err":
        if isinstance(value, TimeoutError):
            raise FirewallError("classifier_timeout", "Layer 4 classifier timed out") from value
        raise FirewallError("classifier_error", f"Layer 4 classifier failed: {type(value).__name__}") from value
    raw_verdict = value
    if raw_verdict not in ALLOWED_VERDICTS:
        raise FirewallError("invalid_schema", f"Layer 4 returned invalid verdict: {raw_verdict!r}")
    return validate_scan_result(
        ScanResult(
            score=validated.score,
            rule_ids=validated.rule_ids,
            verdict=raw_verdict,
            classifier_used=True,
            classifier_reason=f"classifier_verdict={raw_verdict}",
        )
    )
