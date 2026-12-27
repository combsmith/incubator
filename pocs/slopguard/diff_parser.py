"""Unified git diff and full-manifest dependency extractor (FR-1, FR-2, FR-8)."""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

from models import Dependency

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_GIT = re.compile(r"\bgit\s+clone\s+(https://[^\s`'\"]+)")
_GH = re.compile(r"\bgh\s+repo\s+clone\s+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
_GHURL = re.compile(r"(https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
_SEG_SPLIT = re.compile(r"[|;&]+")
_CMD_TOK = re.compile(r"\b(npx|uvx)\s+([^`'\"]+)")
_HINTS = frozenset({"install", "skill", "clone", "curl", "wget", "download"})
_NPM_SECS = frozenset({"dependencies", "devDependencies", "peerDependencies", "optionalDependencies"})
_NPM_SKIP_PREFS = ("workspace:", "file:", "link:", "portal:", "git+", "github:", "https://", "ht" + "tp://")
_CRG_SECS = frozenset({"dependencies", "dev-dependencies", "build-dependencies"})
_GO_BLKS = frozenset({"require", "exclude", "replace", "retract"})
_GO_DIRS = frozenset({"module", "go", "replace", "exclude", "retract", "toolchain"})
_PY_META = frozenset(
    {
        "name",
        "version",
        "description",
        "readme",
        "requires-python",
        "license",
        "authors",
        "maintainers",
        "keywords",
        "classifiers",
        "urls",
        "scripts",
        "gui-scripts",
        "entry-points",
        "dynamic",
    }
)
_CRG_META = frozenset(
    {
        "name",
        "version",
        "edition",
        "rust-version",
        "authors",
        "description",
        "license",
        "license-file",
        "readme",
        "homepage",
        "documentation",
        "repository",
        "keywords",
        "categories",
        "workspace",
        "build",
        "links",
        "publish",
        "default-run",
        "resolver",
    }
)
_NPM_META = frozenset(
    {
        "name",
        "version",
        "description",
        "main",
        "module",
        "types",
        "typings",
        "license",
        "author",
        "homepage",
        "repository",
        "private",
        "type",
        "sideEffects",
        "packageManager",
        "files",
        "bin",
        "workspaces",
        "engines",
        "browserslist",
    }
)
_PIP_SKIP_PREFS = ("-", "git+", "svn+", "hg+", "bzr+", "file:", "/", "./", "../", "ht" + "tp:", "https:")
_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache"})
_PH = frozenset(
    {
        "org",
        "owner",
        "user",
        "your-org",
        "your-repo",
        "your_org",
        "your_repo",
        "my-org",
        "my-repo",
        "foo",
        "bar",
        "repo",
        "project",
    }
)
_RFC_H = frozenset({"example.com", "example.org", "example.net"})
_RFC_S = (".example", ".invalid", ".localhost", ".test")
_EXACT = {
    "pyproject.toml": "pyproject",
    "package.json": "package_json",
    "package-lock.json": "package_lock",
    "Cargo.toml": "cargo_toml",
    "Cargo.lock": "cargo_lock",
    "go.mod": "go_mod",
}
_DOC_EXT = frozenset({".md", ".sh", ".bash", ".zsh"})
_AGENT = frozenset({"AGENTS.md", "CLAUDE.md", "SKILL.md"})
_TRIM = "`'\"),.;:"
_NON_REG_PATH_RE = re.compile(r"\b(?:path|git|url|file)\s*=")
_WS_TRUE_RE = re.compile(r"\bworkspace\s*=\s*true\b")
_PEP440_OPS = "=<>!~@"


@dataclass(frozen=True)
class AddedLine:
    path: str
    line: int
    content: str


# Linear string parsers (avoid backtracking regexes).


def _strip_bom(text: str) -> str:
    return text.removeprefix("\ufeff")


def _split_lf(text: str) -> list[str]:
    """Split text strictly on LF (`\\n`), stripping optional trailing CR per line."""
    lines = [ln.removesuffix("\r") for ln in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _iter_quoted_strings(text: str) -> list[str]:
    """Linearly extract quote-matched strings (`\"...\"` or `'...'`) respecting backslash escapes."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n and text[i + 1] in (q, "\\"):
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if c == q:
                    closed = True
                    i += 1
                    break
                buf.append(c)
                i += 1
            if closed and buf:
                out.append("".join(buf))
            continue
        i += 1
    return out


def _read_json_str(s: str, start: int) -> tuple[str, int] | None:
    if start >= len(s) or s[start] != '"':
        return None
    i = start + 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            try:
                val = json.loads(s[start : i + 1])
            except json.JSONDecodeError:
                return None
            return (val, i + 1) if isinstance(val, str) else None
        i += 1
    return None


def _json_pairs(line: str) -> list[tuple[str, str]]:
    """Linearly extract all `\"key\": \"value\"` string pairs on a single line."""
    pairs: list[tuple[str, str]] = []
    i, n = 0, len(line)
    while i < n:
        while i < n and line[i] in " \t,":
            i += 1
        if i >= n or line[i] != '"':
            break
        k_res = _read_json_str(line, i)
        if k_res is None:
            break
        key, i = k_res
        while i < n and line[i] in " \t":
            i += 1
        if i >= n or line[i] != ":":
            break
        i += 1
        while i < n and line[i] in " \t":
            i += 1
        v_res = _read_json_str(line, i)
        if v_res is None:
            break
        val, i = v_res
        pairs.append((key, val))
    return pairs


def _toml_section(line: str) -> str | None:
    s = _strip_hash_comment(line).strip()
    if len(s) >= 4 and s.startswith("[[") and s.endswith("]]") and "]" not in s[2:-2]:
        return s.strip()
    if len(s) >= 2 and s[0] == "[" and s[-1] == "]" and "]" not in s[1:-1]:
        return s[1:-1].strip()
    return None


def _strip_matching_quotes(raw: str) -> str:
    s = raw.strip()
    return s[1:-1] if len(s) >= 2 and s[0] in ('"', "'") and s[-1] == s[0] else s


def _toml_bracket_delta(line: str) -> int:
    """Count `[` minus `]` outside TOML comments and quoted strings."""
    s = _strip_hash_comment(line)
    delta = 0
    quote: str | None = None
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "[":
            delta += 1
        elif ch == "]":
            delta -= 1
        i += 1
    return delta


def _poetry_array_has_registry_source(rhs_clean: str) -> bool:
    """Return True unless every top-level `{...}` dict in a Poetry constraint array is path/git/url/file."""
    dicts: list[str] = []
    depth = 0
    start = -1
    quote: str | None = None
    i, n = 0, len(rhs_clean)
    while i < n:
        ch = rhs_clean[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start >= 0:
                    dicts.append(rhs_clean[start : i + 1])
                    start = -1
        i += 1
    if not dicts:
        return True
    return any(not _NON_REG_PATH_RE.search(item) for item in dicts)


def _dotted_cargo_dep_key(cargo_key: str) -> tuple[str, str] | None:
    parts = _split_toml_key_path(cargo_key)
    if not parts or len(parts) < 2:
        return None
    if parts[0] in _CRG_SECS:
        return parts[1], (parts[-1] if len(parts) >= 3 else "")
    if len(parts) >= 3 and parts[0] == "workspace" and parts[1] == "dependencies":
        return parts[2], (parts[-1] if len(parts) >= 4 else "")
    if len(parts) >= 4 and parts[0] == "target" and parts[2] in _CRG_SECS:
        return parts[3], (parts[-1] if len(parts) >= 5 else "")
    return None


def _leading_quoted(line: str) -> str | None:
    s = line.lstrip()
    if not s or s[0] not in ('"', "'"):
        return None
    q = s[0]
    end = s.find(q, 1)
    return s[1:end] if end > 1 else None


def _toml_kv(line: str) -> tuple[str, str] | None:
    s = line.strip()
    if s.startswith(('"', "'")):
        q = s[0]
        end_k = s.find(q, 1)
        if end_k <= 1:
            return None
        rest = s[end_k + 1 :].lstrip()
        if not rest.startswith("="):
            return None
        return s[1:end_k], rest[1:].strip()
    key, sep, rhs = s.partition("=")
    if not sep:
        return None
    k = key.strip()
    if not k or not all(c.isalnum() or c in "_.-" for c in k):
        return None
    return k, rhs.strip()


def _toml_str_field(text: str, field_name: str) -> str | None:
    needle = field_name + " ="
    alt = field_name + "="
    for chunk in _split_lf(text.replace(",", "\n")):
        kv = _toml_kv(chunk)
        if kv and kv[0] == field_name:
            val = _leading_quoted(kv[1])
            if val is not None:
                return val
    # Inline table fallback without leading newline
    idx = text.find(needle)
    if idx < 0:
        idx = text.find(alt)
    if idx >= 0:
        _, _, after = text[idx:].partition("=")
        return _leading_quoted(after)
    return None


def _json_kv(line: str) -> tuple[str, str] | None:
    s = line.strip().rstrip(",").strip()
    k_res = _read_json_str(s, 0)
    if k_res is None:
        return None
    key, idx = k_res
    rest = s[idx:].lstrip()
    if not rest.startswith(":"):
        return None
    val_s = rest[1:].lstrip()
    v_res = _read_json_str(val_s, 0)
    if v_res is None or val_s[v_res[1] :].strip():
        return None
    return key, v_res[0]


def _json_key_only(line: str) -> str | None:
    s = line.strip()
    k_res = _read_json_str(s, 0)
    if k_res is None:
        return None
    key, idx = k_res
    return key if s[idx:].strip() == ":" else None


def _json_str_only(line: str) -> str | None:
    s = line.strip().rstrip(",").strip()
    v_res = _read_json_str(s, 0)
    if v_res is None or s[v_res[1] :].strip():
        return None
    return v_res[0]


def _brace_delta(line: str) -> int:
    """Count `{` minus `}` outside JSON double-quoted string literals."""
    delta = 0
    in_str = False
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            delta += 1
        elif ch == "}":
            delta -= 1
        i += 1
    return delta


def _toml_brace_delta(line: str) -> int:
    """Count `{` minus `}` outside TOML comments and quoted strings."""
    s = _strip_hash_comment(line)
    delta = 0
    quote: str | None = None
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            delta += 1
        elif ch == "}":
            delta -= 1
        i += 1
    return delta


def _split_toml_key_path(sec: str) -> list[str] | None:
    parts: list[str] = []
    i, n = 0, len(sec)
    while i < n:
        while i < n and sec[i].isspace():
            i += 1
        if i >= n:
            break
        if sec[i] in ('"', "'"):
            q = sec[i]
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                ch = sec[i]
                if ch == "\\" and q == '"' and i + 1 < n:
                    buf.append(sec[i + 1])
                    i += 2
                    continue
                if ch == q:
                    closed = True
                    i += 1
                    break
                buf.append(ch)
                i += 1
            if not closed:
                return None
            parts.append("".join(buf))
        else:
            start = i
            while i < n and sec[i] != ".":
                i += 1
            tok = sec[start:i].strip()
            if not tok:
                return None
            parts.append(tok)
        while i < n and sec[i].isspace():
            i += 1
        if i < n:
            if sec[i] != ".":
                return None
            i += 1
    return parts or None


def _cargo_sub_crate(sec: str) -> str | None:
    parts = _split_toml_key_path(sec)
    if not parts:
        return None
    if len(parts) == 2 and parts[0] in _CRG_SECS:
        return parts[1]
    if len(parts) == 3 and parts[0] == "workspace" and parts[1] == "dependencies":
        return parts[2]
    if len(parts) == 4 and parts[0] == "target" and parts[2] in _CRG_SECS:
        return parts[3]
    return None


def _poetry_sub_pkg(sec: str) -> str | None:
    parts = _split_toml_key_path(sec)
    if not parts:
        return None
    if len(parts) == 4 and parts[:2] == ["tool", "poetry"] and parts[2] in {"dependencies", "dev-dependencies"}:
        return parts[3]
    if len(parts) == 6 and parts[:3] == ["tool", "poetry", "group"] and parts[4] == "dependencies":
        return parts[5]
    return None


def _json_sec_open(line: str) -> str | None:
    s = line.strip()
    if not s.endswith("{"):
        return None
    k_res = _read_json_str(s, 0)
    if k_res is None:
        return None
    key, idx = k_res
    rest = s[idx:].strip()
    return key if rest == ": {" or (rest.startswith(":") and rest[1:].strip() == "{") else None


def _json_inline_pairs(content: str) -> list[tuple[str, str]] | None:
    """Linear scan for inline `"<section>": { "a": "1", ... }` objects; None if no section found."""
    pairs: list[tuple[str, str]] = []
    found = False
    for sec in _NPM_SECS:
        start = content.find(f'"{sec}"')
        while start >= 0:
            after = content[start + len(sec) + 2 :].lstrip()
            if after.startswith(":") and after[1:].lstrip().startswith("{"):
                found = True
                body = after[1:].lstrip()[1:]
                body = body[: body.find("}")] if "}" in body else body
                for part in body.split(","):
                    kv = _json_kv(part)
                    if kv:
                        pairs.append(kv)
            start = content.find(f'"{sec}"', start + 1)
    return pairs if found else None


def _lock_npm_entry(line: str) -> tuple[str, str] | None:
    key = _leading_quoted(line)
    if not key or "node_modules/" not in key:
        return None
    after_key = line.lstrip()[len(key) + 2 :].lstrip()
    if not after_key.startswith(":"):
        return None
    pkg = key.rsplit("node_modules/", 1)[1].strip()
    return (key, pkg) if pkg else None


def _lock_npm_name(line: str) -> str | None:
    entry = _lock_npm_entry(line)
    return entry[1] if entry else None


def _is_registry_resolved(resolved: str) -> bool:
    return not resolved or resolved.startswith(("https://", "ht" + "tp://"))


def _walk_v1_lock_deps(deps_obj: dict[str, Any], out: dict[str, str | None]) -> None:
    for pkg_name, meta in deps_obj.items():
        if not isinstance(pkg_name, str) or not isinstance(meta, dict):
            continue
        key = f"v1:{pkg_name}"
        resolved = meta.get("resolved")
        if (
            meta.get("bundled") is True
            or meta.get("link") is True
            or (isinstance(resolved, str) and not _is_registry_resolved(resolved))
        ):
            out[key] = None
        else:
            out.setdefault(key, pkg_name)
        if isinstance(nested := meta.get("dependencies"), dict):
            _walk_v1_lock_deps(nested, out)


def _package_lock_map(text: str) -> dict[str, str | None] | None:
    try:
        data = json.loads(_strip_bom(text))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    pkgs = data.get("packages")
    if isinstance(pkgs, dict):
        out: dict[str, str | None] = {}
        for pkg_key, meta in pkgs.items():
            if not isinstance(pkg_key, str) or "node_modules/" not in pkg_key or not isinstance(meta, dict):
                continue
            resolved = meta.get("resolved")
            if meta.get("link") is True or (isinstance(resolved, str) and not _is_registry_resolved(resolved)):
                out[pkg_key] = None
                continue
            alias = meta.get("name")
            if isinstance(alias, str) and alias.strip():
                out[pkg_key] = alias.strip()
            else:
                fallback = pkg_key.rsplit("node_modules/", 1)[1].strip()
                out[pkg_key] = fallback or None
        return out
    v1_deps = data.get("dependencies")
    if isinstance(v1_deps, dict):
        out_v1: dict[str, str | None] = {}
        _walk_v1_lock_deps(v1_deps, out_v1)
        return out_v1
    return None


def _flush_lock_block(path: str, ln: int, fallback: str, raw_header: str, buf: list[str]) -> Dependency | None:
    name = fallback
    for bline in buf:
        stripped = bline.strip().rstrip(",").strip()
        if stripped.startswith('"link"'):
            _, sep, rhs = stripped.partition(":")
            if sep and rhs.strip().lower() == "true":
                return None
        kv = _json_kv(bline)
        if kv is None:
            continue
        if kv[0] == "resolved" and not _is_registry_resolved(kv[1]):
            return None
        if kv[0] == "name" and kv[1].strip():
            name = kv[1].strip()
    return Dependency("npm", name, None, path, ln, raw_header.strip(), "manifest")


def _strip_hash_comment(line: str) -> str:
    quote: str | None = None
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "#":
            return line[:i]
        i += 1
    return line


def _extract_uses_val(rhs: str) -> str | None:
    val = rhs.strip()
    if not val:
        return None
    if val[0] in ('"', "'"):
        q = val[0]
        end = val.find(q, 1)
        return val[1:end] if end > 1 else None
    tok = val.split("#", 1)[0].strip()
    return tok.split()[0] if tok else None


def _parse_uses(line: str) -> str | None:
    s = line.lstrip()
    if s.startswith("-"):
        rest = s[1:]
        if not rest or not rest[0].isspace():
            return None
        s = rest.lstrip()
    if s.startswith("{"):
        inner = s[1:].split("}", 1)[0]
        for part in inner.split(","):
            key, sep, rhs = part.partition(":")
            if sep and _strip_matching_quotes(key) == "uses":
                return _extract_uses_val(rhs)
        return None
    key, sep, rhs = s.partition(":")
    if not sep or _strip_matching_quotes(key) != "uses":
        return None
    return _extract_uses_val(rhs)


def _parse_pep508(base: str) -> tuple[str, str] | None:
    if not base or not base[0].isalnum():
        return None
    i = 0
    while i < len(base) and (base[i].isalnum() or base[i] in "._-"):
        i += 1
    name = base[:i]
    rest = base[i:]
    if rest.startswith("["):
        close = rest.find("]")
        if close < 0:
            return None
        rest = rest[close + 1 :]
    return name, rest.strip()


def _extract_pep440_spec(rest: str) -> str | None:
    if not rest:
        return None
    i = 0
    while i < len(rest) and rest[i] not in "=<>!~^":
        i += 1
    if i >= len(rest):
        return None
    j = i
    while j < len(rest) and rest[j] in "=<>!~^":
        j += 1
    while j < len(rest) and rest[j].isspace():
        j += 1
    k = j
    while k < len(rest) and (rest[k].isalnum() or rest[k] in ".*+_!-"):
        k += 1
    spec = rest[i:k].strip()
    return spec or None


def _has_direct_url(base: str) -> bool:
    idx = base.find("@")
    if idx < 0:
        return False
    after = base[idx + 1 :].lstrip()
    if after.startswith("/"):
        return True
    colon = after.find(":")
    if colon <= 0:
        return False
    scheme = after[:colon]
    return scheme[0].isalpha() and all(c.isalnum() or c in "+.-" for c in scheme)


def _strip_uvx_spec(tok: str) -> str:
    base = tok.strip(_TRIM).split("[", 1)[0]
    if base.startswith("@"):
        return base[: base.rfind("@")] if "@" in base[1:] else base
    cut = len(base)
    for ch in _PEP440_OPS:
        pos = base.find(ch)
        if 0 <= pos < cut:
            cut = pos
    return base[:cut].strip()


def _go_block_name(st: str) -> str | None:
    if not st.endswith("("):
        return None
    name = st[:-1].strip()
    return name if name in _GO_BLKS else None


def _parse_go_line(st: str, has_ctx: bool, active_blk: str) -> tuple[str, str] | None:
    if not st or "=>" in st or st in {"(", ")"} or st.endswith("("):
        return None
    parts = st.split()
    if len(parts) < 2:
        return None
    if has_ctx:
        if active_blk != "require" and parts[0] != "require":
            return None
    else:
        if active_blk not in {"", "require"} or parts[0] in _GO_DIRS:
            return None
    if parts[0] == "require":
        if len(parts) < 3:
            return None
        mod, ver = parts[1].strip('"'), parts[2]
    else:
        mod, ver = parts[0].strip('"'), parts[1]
    if "/" not in mod or not ver.startswith("v"):
        return None
    return mod, ver


def _cargo_lock_allowed_lines(text: str) -> dict[int, bool]:
    """Map each `name = ...` 1-based line in Cargo.lock to whether its `[[package]]` block is registry+ sourced."""
    allowed: dict[int, bool] = {}
    name_line: int | None = None
    is_registry = False

    def _flush() -> None:
        if name_line is not None:
            allowed[name_line] = is_registry

    for idx, line in enumerate(_split_lf(text), 1):
        st = _strip_hash_comment(line).strip()
        if st == "[[package]]":
            _flush()
            name_line, is_registry = None, False
            continue
        kv = _toml_kv(st)
        if kv is None:
            continue
        if kv[0] == "name" and _leading_quoted(kv[1]) is not None:
            name_line = idx
        elif kv[0] == "source" and (src := _leading_quoted(kv[1])) is not None:
            is_registry = src.startswith("registry+")
    _flush()
    return allowed


def _flush_cargo_lock_block(path: str, buf: list[AddedLine]) -> Dependency | None:
    name: str | None = None
    name_ln = 1
    name_raw = ""
    is_registry = False
    for it in buf:
        st = _strip_hash_comment(it.content).strip()
        kv = _toml_kv(st)
        if kv is None:
            continue
        if kv[0] == "name" and (cn := _leading_quoted(kv[1])) is not None:
            name, name_ln, name_raw = cn, it.line, it.content.strip()
        elif kv[0] == "source" and (src := _leading_quoted(kv[1])) is not None:
            is_registry = src.startswith("registry+")
    if name is not None and is_registry:
        return Dependency("cargo", name, None, path, name_ln, name_raw, "manifest")
    return None


def parse_unified_diff(diff_text: str) -> list[AddedLine]:
    out: list[AddedLine] = []
    path: str | None = None
    ln, old_rem, new_rem, in_h = 0, 0, 0, False
    for raw in _split_lf(diff_text):
        if in_h and path is not None:
            if raw.startswith("\\"):
                continue
            if raw.startswith("+"):
                out.append(AddedLine(path, ln, raw[1:]))
                ln += 1
                new_rem -= 1
            elif raw.startswith("-"):
                old_rem -= 1
            else:
                ln += 1
                old_rem -= 1
                new_rem -= 1
            if old_rem <= 0 and new_rem <= 0:
                in_h = False
            continue
        if raw.startswith("diff --git "):
            path, in_h = None, False
        elif raw.startswith("+++ "):
            p = raw[4:].split("\t", 1)[0].strip().strip('"')
            path, in_h = (None if p == "/dev/null" else p.removeprefix("b/").replace("\\", "/")), False
        elif raw.startswith("@@ ") and (m := _HUNK.match(raw)):
            old_rem = int(m[2]) if m[2] is not None else 1
            ln = int(m[3])
            new_rem = int(m[4]) if m[4] is not None else 1
            in_h = old_rem > 0 or new_rem > 0
    return out


def _kind(path: str) -> str | None:
    p = PurePosixPath(path)
    name = p.name
    low = name.lower()
    if (
        (low.startswith("requirements") and low.endswith(".txt"))
        or low.endswith(("-requirements.txt", "_requirements.txt"))
        or (p.parent.name.lower() == "requirements" and low.endswith(".txt"))
    ):
        return "requirements"
    if name in _EXACT:
        return _EXACT[name]
    return (
        "github_actions"
        if ((".github/workflows/" in path and low.endswith((".yml", ".yaml"))) or low in {"action.yml", "action.yaml"})
        else None
    )


def _is_doc(path: str) -> bool:
    p = PurePosixPath(path)
    return p.name in _AGENT or p.suffix.lower() in _DOC_EXT or path.startswith(".github/")


def _pip(path: str, ln: int, text: str) -> Dependency | None:
    s = text.split("#", 1)[0].strip()
    if not s or s.lower().startswith(_PIP_SKIP_PREFS):
        return None
    base = s.split(";", 1)[0].strip()
    if _has_direct_url(base) or " @ " in base:
        return None
    parsed = _parse_pep508(base)
    if parsed is None:
        return None
    name, rest = parsed
    return Dependency("pip", name, _extract_pep440_spec(rest), path, ln, text.strip(), "manifest")


def _npm_dep(path: str, ln: int, name: str, spec: str, raw: str) -> Dependency | None:
    low = spec.strip().lower()
    if low.startswith(_NPM_SKIP_PREFS):
        return None
    if low.startswith("npm:"):
        target = spec.strip()[4:]
        pkg, ver = _split_npm_alias(target)
        return Dependency("npm", pkg, ver, path, ln, raw.strip(), "manifest") if pkg else None
    return Dependency("npm", name, spec.strip() or None, path, ln, raw.strip(), "manifest")


def _split_npm_alias(target: str) -> tuple[str, str | None]:
    idx = target.find("@", 1) if target.startswith("@") else target.find("@")
    return (target[:idx], target[idx + 1 :] or None) if idx > 0 else (target, None)


def _collapse_multiline_inline_tables(text: str) -> str:
    """Normalize TOML 1.1 multi-line inline tables (newlines, comments, trailing commas) for `tomllib`."""
    out: list[str] = []
    depth = 0
    quote: str | None = None
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
            out.append(ch)
        elif ch == "#":
            end = text.find("\n", i)
            if depth == 0:
                out.append(text[i:] if end < 0 else text[i:end])
            if end < 0:
                break
            i = end
            continue
        elif ch == "{":
            depth += 1
            out.append(ch)
        elif ch == "}":
            depth = max(0, depth - 1)
            out.append(ch)
        elif ch == "\n" and depth > 0:
            out.append(" ")
        elif ch == "," and depth > 0:
            j = i + 1
            while j < n:
                if text[j] in " \t\r\n":
                    j += 1
                elif text[j] == "#":
                    nl = text.find("\n", j)
                    j = n if nl < 0 else nl + 1
                else:
                    break
            if j < n and text[j] == "}":
                i += 1
                continue
            out.append(ch)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _toml(text: str) -> dict[str, Any] | None:
    clean = _strip_bom(text)
    try:
        d = tomllib.loads(clean)
    except tomllib.TOMLDecodeError:
        try:
            d = tomllib.loads(_collapse_multiline_inline_tables(clean))
        except tomllib.TOMLDecodeError:
            return None
    return d if isinstance(d, dict) else None


def _t_secs(text: str) -> dict[int, str]:
    sec, out = "", {}
    for i, ln in enumerate(_split_lf(_strip_bom(text)), 1):
        if (found := _toml_section(ln)) is not None:
            sec = found
        out[i] = sec
    return out


def _j_secs(text: str) -> dict[int, str]:
    depth, cur, out = 0, "", {}
    for i, ln in enumerate(_split_lf(_strip_bom(text)), 1):
        if depth == 1 and (found := _json_sec_open(ln)) is not None:
            cur = found
        out[i] = cur
        depth += _brace_delta(ln)
        if depth <= 1:
            cur = ""
    return out


def _go_secs(text: str) -> dict[int, str]:
    cur, out = "", {}
    for i, ln in enumerate(_split_lf(_strip_bom(text)), 1):
        st = ln.split("//", 1)[0].strip()
        if (blk := _go_block_name(st)) is not None:
            cur = blk
            out[i] = ""
            continue
        if st == ")" and cur:
            cur = ""
            out[i] = ""
            continue
        out[i] = cur
    return out


def _py_names(text: str) -> set[str] | None:
    d = _toml(text)
    if d is None:
        return None
    names: set[str] = set()
    raw_proj = d.get("project")
    proj: dict[str, Any] = raw_proj if isinstance(raw_proj, dict) else {}
    lists: list[Any] = [proj.get("dependencies", [])]
    if isinstance(bs := d.get("build-system"), dict):
        lists.append(bs.get("requires", []))
    for grp in (proj.get("optional-dependencies"), d.get("dependency-groups")):
        if isinstance(grp, dict):
            lists.extend(grp.values())
    for arr in lists:
        for e in arr if isinstance(arr, list) else []:
            if isinstance(e, str) and (dep := _pip("pyproject.toml", 1, e)):
                names.add(dep.name.lower())
    po = d.get("tool", {}).get("poetry") if isinstance(d.get("tool"), dict) else None
    if isinstance(po, dict):
        tbls: list[Any] = [po.get("dependencies"), po.get("dev-dependencies")]
        if isinstance(pg := po.get("group"), dict):
            tbls.extend(g.get("dependencies") for g in pg.values() if isinstance(g, dict))
        for t in tbls:
            if isinstance(t, dict):
                for k, v in t.items():
                    if not isinstance(k, str) or k.lower() == "python":
                        continue
                    if isinstance(v, dict) and any(x in v for x in ("path", "git", "url", "file")):
                        continue
                    if isinstance(v, list):
                        dict_items = [x for x in v if isinstance(x, dict)]
                        if dict_items and all(
                            any(src in x for src in ("path", "git", "url", "file")) for x in dict_items
                        ):
                            continue
                    names.add(k.lower())
    return names


def _cargo_deps(text: str) -> dict[str, str | None] | None:
    d = _toml(text)
    if d is None:
        return None
    out: dict[str, str | None] = {}

    def _add(t: Any) -> None:
        if isinstance(t, dict):
            for k, v in t.items():
                if not isinstance(k, str):
                    continue
                if isinstance(v, str):
                    out[k] = v
                elif isinstance(v, dict):
                    if any(x in v for x in ("path", "git")) or v.get("workspace") is True:
                        continue
                    raw_pkg = v.get("package")
                    pkg = raw_pkg if isinstance(raw_pkg, str) else k
                    raw_ver = v.get("version")
                    out[pkg] = raw_ver if isinstance(raw_ver, str) else None

    for s in _CRG_SECS:
        _add(d.get(s))
    if isinstance(ws := d.get("workspace"), dict):
        _add(ws.get("dependencies"))
    if isinstance(tg := d.get("target"), dict):
        for cfg in tg.values():
            if isinstance(cfg, dict):
                for s in _CRG_SECS:
                    _add(cfg.get(s))
    return out


def _npm_names(text: str) -> set[str] | None:
    try:
        d = json.loads(_strip_bom(text))
    except json.JSONDecodeError:
        return None
    if not isinstance(d, dict):
        return None
    out: set[str] = set()
    for s in _NPM_SECS:
        if isinstance(b := d.get(s), dict):
            for k, v in b.items():
                if isinstance(k, str) and isinstance(v, str):
                    dep = _npm_dep("package.json", 1, k, v, "")
                    if dep:
                        out.add(dep.name)
    return out


def _py_sec(s: str) -> bool:
    return (
        s
        in {
            "project",
            "build-system",
            "project.optional-dependencies",
            "dependency-groups",
            "tool.poetry.dependencies",
            "tool.poetry.dev-dependencies",
        }
        or s.startswith("project.optional-dependencies.")
        or (s.startswith("tool.poetry.group.") and s.endswith(".dependencies"))
    )


def _crg_sec(s: str) -> bool:
    parts = _split_toml_key_path(s)
    if not parts:
        return False
    return (
        (len(parts) == 1 and parts[0] in _CRG_SECS)
        or (len(parts) == 2 and parts[0] == "workspace" and parts[1] == "dependencies")
        or (len(parts) == 3 and parts[0] == "target" and parts[2] in _CRG_SECS)
    )


def _structured(it: AddedLine, kind: str, ctx: dict[str, Any], sec_override: str | None = None) -> list[Dependency]:
    sec: str | None = ctx.get("sections", {}).get(it.line) if ctx else sec_override
    if kind == "pyproject":
        if sec is not None and (not _py_sec(sec) or _poetry_sub_pkg(sec) is not None):
            return []
        kn = ctx.get("names")
        kv = _toml_kv(it.content)
        rhs_val = kv[1].lstrip() if kv else ""
        if kv and rhs_val.startswith("["):
            is_poetry_arr = (sec is not None and "poetry" in sec) or rhs_val[1:].lstrip().startswith("{")
            if is_poetry_arr:
                if kv[0].lower() == "python" or (sec is None and kv[0].lower() in _PY_META):
                    return []
                rhs_arr_clean = _strip_hash_comment(rhs_val).strip()
                if not _poetry_array_has_registry_source(rhs_arr_clean):
                    return []
                if kn is None or kv[0].lower() in kn:
                    ver_arr = _toml_str_field(rhs_arr_clean, "version")
                    return [Dependency("pip", kv[0], ver_arr, it.path, it.line, it.content.strip(), "manifest")]
                return []
            if (
                (sec is None and kv[0].lower() in _PY_META)
                or (
                    sec == "project"
                    and kv[0].lower() != "dependencies"
                    and not kv[0].lower().startswith("optional-dependencies.")
                )
                or (sec == "build-system" and kv[0].lower() != "requires")
            ):
                return []
            quote: str | None = None
            end_idx = len(rhs_val)
            for idx, ch in enumerate(rhs_val[1:], 1):
                if quote:
                    if ch == quote:
                        quote = None
                elif ch in ('"', "'"):
                    quote = ch
                elif ch == "]":
                    end_idx = idx
                    break
            inner = rhs_val[1:end_idx]
            out_arr: list[Dependency] = []
            for item_str in _iter_quoted_strings(inner):
                d = _pip(it.path, it.line, item_str)
                if d and (kn is None or d.name.lower() in kn):
                    out_arr.append(d)
            return out_arr
        if kv is None and _leading_quoted(it.content) is not None:
            cleaned = _strip_hash_comment(it.content)
            out_multi: list[Dependency] = []
            for item_str in _iter_quoted_strings(cleaned):
                d = _pip(it.path, it.line, item_str)
                if d and (kn is None or d.name.lower() in kn):
                    out_multi.append(d)
            return out_multi
        rhs_clean = _strip_hash_comment(rhs_val).strip()
        if kv and kv[0].lower() != "python" and not _NON_REG_PATH_RE.search(rhs_clean):
            if sec is None and kv[0].lower() in _PY_META:
                return []
            if sec is not None and "poetry" not in sec:
                return []
            if rhs_clean.startswith("{"):
                ver = _toml_str_field(rhs_clean, "version")
                if ver is None and (kn is None or kv[0].lower() not in kn):
                    return []
            elif (q_ver := _leading_quoted(rhs_clean)) is not None:
                if sec is None and not (q_ver and q_ver[0] in "0123456789^~><=*"):
                    return []
                ver = q_ver
            else:
                return []
            if kn is None or kv[0].lower() in kn:
                return [Dependency("pip", kv[0], ver, it.path, it.line, it.content.strip(), "manifest")]
        return []
    if kind == "package_json":
        out_npm: list[Dependency] = []
        if (inline_pairs := _json_inline_pairs(it.content)) is not None:
            kn = ctx.get("names")
            for pk, pv in inline_pairs:
                dep = _npm_dep(it.path, it.line, pk, pv, it.content)
                if dep and (kn is None or dep.name in kn):
                    out_npm.append(dep)
            return out_npm
        pairs = _json_pairs(it.content)
        if not pairs:
            return []
        kn = ctx.get("names")
        for name, val in pairs:
            dep = _npm_dep(it.path, it.line, name, val, it.content)
            if (
                dep is None
                or name in _NPM_SECS
                or (sec and sec not in _NPM_SECS)
                or (not sec and name in _NPM_META)
                or (kn is not None and dep.name not in kn)
                or (
                    kn is None
                    and not sec
                    and not (val and (val[0] in "0123456789^~><=*" or val.lower().startswith("npm:")))
                )
            ):
                continue
            out_npm.append(dep)
        return out_npm
    # cargo_toml
    if sec is not None and _cargo_sub_crate(sec) is not None:
        return []
    kv_c = _toml_kv(it.content)
    if kv_c is None:
        return []
    cargo_key, raw_cargo_rhs = kv_c
    dk = _dotted_cargo_dep_key(cargo_key) if "." in cargo_key else None
    if sec is not None and not _crg_sec(sec):
        if not (sec == "" and dk is not None):
            return []
    cargo_rhs = _strip_hash_comment(raw_cargo_rhs).strip()
    if "." in cargo_key:
        if dk is not None and sec in (None, ""):
            cargo_key, leaf = dk
        else:
            parts = _split_toml_key_path(cargo_key) or cargo_key.split(".")
            cargo_key, leaf = parts[0], parts[-1]
        if leaf in {"path", "git", "url", "file"} or (leaf == "workspace" and cargo_rhs.lower() == "true"):
            return []
        if leaf and leaf != "version":
            return []
    if (
        (sec is None and cargo_key.lower() in _CRG_META)
        or _NON_REG_PATH_RE.search(cargo_rhs)
        or _WS_TRUE_RE.search(cargo_rhs)
    ):
        return []
    crate_name = _toml_str_field(cargo_rhs, "package") or cargo_key
    kd: dict[str, str | None] | None = ctx.get("deps")
    if kd is not None and crate_name not in kd:
        return []
    cargo_ver = (
        kd[crate_name] if kd is not None else (_toml_str_field(cargo_rhs, "version") or cargo_rhs.strip("\"', "))
    )
    return [Dependency("cargo", crate_name, cargo_ver, it.path, it.line, it.content.strip(), "manifest")]


def _cargo_subtables(
    items: list[AddedLine],
    known: dict[str, str | None] | None,
    sections: dict[int, str] | None = None,
) -> list[Dependency]:
    """Extract `[dependencies.<crate>]` table declarations from sequential lines."""
    out: list[Dependency] = []
    cur_crate: str | None = None
    cur_sec_val: str | None = None
    cur_line = 1
    prev_line: int | None = None
    buf: list[str] = []

    def _flush() -> None:
        if cur_crate is None:
            return
        body = "\n".join(_strip_hash_comment(ln) for ln in buf)
        if known is None and (_NON_REG_PATH_RE.search(body) or _WS_TRUE_RE.search(body)):
            return
        name = _toml_str_field(body, "package") or cur_crate
        if known is not None and name not in known:
            return
        ver = known[name] if known is not None else _toml_str_field(body, "version")
        out.append(Dependency("cargo", name, ver, items[0].path, cur_line, f"[{cur_crate}]", "manifest"))

    for it in items:
        if (found := _toml_section(it.content)) is not None:
            _flush()
            sub = _cargo_sub_crate(found)
            if sub is not None:
                cur_crate, cur_sec_val, cur_line, prev_line, buf = sub, found, it.line, it.line, []
            else:
                cur_crate, cur_sec_val, cur_line, prev_line, buf = None, None, 1, None, []
        elif cur_crate is not None:
            if (prev_line is not None and it.line != prev_line + 1) or (
                sections is not None and sections.get(it.line) != cur_sec_val
            ):
                _flush()
                cur_crate, cur_sec_val, prev_line, buf = None, None, None, []
                continue
            buf.append(it.content)
            prev_line = it.line
    _flush()
    return out


def _poetry_subtables(
    items: list[AddedLine],
    known: set[str] | None,
    sections: dict[int, str] | None = None,
) -> list[Dependency]:
    """Extract `[tool.poetry.*.dependencies.<pkg>]` table declarations from sequential lines."""
    out: list[Dependency] = []
    cur_pkg: str | None = None
    cur_sec_val: str | None = None
    cur_line = 1
    prev_line: int | None = None
    buf: list[str] = []

    def _flush() -> None:
        if cur_pkg is None or cur_pkg.lower() == "python":
            return
        body = "\n".join(_strip_hash_comment(ln) for ln in buf)
        if known is None and _NON_REG_PATH_RE.search(body):
            return
        if known is not None and cur_pkg.lower() not in known:
            return
        ver = _toml_str_field(body, "version")
        out.append(Dependency("pip", cur_pkg, ver, items[0].path, cur_line, f"[{cur_pkg}]", "manifest"))

    for it in items:
        if (found := _toml_section(it.content)) is not None:
            _flush()
            sub = _poetry_sub_pkg(found)
            if sub is not None:
                cur_pkg, cur_sec_val, cur_line, prev_line, buf = sub, found, it.line, it.line, []
            else:
                cur_pkg, cur_sec_val, cur_line, prev_line, buf = None, None, 1, None, []
        elif cur_pkg is not None:
            if (prev_line is not None and it.line != prev_line + 1) or (
                sections is not None and sections.get(it.line) != cur_sec_val
            ):
                _flush()
                cur_pkg, cur_sec_val, prev_line, buf = None, None, None, []
                continue
            buf.append(it.content)
            prev_line = it.line
    _flush()
    return out


def _skip_ref(host: str | None, target: str) -> bool:
    if host and (host.lower() in _RFC_H or host.lower().endswith(_RFC_S)):
        return True
    if any(ch in target for ch in "<>{}$"):
        return True
    parts = [p.lower() for p in target.strip("/").split("/") if p]
    return bool(parts) and all(p in _PH for p in parts)


def _repo_from_url(url: str) -> tuple[str | None, str | None]:
    p = urlparse(url.rstrip(_TRIM))
    parts = p.path.strip("/").removesuffix(".git").split("/")
    return p.hostname, (f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else None)


def _strip_v(tok: str) -> str:
    c = tok.strip(_TRIM)
    return (
        c[: c.rfind("@")]
        if c.startswith("@") and "@" in c[1:]
        else (c.split("@", 1)[0] if "@" in c and not c.startswith("@") else c)
    )


def _is_local_or_url_tok(raw_tok: str) -> bool:
    low = raw_tok.lower()
    return low.startswith(("./", "../", "/", "git+", "svn+", "hg+", "bzr+", "https://", "ht" + "tp://", "file:"))


def _parse_npx_pkg(arg_str: str) -> str | None:
    toks = arg_str.split()
    i = 0
    while i < len(toks):
        raw = toks[i]
        tok = raw.strip(_TRIM)
        if not tok:
            i += 1
            continue
        if tok in {"-p", "--package"} and i + 1 < len(toks):
            nxt = toks[i + 1]
            return None if _is_local_or_url_tok(nxt) else _strip_v(nxt)
        if tok.startswith("--package="):
            val = raw.split("=", 1)[1]
            return None if _is_local_or_url_tok(val) else _strip_v(val)
        if tok.startswith("-"):
            i += 2 if tok in {"-c", "--call", "--node-options"} else 1
            continue
        return None if _is_local_or_url_tok(raw) else _strip_v(raw)
    return None


def _parse_uvx_pkgs(arg_str: str) -> list[str]:
    """Extract all `--with` extras plus the `--from` or primary positional uvx package."""
    toks = arg_str.split()
    pkgs: list[str] = []
    has_from = False
    i = 0
    while i < len(toks):
        raw = toks[i]
        tok = raw.strip(_TRIM)
        if not tok:
            i += 1
            continue
        if tok == "--with" and i + 1 < len(toks):
            cand = toks[i + 1]
            if not _is_local_or_url_tok(cand) and (name := _strip_uvx_spec(cand)):
                pkgs.append(name)
            i += 2
            continue
        if tok.startswith("--with="):
            cand = raw.split("=", 1)[1]
            if not _is_local_or_url_tok(cand) and (name := _strip_uvx_spec(cand)):
                pkgs.append(name)
            i += 1
            continue
        if tok == "--from" and i + 1 < len(toks):
            cand = toks[i + 1]
            has_from = True
            if not _is_local_or_url_tok(cand) and (name := _strip_uvx_spec(cand)):
                pkgs.append(name)
            i += 2
            continue
        if tok.startswith("--from="):
            cand = raw.split("=", 1)[1]
            has_from = True
            if not _is_local_or_url_tok(cand) and (name := _strip_uvx_spec(cand)):
                pkgs.append(name)
            i += 1
            continue
        if tok in {"--python", "-p", "--index", "--default-index", "--find-links", "-f", "--refresh-package"}:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        if not has_from and not _is_local_or_url_tok(raw) and (name := _strip_uvx_spec(raw)):
            pkgs.append(name)
        break
    return pkgs


def _hallusquat(path: str, ln: int, text: str) -> list[Dependency]:
    out: list[Dependency] = []
    seen: set[str] = set()
    for m in _GIT.finditer(text):
        h, r = _repo_from_url(m[1])
        if r and h == "github.com" and not _skip_ref(h, r):
            seen.add(r)
            out.append(Dependency("install_url", r, None, path, ln, text.strip(), "install_ref", "repo"))
    for m in _GH.finditer(text):
        r = m[1].rstrip(_TRIM).removesuffix(".git")
        if not _skip_ref("github.com", r):
            seen.add(r)
            out.append(Dependency("install_url", r, None, path, ln, text.strip(), "install_ref", "repo"))
    for seg in _SEG_SPLIT.split(text):
        for cm in _CMD_TOK.finditer(seg):
            cmd, rest = cm[1], cm[2]
            if cmd == "npx":
                p = _parse_npx_pkg(rest)
                found = [p] if p else []
            else:
                found = _parse_uvx_pkgs(rest)
            for pkg in found:
                if pkg and not _skip_ref(None, pkg):
                    out.append(Dependency("install_url", pkg, None, path, ln, text.strip(), "install_ref", cmd))
    low = text.lower()
    if any(w in low for w in _HINTS):
        for m in _GHURL.finditer(text):
            h, r = _repo_from_url(m[1])
            if r and r not in seen and not _skip_ref(h, r):
                seen.add(r)
                out.append(
                    Dependency(
                        "install_url",
                        r,
                        None,
                        path,
                        ln,
                        text.strip(),
                        "install_ref",
                        "skill" if "skill" in low else "repo",
                    )
                )
    return out


def _ctx(path: str, kind: str | None, reader: Callable[[str], str | None] | None) -> dict[str, Any]:
    text = reader(path) if reader and kind else None
    if text is None:
        return {}
    if kind == "pyproject":
        py_names = _py_names(text)
        return {} if py_names is None else {"sections": _t_secs(text), "names": py_names, "raw": text}
    if kind == "package_json":
        npm_names = _npm_names(text)
        return {} if npm_names is None else {"sections": _j_secs(text), "names": npm_names, "raw": text}
    if kind == "cargo_toml":
        cargo_deps = _cargo_deps(text)
        return {} if cargo_deps is None else {"sections": _t_secs(text), "deps": cargo_deps, "raw": text}
    if kind == "go_mod":
        return {"sections": _go_secs(text), "raw": text}
    if kind == "package_lock":
        lock_map = _package_lock_map(text)
        return {} if lock_map is None else {"raw": text, "lock_pkgs": lock_map}
    if kind == "cargo_lock":
        return {"raw": text, "cargo_lock_lines": _cargo_lock_allowed_lines(text)}
    return {}


def _context_matches(text: str, items: list[AddedLine]) -> bool:
    lines = _split_lf(text)
    return all(1 <= it.line <= len(lines) and lines[it.line - 1] == it.content for it in items)


def _line(
    it: AddedLine,
    kind: str | None,
    ctx: dict[str, Any],
    skip_l: bool,
    skip_d: bool,
    sec_override: str | None = None,
    go_blk: str = "",
) -> list[Dependency]:
    out: list[Dependency] = []
    if kind == "requirements":
        if d := _pip(it.path, it.line, it.content):
            out.append(d)
    elif kind in {"pyproject", "package_json", "cargo_toml"}:
        out.extend(_structured(it, kind, ctx, sec_override=sec_override))
    elif kind == "package_lock":
        lock_pkgs: dict[str, str | None] | None = ctx.get("lock_pkgs")
        if entry := _lock_npm_entry(it.content):
            pkg_key, fallback = entry
            if lock_pkgs is not None and pkg_key in lock_pkgs:
                resolved_name = lock_pkgs[pkg_key]
                if resolved_name is not None:
                    out.append(Dependency("npm", resolved_name, None, it.path, it.line, it.content.strip(), "manifest"))
            else:
                out.append(Dependency("npm", fallback, None, it.path, it.line, it.content.strip(), "manifest"))
        elif lock_pkgs is not None and (v1_key := _json_sec_open(it.content)) is not None:
            if (v1_name := lock_pkgs.get(f"v1:{v1_key}")) is not None:
                out.append(Dependency("npm", v1_name, None, it.path, it.line, it.content.strip(), "manifest"))
    elif kind == "cargo_lock":
        kv = _toml_kv(it.content)
        if kv and kv[0] == "name" and (cn := _leading_quoted(kv[1])):
            line_map: dict[int, bool] | None = ctx.get("cargo_lock_lines")
            if line_map is None or line_map.get(it.line, False):
                out.append(Dependency("cargo", cn, None, it.path, it.line, it.content.strip(), "manifest"))
    elif kind == "go_mod":
        st = it.content.split("//", 1)[0].strip()
        active_blk = ctx.get("sections", {}).get(it.line, go_blk) if ctx else go_blk
        parsed_go = _parse_go_line(st, bool(ctx), active_blk)
        if parsed_go is not None:
            out.append(Dependency("go", parsed_go[0], parsed_go[1], it.path, it.line, it.content.strip(), "manifest"))
    elif kind == "github_actions" and (tr := _parse_uses(it.content)):
        if tr.startswith("./"):
            if not skip_l:
                out.append(
                    Dependency("github_actions", tr, None, it.path, it.line, it.content.strip(), "workflow", "action")
                )
        elif tr.startswith("docker://"):
            if not skip_d:
                out.append(
                    Dependency("github_actions", tr, None, it.path, it.line, it.content.strip(), "workflow", "action")
                )
        elif "@" in tr:
            tgt, ref = tr.rsplit("@", 1)
            ps = tgt.split("/")
            if len(ps) >= 2 and ps[0] and ps[1] and ref:
                sub = "/".join(ps[2:]) or None
                is_rw = bool(sub and sub.startswith(".github/workflows/") and sub.lower().endswith((".yml", ".yaml")))
                out.append(
                    Dependency(
                        "github_actions",
                        f"{ps[0]}/{ps[1]}",
                        ref,
                        it.path,
                        it.line,
                        it.content.strip(),
                        "workflow",
                        "reusable_workflow" if is_rw else "action",
                        sub,
                    )
                )
    if _is_doc(it.path):
        out.extend(_hallusquat(it.path, it.line, it.content))
    return out


def _dedupe(deps: list[Dependency]) -> list[Dependency]:
    seen: set[tuple[str, str, str | None, str | None, str | None, str, int]] = set()
    out: list[Dependency] = []
    for d in deps:
        k = (d.ecosystem, d.name, d.version, d.subpath, d.ref_kind, d.file, d.line)
        if k not in seen:
            seen.add(k)
            out.append(d)
    return out


def _process_file_lines(
    items: list[AddedLine], kind: str | None, ctx: dict[str, Any], skip_l: bool, skip_d: bool
) -> list[Dependency]:
    deps: list[Dependency] = []
    cur_sec: str | None = None
    go_blk = ""
    j_depth = 0
    pending_jkey: tuple[int, str, str] | None = None
    ml_buf: tuple[int, str, str | None, list[str]] | None = None
    ml_depth = 0
    py_arr_buf: tuple[int, str, str | None, list[str]] | None = None
    py_arr_depth = 0
    pl_depth = 0
    pl_head: tuple[int, str, str] | None = None
    pl_buf: list[str] = []
    cl_buf: list[AddedLine] | None = None
    path_ref = items[0].path if items else ""

    def _flush_ml() -> None:
        nonlocal ml_buf, ml_depth
        if ml_buf is None or kind is None:
            return
        s_ln, s_lhs, s_sec, parts = ml_buf
        joined = " ".join(_strip_hash_comment(p).strip() for p in parts if _strip_hash_comment(p).strip())
        synth = AddedLine(path_ref, s_ln, f"{s_lhs} = {joined}")
        deps.extend(_structured(synth, kind, ctx, sec_override=s_sec))
        ml_buf, ml_depth = None, 0

    def _flush_py_arr() -> None:
        nonlocal py_arr_buf, py_arr_depth
        if py_arr_buf is None or kind is None:
            return
        s_ln, s_lhs, s_sec, parts = py_arr_buf
        joined = " ".join(_strip_hash_comment(p).strip() for p in parts if _strip_hash_comment(p).strip())
        synth = AddedLine(path_ref, s_ln, f"{s_lhs} = {joined}")
        deps.extend(_structured(synth, kind, ctx, sec_override=s_sec))
        py_arr_buf, py_arr_depth = None, 0

    for it in items:
        if kind in {"pyproject", "cargo_toml"}:
            if (found := _toml_section(it.content)) is not None:
                _flush_ml()
                _flush_py_arr()
                if not ctx:
                    cur_sec = found
                continue
            if py_arr_buf is not None:
                py_arr_buf[3].append(it.content)
                py_arr_depth += _toml_bracket_delta(it.content)
                if py_arr_depth <= 0:
                    _flush_py_arr()
                continue
            if ml_buf is not None:
                ml_buf[3].append(it.content)
                ml_depth += _toml_brace_delta(it.content)
                if ml_depth <= 0:
                    _flush_ml()
                continue
            if (kv_ml := _toml_kv(it.content)) is not None:
                rhs_ml = _strip_hash_comment(kv_ml[1]).strip()
                if rhs_ml.startswith("{") and (d_ml := _toml_brace_delta(kv_ml[1])) > 0:
                    raw_lhs = it.content.partition("=")[0].strip()
                    ml_buf = (it.line, raw_lhs, cur_sec, [kv_ml[1]])
                    ml_depth = d_ml
                    continue
                if kind == "pyproject" and rhs_ml.startswith("[") and (d_ar := _toml_bracket_delta(kv_ml[1])) > 0:
                    eff_sec = ctx.get("sections", {}).get(it.line) if ctx else cur_sec
                    if (eff_sec is not None and "poetry" in eff_sec) or rhs_ml[1:].lstrip().startswith("{"):
                        raw_lhs = it.content.partition("=")[0].strip()
                        py_arr_buf = (it.line, raw_lhs, cur_sec, [kv_ml[1]])
                        py_arr_depth = d_ar
                        continue
        if kind == "cargo_lock" and not ctx:
            st_cl = _strip_hash_comment(it.content).strip()
            if st_cl == "[[package]]":
                if cl_buf is not None:
                    if d := _flush_cargo_lock_block(it.path, cl_buf):
                        deps.append(d)
                cl_buf = []
                continue
            if cl_buf is not None:
                cl_buf.append(it)
                continue
        if kind == "package_lock" and not ctx:
            if pl_head is None:
                entry = _lock_npm_entry(it.content)
                if entry is not None:
                    _, fallback = entry
                    after_brace = it.content.partition(":")[2]
                    pl_depth = _brace_delta(after_brace)
                    pl_head = (it.line, fallback, it.content)
                    pl_buf = [after_brace]
                    if pl_depth <= 0:
                        if d := _flush_lock_block(it.path, pl_head[0], pl_head[1], pl_head[2], pl_buf):
                            deps.append(d)
                        pl_head, pl_buf, pl_depth = None, [], 0
                    continue
            else:
                pl_buf.append(it.content)
                pl_depth += _brace_delta(it.content)
                if pl_depth <= 0:
                    if d := _flush_lock_block(it.path, pl_head[0], pl_head[1], pl_head[2], pl_buf):
                        deps.append(d)
                    pl_head, pl_buf, pl_depth = None, [], 0
                continue
        if kind == "package_json":
            if pending_jkey is not None:
                if (val_s := _json_str_only(it.content)) is not None:
                    pk_ln, pk_name, pk_sec = pending_jkey
                    synth_j = AddedLine(it.path, pk_ln, f"{json.dumps(pk_name)}: {json.dumps(val_s)}")
                    deps.extend(_structured(synth_j, kind, ctx, sec_override=pk_sec or None))
                    pending_jkey = None
                    continue
                pending_jkey = None
            if not ctx:
                if j_depth == 0 and (jsec := _json_sec_open(it.content)) is not None:
                    cur_sec = jsec
                    j_depth = 1
                    continue
                if j_depth > 0:
                    j_depth += _brace_delta(it.content)
                    if j_depth <= 0:
                        deps.extend(_line(it, kind, ctx, skip_l, skip_d, sec_override=cur_sec, go_blk=go_blk))
                        cur_sec = None
                        j_depth = 0
                        continue
            if (jkey := _json_key_only(it.content)) is not None:
                pending_jkey = (it.line, jkey, cur_sec or "")
                continue
        if kind == "go_mod" and not ctx:
            st = it.content.split("//", 1)[0].strip()
            if (blk := _go_block_name(st)) is not None:
                go_blk = blk
                continue
            if st == ")" and go_blk:
                go_blk = ""
                continue
        deps.extend(_line(it, kind, ctx, skip_l, skip_d, sec_override=cur_sec, go_blk=go_blk))
    _flush_ml()
    _flush_py_arr()
    if cl_buf is not None and items:
        if d := _flush_cargo_lock_block(items[0].path, cl_buf):
            deps.append(d)
    if pl_head is not None and items:
        if d := _flush_lock_block(items[0].path, pl_head[0], pl_head[1], pl_head[2], pl_buf):
            deps.append(d)
    if kind == "cargo_toml":
        deps.extend(_cargo_subtables(items, ctx.get("deps"), sections=ctx.get("sections")))
    if kind == "pyproject":
        deps.extend(_poetry_subtables(items, ctx.get("names"), sections=ctx.get("sections")))
    return deps


def _canon_dep_key(eco: str, name: str) -> str:
    s = name.strip()
    if eco == "pip":
        out: list[str] = []
        prev_sep = False
        for ch in s.lower():
            if ch in "-_.":
                if not prev_sep:
                    out.append("-")
                    prev_sep = True
            else:
                out.append(ch)
                prev_sep = False
        return "".join(out)
    if eco == "cargo":
        return s.lower().replace("_", "-")
    return s


def _manifest_deps(path: str, kind: str, text: str, line: int) -> dict[tuple[str, str], Dependency] | None:
    """Parse canonical registry dependencies from a full manifest for head-vs-base AST diff fallback."""
    out: dict[tuple[str, str], Dependency] = {}
    if kind == "pyproject":
        names = _py_names(text)
        if names is None:
            return None
        for n in names:
            out[("pip", _canon_dep_key("pip", n))] = Dependency(
                "pip", n, None, path, line, "<manifest-diff>", "manifest"
            )
        return out
    if kind == "cargo_toml":
        cdeps = _cargo_deps(text)
        if cdeps is None:
            return None
        for n, v in cdeps.items():
            out[("cargo", _canon_dep_key("cargo", n))] = Dependency(
                "cargo", n, v, path, line, "<manifest-diff>", "manifest"
            )
        return out
    if kind == "package_json":
        nnames = _npm_names(text)
        if nnames is None:
            return None
        for n in nnames:
            out[("npm", n)] = Dependency("npm", n, None, path, line, "<manifest-diff>", "manifest")
        return out
    if kind == "package_lock":
        lmap = _package_lock_map(text)
        if lmap is None:
            return None
        for v in lmap.values():
            if v is not None:
                out[("npm", v)] = Dependency("npm", v, None, path, line, "<manifest-diff>", "manifest")
        return out
    if kind == "cargo_lock":
        parsed = _toml(text)
        if parsed is None:
            return None
        pkgs = parsed.get("package", [])
        if not isinstance(pkgs, list):
            return None
        for pkg in pkgs:
            if (
                isinstance(pkg, dict)
                and isinstance(pname := pkg.get("name"), str)
                and isinstance(src := pkg.get("source"), str)
                and src.startswith("registry+")
            ):
                out[("cargo", _canon_dep_key("cargo", pname))] = Dependency(
                    "cargo", pname, None, path, line, "<manifest-diff>", "manifest"
                )
        return out
    return None


def extract_from_diff(
    diff_text: str,
    file_reader: Callable[[str], str | None] | None = None,
    skip_local_actions: bool = True,
    skip_docker_actions: bool = True,
    base_reader: Callable[[str], str | None] | None = None,
) -> list[Dependency]:
    grouped: dict[str, list[AddedLine]] = {}
    for it in parse_unified_diff(diff_text):
        grouped.setdefault(it.path, []).append(it)
    deps: list[Dependency] = []
    for path, items in grouped.items():
        k = _kind(path)
        ctx = _ctx(path, k, file_reader)
        if ctx and "raw" in ctx and not _context_matches(ctx["raw"], items):
            ctx = {}
        file_deps = _process_file_lines(items, k, ctx, skip_local_actions, skip_docker_actions)
        deps.extend(file_deps)
        if (
            base_reader is not None
            and file_reader is not None
            and ctx
            and "raw" in ctx
            and k in {"pyproject", "cargo_toml", "package_json", "package_lock", "cargo_lock"}
        ):
            head_ast = _manifest_deps(path, k, ctx["raw"], items[0].line)
            base_text = base_reader(path)
            base_ast = {} if base_text is None else _manifest_deps(path, k, base_text, 1)
            if head_ast is not None and base_ast is not None:
                emitted = {(d.ecosystem, _canon_dep_key(d.ecosystem, d.name)) for d in file_deps}
                for key in sorted(head_ast):
                    if key not in base_ast and key not in emitted:
                        deps.append(head_ast[key])
    return _dedupe(deps)


def extract_from_directory(
    root: Path, skip_local_actions: bool = True, skip_docker_actions: bool = True
) -> list[Dependency]:
    res, deps = root.resolve(), []
    for dp, dns, fns in os.walk(res, followlinks=False):
        dns[:] = sorted(d for d in dns if d not in _SKIP_DIRS and not (Path(dp) / d).is_symlink())
        for fn in sorted(fns):
            fp = Path(dp) / fn
            if fp.is_symlink():
                continue
            try:
                fp_res = fp.resolve()
                fp_res.relative_to(res)
            except (OSError, ValueError):
                continue
            rel = fp_res.relative_to(res).as_posix()
            k = _kind(rel)
            if k is None and not _is_doc(rel):
                continue
            try:
                text = fp_res.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            def _r(_p: str, c: str = text) -> str:
                return c

            if k == "package_json":
                clean_text = _strip_bom(text)
                try:
                    data = json.loads(clean_text)
                except json.JSONDecodeError:
                    data = None
                if isinstance(data, dict):
                    sm, lns = _j_secs(clean_text), _split_lf(clean_text)
                    for s in _NPM_SECS:
                        b = data.get(s)
                        for n, v in b.items() if isinstance(b, dict) else ():
                            if isinstance(n, str) and isinstance(v, str):
                                ln = next(
                                    (
                                        i
                                        for i, t in enumerate(lns, 1)
                                        if f'"{n}"' in t and (sm.get(i) == s or len(lns) == 1)
                                    ),
                                    1,
                                )
                                dep = _npm_dep(rel, ln, n, v, f'"{n}": "{v}"')
                                if dep:
                                    deps.append(dep)
                    continue
            items = [AddedLine(rel, i, line) for i, line in enumerate(_split_lf(_strip_bom(text)), 1)]
            deps.extend(_process_file_lines(items, k, _ctx(rel, k, _r), skip_local_actions, skip_docker_actions))
    return _dedupe(deps)
