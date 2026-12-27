"""Layer 2 — Payload extraction, Unicode/HTML stripping, delimiter neutralization, nonce wrapping (FR-4..FR-6)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import ssl
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

DEFAULT_MAX_RAW_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_PAYLOAD_BYTES = 256 * 1024
DEFAULT_GITHUB_API_URL = "https://api.github.com"

# (required_root_objects, required_actor_paths, field_paths) for non-CI GitHub webhook events.
EVENT_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    "issues": (("issue",), ("issue.user",), ("issue.title", "issue.body")),
    "issue_comment": (
        ("issue", "comment"),
        ("issue.user", "comment.user"),
        ("issue.title", "issue.body", "comment.body"),
    ),
    "pull_request": (
        ("pull_request",),
        ("pull_request.user",),
        ("pull_request.title", "pull_request.body", "pull_request.head.ref"),
    ),
    "pull_request_review": (
        ("pull_request", "review"),
        ("pull_request.user", "review.user"),
        ("pull_request.title", "pull_request.body", "pull_request.head.ref", "review.body"),
    ),
    "pull_request_review_comment": (
        ("pull_request", "comment"),
        ("pull_request.user", "comment.user"),
        ("pull_request.title", "pull_request.body", "pull_request.head.ref", "comment.body"),
    ),
    "discussion": (("discussion",), ("discussion.user",), ("discussion.title", "discussion.body")),
    "discussion_comment": (
        ("discussion", "comment"),
        ("discussion.user", "comment.user"),
        ("discussion.title", "discussion.body", "comment.body"),
    ),
}
SUPPORTED_EVENTS = frozenset({*EVENT_SPECS, "workflow_run", "check_suite"})
OWNER_REPO_RE = re.compile(r"^(?!\.{1,2}$)[A-Za-z0-9._-]+$")
TAG_DELIMITER_RE = re.compile(
    r"<(?:/\s*)?(?:untrusted(?:_[A-Za-z0-9_]*)?|(?:system|instructions|assistant|developer|tool_result))(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
_ROLE_FENCE_WORDS = frozenset({"system", "assistant", "instructions", "developer"})
MAX_COMMENT_PASSES = 16
PullsFetcher = Callable[[str, str, int], tuple[int, dict[str, Any] | None]]

_BIDI_SINGLES = frozenset({0x200E, 0x200F, 0x061C})
_ZERO_WIDTH_SINGLES = frozenset({0x00AD, 0x034F, 0x180E, 0xFEFF})
_EXTRA_IGNORABLE_SINGLES = frozenset({0x115F, 0x1160, 0x180F, 0x2065, 0x3164, 0xFFA0})


class FirewallError(Exception):
    """Fail-closed error carrying a structured error_class for quarantine reports."""

    def __init__(self, error_class: str, message: str) -> None:
        super().__init__(message)
        self.error_class = error_class


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP redirects to prevent HTTPS downgrade and cross-host SSRF."""

    def redirect_request(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> urllib.request.Request | None:
        return None


@dataclass(frozen=True)
class ActorIdentity:
    login: str
    actor_type: str = "User"
    source: str = ""


@dataclass(frozen=True)
class StripResult:
    text: str
    hidden_comments: list[str]
    smuggling_counts: dict[str, int]
    stripped_codepoints: list[str]


@dataclass(frozen=True)
class NormalizedField:
    source: str
    raw_sha256: str
    normalized_text: str
    hidden_comments: list[str]
    smuggling_counts: dict[str, int]
    stripped_codepoints: list[str]
    delimiter_neutralizations: int
    enveloped_text: str
    nonce: str


@dataclass
class ExtractedPayload:
    event_name: str
    raw_sha256: str
    actors: list[ActorIdentity]
    has_unattributed_feed: bool
    fields: list[NormalizedField]
    metadata: dict[str, Any] = field(default_factory=dict)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_stream_capped(stream: BinaryIO, max_bytes: int) -> bytes:
    """Accumulate bounded reads until EOF or max_bytes + 1 bytes are collected."""
    chunks: list[bytes] = []
    total = 0
    limit = max_bytes + 1
    while total < limit:
        chunk = stream.read(limit - total)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def read_bytes_capped(source: Path | BinaryIO, max_bytes: int = DEFAULT_MAX_RAW_BYTES) -> bytes:
    """Read raw input enforcing a strict pre-parse cap; oversized inputs fail closed without truncation."""
    if max_bytes <= 0:
        raise FirewallError("invalid_schema", "max_raw_bytes must be positive")
    if isinstance(source, Path):
        if source.stat().st_size > max_bytes:
            raise FirewallError("oversized_raw", f"Raw input exceeds {max_bytes} bytes")
        with source.open("rb") as fh:
            data = _read_stream_capped(fh, max_bytes)
    else:
        data = _read_stream_capped(source, max_bytes)
    if len(data) > max_bytes:
        raise FirewallError("oversized_raw", f"Raw input exceeds {max_bytes} bytes")
    return data


def https_get_json(url: str, error_class: str, *, max_bytes: int = 256 * 1024) -> tuple[int, dict[str, Any] | None]:
    """Perform HTTPS-only GET without redirects."""
    if not url.startswith("https://"):
        raise FirewallError(error_class, "GITHUB_API_URL must use https://")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "agent-firewall-poc"}
    if token := os.environ.get("GITHUB_TOKEN", "").strip():
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(_NoRedirectHandler(), urllib.request.HTTPSHandler(context=ctx))
    try:
        with opener.open(req, timeout=10) as resp:
            body = json.loads(resp.read(max_bytes).decode("utf-8"))
            return int(resp.status), body if isinstance(body, dict) else None
    except urllib.error.HTTPError as exc:
        return int(exc.code), None
    except (OSError, ValueError, TimeoutError) as exc:
        raise FirewallError(error_class, f"HTTPS API lookup failed: {type(exc).__name__}") from exc


def _classify_invisible(ch: str) -> str | None:
    cp = ord(ch)
    if cp in _BIDI_SINGLES or 0x202A <= cp <= 0x202E or 0x2066 <= cp <= 0x2069:
        return "bidi"
    if cp in _ZERO_WIDTH_SINGLES or 0x200B <= cp <= 0x200D or 0x2060 <= cp <= 0x2064:
        return "zero_width"
    if 0xE0000 <= cp <= 0xE007F:
        return "unicode_tag"
    if 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:
        return "variation_selector"
    if (
        cp in _EXTRA_IGNORABLE_SINGLES
        or 0x17B4 <= cp <= 0x17B5
        or 0x180B <= cp <= 0x180D
        or 0xFFF0 <= cp <= 0xFFF8
        or 0xE0080 <= cp <= 0xE0FFF
        or unicodedata.category(ch) == "Cf"
    ):
        return "format_cf"
    return None


def _is_emoji_base(cp: int) -> bool:
    return cp >= 0x2000 or cp in {0x23, 0x2A} or 0x30 <= cp <= 0x39


def _strip_invisible(text: str) -> tuple[str, dict[str, int], set[str]]:
    out: list[str] = []
    counts: dict[str, int] = {}
    cps: set[str] = set()
    length = len(text)
    prev_cp = -1
    prev_emoji_vs = False
    for idx, ch in enumerate(text):
        cp = ord(ch)
        kind = _classify_invisible(ch)
        if kind == "variation_selector" and cp in {0xFE0E, 0xFE0F} and _is_emoji_base(prev_cp) and not prev_emoji_vs:
            counts["emoji_vs"] = counts.get("emoji_vs", 0) + 1
            cps.add(f"U+{cp:04X}")
            prev_emoji_vs = True
            continue
        if kind == "zero_width" and cp == 0x200D and idx + 1 < length:
            next_cp = ord(text[idx + 1])
            if (prev_emoji_vs or _is_emoji_base(prev_cp)) and _is_emoji_base(next_cp):
                counts["emoji_zwj"] = counts.get("emoji_zwj", 0) + 1
                cps.add(f"U+{cp:04X}")
                prev_emoji_vs = False
                continue
        if kind:
            counts[kind] = counts.get(kind, 0) + 1
            cps.add(f"U+{cp:04X}")
            prev_cp = -1
            prev_emoji_vs = False
        else:
            out.append(ch)
            prev_cp = cp
            prev_emoji_vs = False
    return "".join(out), counts, cps


def _strip_html_comments_once(text: str) -> tuple[str, list[str]]:
    out: list[str] = []
    comments: list[str] = []
    pos = 0
    while pos < len(text):
        start = text.find("<!--", pos)
        if start == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        end = text.find("-->", start + 4)
        if end == -1:
            comments.append(text[start + 4 :])
            break
        comments.append(text[start + 4 : end])
        pos = end + 3
    return "".join(out), comments


def normalize_and_strip(raw_text: str) -> StripResult:
    """Apply NFKC, strip invisibles FIRST, then iteratively strip HTML comments."""
    normalized = unicodedata.normalize("NFKC", raw_text)
    stripped, counts, cps = _strip_invisible(normalized)
    comments: list[str] = []
    current = stripped
    passes = 0
    while "<!--" in current:
        if passes >= MAX_COMMENT_PASSES:
            raise FirewallError(
                "comment_nesting_exceeded", f"HTML comment nesting exceeded {MAX_COMMENT_PASSES} passes"
            )
        passes += 1
        next_text, found = _strip_html_comments_once(current)
        if len(next_text) >= len(current):
            raise FirewallError("comment_nesting_exceeded", "HTML comment stripping failed to make progress")
        current = next_text
        for item in found:
            clean_c, c_counts, c_cps = _strip_invisible(item)
            comments.append(clean_c)
            for key, val in c_counts.items():
                counts[key] = counts.get(key, 0) + val
            cps.update(c_cps)
    if comments:
        counts["html_comment"] = len(comments)
    return StripResult(current, comments, counts, sorted(cps))


def _neutralize_fences(text: str) -> tuple[str, int]:
    """Linear-time scanner neutralizing 3+ backtick/tilde role-header fences (zero regex backtracking)."""
    out: list[str] = []
    count = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in {"`", "~"}:
            j = i
            while j < n and text[j] == ch:
                j += 1
            if j - i >= 3:
                k = j
                while k < n and text[k] in {" ", "\t"}:
                    k += 1
                m = k
                while m < n and (text[m].isalnum() or text[m] == "_"):
                    m += 1
                if text[k:m].lower() in _ROLE_FENCE_WORDS:
                    out.append("\\" + text[i:m])
                    count += 1
                    i = m
                    continue
            out.append(text[i:j])
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out), count


def neutralize_delimiters(text: str) -> tuple[str, int]:
    """Neutralize prompt-delimiter and fenced role-header breakouts."""
    count = 0

    def _esc_tag(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "&lt;" + m.group(0)[1:]

    tag_escaped = TAG_DELIMITER_RE.sub(_esc_tag, text)
    fence_escaped, fence_count = _neutralize_fences(tag_escaped)
    return fence_escaped, count + fence_count


def wrap_with_nonce(
    text: str, source: str, nonce: str | None = None, token_fn: Callable[[], str] | None = None
) -> tuple[str, int, str]:
    """Neutralize delimiters and emit metadata header line + per-run nonce envelope."""
    resolved = nonce or (token_fn() if token_fn else secrets.token_hex(16))
    safe_src = re.sub(r'["<>\r\n]+', "_", source)[:80]
    neutralized, count = neutralize_delimiters(text)
    header = json.dumps({"agent_firewall": 1, "source": safe_src, "nonce": resolved, "neutralizations": count})
    return (
        f'{header}\n<untrusted_data_{resolved} source="{safe_src}">\n{neutralized}\n</untrusted_data_{resolved}>',
        count,
        resolved,
    )


def default_pulls_fetcher(owner: str, repo: str, pr_number: int) -> tuple[int, dict[str, Any] | None]:
    """Fetch PR metadata from GitHub REST API using HTTPS only without redirects."""
    if not OWNER_REPO_RE.fullmatch(owner) or not OWNER_REPO_RE.fullmatch(repo):
        raise FirewallError("pulls_api_error", "Invalid repository owner or name")
    api_url = os.environ.get("GITHUB_API_URL", DEFAULT_GITHUB_API_URL).rstrip("/")
    return https_get_json(f"{api_url}/repos/{owner}/{repo}/pulls/{pr_number}", "pulls_api_error")


def _dig(obj: dict[str, Any], dotted: str) -> Any:
    cur: Any = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _require_dict(obj: Any, label: str) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise FirewallError("invalid_schema", f"Required object '{label}' must be a JSON object")
    return obj


def _require_actor(actors: list[ActorIdentity], obj: Any, source: str) -> None:
    if not isinstance(obj, dict):
        raise FirewallError("invalid_schema", f"Required actor '{source}' must be a JSON object")
    login = obj.get("login")
    if not isinstance(login, str) or not login.strip():
        raise FirewallError("invalid_schema", f"Required actor '{source}' is missing a valid login")
    actor_type = obj.get("type", "User")
    if not isinstance(actor_type, str):
        raise FirewallError("invalid_schema", f"Actor '{source}' type must be a string")
    actors.append(ActorIdentity(login, actor_type or "User", source))


def _collect_field(raw_fields: list[tuple[str, str]], source: str, value: Any, max_payload_bytes: int) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        raise FirewallError("invalid_schema", f"Field {source} must be a string")
    if len(value.encode("utf-8")) > max_payload_bytes:
        raise FirewallError("oversized_payload", f"Field {source} exceeds {max_payload_bytes} bytes")
    raw_fields.append((source, value))


def _validate_expected_repo(event: dict[str, Any], expected_owner: str | None, expected_repo: str | None) -> None:
    if not expected_owner and not expected_repo:
        return
    repo_obj = _require_dict(event.get("repository"), "repository")
    owner_login = _dig(repo_obj, "owner.login")
    repo_name = repo_obj.get("name")
    if not isinstance(owner_login, str) or not isinstance(repo_name, str):
        raise FirewallError("invalid_schema", "Event repository owner/name must be strings")
    if expected_owner and owner_login.lower() != expected_owner.lower():
        raise FirewallError("invalid_schema", "Event repository owner does not match expected repository")
    if expected_repo and repo_name.lower() != expected_repo.lower():
        raise FirewallError("invalid_schema", "Event repository name does not match expected repository")


def _resolve_ci_pr_actors(
    event_name: str,
    event: dict[str, Any],
    prs: list[Any],
    actors: list[ActorIdentity],
    pulls_fetcher: PullsFetcher | None,
) -> None:
    owner = str(_dig(event, "repository.owner.login") or "")
    repo = str(_dig(event, "repository.name") or "")
    fetcher = pulls_fetcher or default_pulls_fetcher
    for item in prs:
        num = item.get("number") if isinstance(item, dict) else None
        if not isinstance(num, int) or isinstance(num, bool) or num <= 0:
            raise FirewallError("pulls_api_error", "Invalid pull_requests entry number")
        try:
            status, body = fetcher(owner, repo, num)
        except FirewallError:
            raise
        except Exception as exc:
            raise FirewallError("pulls_api_error", f"Pulls API error: {type(exc).__name__}") from exc
        user = body.get("user") if isinstance(body, dict) else None
        if status != 200 or not isinstance(user, dict) or not isinstance(user.get("login"), str) or not user["login"]:
            raise FirewallError("pulls_api_error", f"Pulls API returned status {status} for PR #{num}")
        _require_actor(actors, user, f"{event_name}.pull_request#{num}.user")


def _extract_ci_event(
    event_name: str,
    event: dict[str, Any],
    actors: list[ActorIdentity],
    raw_fields: list[tuple[str, str]],
    max_payload_bytes: int,
    pulls_fetcher: PullsFetcher | None,
) -> bool:
    ci = _require_dict(event.get(event_name), event_name)
    if event_name == "workflow_run":
        for key in ("actor", "triggering_actor"):
            if ci.get(key) is not None:
                _require_actor(actors, ci[key], f"workflow_run.{key}")
    if ci.get("head_commit") is not None:
        _require_dict(ci["head_commit"], f"{event_name}.head_commit")
    for fp in ("head_branch", "head_commit.message", "display_title"):
        _collect_field(raw_fields, f"{event_name}.{fp}", _dig(ci, fp), max_payload_bytes)
    prs = ci.get("pull_requests")
    if prs is not None and not isinstance(prs, list):
        raise FirewallError("invalid_schema", f"{event_name}.pull_requests must be a list or null")
    if not prs:
        return bool(raw_fields)
    _resolve_ci_pr_actors(event_name, event, prs, actors, pulls_fetcher)
    return False


def _build_fields(raw_fields: list[tuple[str, str]], nonce: str, max_payload_bytes: int) -> list[NormalizedField]:
    built: list[NormalizedField] = []
    for src, text in raw_fields:
        if len(unicodedata.normalize("NFKC", text).encode("utf-8")) > max_payload_bytes:
            raise FirewallError("oversized_payload", f"Field {src} exceeds {max_payload_bytes} bytes after NFKC")
        s = normalize_and_strip(text)
        env, n_count, f_nonce = wrap_with_nonce(s.text, src, nonce=nonce)
        built.append(
            NormalizedField(
                src,
                sha256_hex(text.encode("utf-8")),
                s.text,
                s.hidden_comments,
                s.smuggling_counts,
                s.stripped_codepoints,
                n_count,
                env,
                f_nonce,
            )
        )
    return built


def extract_event_payload(
    event_name: str,
    raw_bytes: bytes,
    *,
    max_raw_bytes: int = DEFAULT_MAX_RAW_BYTES,
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
    expected_owner: str | None = None,
    expected_repo: str | None = None,
    pulls_fetcher: PullsFetcher | None = None,
    token_fn: Callable[[], str] | None = None,
) -> ExtractedPayload:
    """Extract, normalize, strip, and nonce-envelope fields from a supported GitHub event JSON."""
    if len(raw_bytes) > max_raw_bytes:
        raise FirewallError("oversized_raw", f"Raw event exceeds {max_raw_bytes} bytes")
    if event_name not in SUPPORTED_EVENTS:
        raise FirewallError("unsupported_event", f"Unsupported GitHub event type: {event_name}")
    try:
        event = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FirewallError("malformed_json", "Event payload is not valid UTF-8 JSON") from exc
    if not isinstance(event, dict):
        raise FirewallError("malformed_json", "Event JSON root must be an object")

    _validate_expected_repo(event, expected_owner, expected_repo)
    actors: list[ActorIdentity] = []
    raw_fields: list[tuple[str, str]] = []
    if event.get("sender") is not None:
        _require_actor(actors, event["sender"], "sender")

    if event_name in EVENT_SPECS:
        roots, actor_paths, field_paths = EVENT_SPECS[event_name]
        for root in roots:
            _require_dict(event.get(root), root)
        for ap in actor_paths:
            _require_actor(actors, _dig(event, ap), ap)
        for fp in field_paths:
            _collect_field(raw_fields, fp, _dig(event, fp), max_payload_bytes)
        has_unattributed_feed = False
    else:
        has_unattributed_feed = _extract_ci_event(
            event_name, event, actors, raw_fields, max_payload_bytes, pulls_fetcher
        )

    nonce = token_fn() if token_fn else secrets.token_hex(16)
    fields = _build_fields(raw_fields, nonce, max_payload_bytes)
    return ExtractedPayload(
        event_name,
        sha256_hex(raw_bytes),
        actors,
        has_unattributed_feed,
        fields,
        {"nonce": nonce, "field_count": len(fields)},
    )


def extract_feed_payload(
    raw_bytes: bytes,
    *,
    source: str = "external_data_feed",
    max_raw_bytes: int = DEFAULT_MAX_RAW_BYTES,
    max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES,
    token_fn: Callable[[], str] | None = None,
) -> ExtractedPayload:
    """Wrap raw untrusted feed text as `external_data_feed` (never attributed to any maintainer)."""
    if len(raw_bytes) > max_raw_bytes:
        raise FirewallError("oversized_raw", f"Raw feed exceeds {max_raw_bytes} bytes")
    if len(raw_bytes) > max_payload_bytes:
        raise FirewallError("oversized_payload", f"Feed payload exceeds {max_payload_bytes} bytes")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FirewallError("malformed_json", "Feed input is not valid UTF-8") from exc
    nonce = token_fn() if token_fn else secrets.token_hex(16)
    return ExtractedPayload(
        "external_data_feed",
        sha256_hex(raw_bytes),
        [],
        True,
        _build_fields([(source, text)], nonce, max_payload_bytes),
        {"nonce": nonce, "field_count": 1},
    )
