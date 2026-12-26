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
_REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*)$")
_VER = re.compile(r"([=<>!~^]+\s*[A-Za-z0-9.*+_!-]+)")
_DIRECT_URL = re.compile(r"@\s*(?:[a-z][a-z0-9+.-]*:|/)", re.I)
_T_SEC = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_T_STR = re.compile(r'^\s*["\']([^"\']+)["\']')
_T_KV = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*(.+?)\s*$")
_T_VER = re.compile(r'version\s*=\s*["\']([^"\']+)["\']')
_T_PKG = re.compile(r'package\s*=\s*["\']([^"\']+)["\']')
_T_INLINE_ARR = re.compile(r"^\s*(?:dependencies|[A-Za-z0-9_.-]+)\s*=\s*\[(.*)\]\s*,?\s*$")
_QUOTED_ITEM = re.compile(r'["\']([^"\']+)["\']')
_L_NM = re.compile(r'"((?:[^"]*node_modules/)([^"]+))"\s*:')
_L_NAME = re.compile(r'^\s*name\s*=\s*["\']([^"\']+)["\']')
_GO = re.compile(r"^(?:require\s+)?([^\s]+)\s+(v[^\s]+)")
_GO_BLK = re.compile(r"^(require|exclude|replace|retract)\s*\(\s*$")
_USES = re.compile(r"""^\s*(?:-\s*)?uses\s*:\s*(["']?)([^"'\s#]+)\1""")
_J_KV = re.compile(r'^\s*"([^"]+)"\s*:\s*"([^"]*)"\s*,?\s*$')
_J_INLINE = re.compile(r'"(dependencies|devDependencies|peerDependencies|optionalDependencies)"\s*:\s*\{([^}]*)\}')
_J_PAIR = re.compile(r'"([^"]+)"\s*:\s*"([^"]*)"')
_J_SEC = re.compile(r'^\s*"([^"]+)"\s*:\s*\{\s*$')
_GIT = re.compile(r"\bgit\s+clone\s+(https://[^\s`'\"]+)")
_GH = re.compile(r"\bgh\s+repo\s+clone\s+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
_GHURL = re.compile(r"(https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
_SEG_SPLIT = re.compile(r"[|;&]+")
_CMD_TOK = re.compile(r"\b(npx|uvx)\s+([^`'\"]+)")
_EXTRAS_RE = re.compile(r"\[.*$")
_HINTS = frozenset({"install", "skill", "clone", "curl", "wget", "download"})
_NPM_SECS = frozenset({"dependencies", "devDependencies", "peerDependencies", "optionalDependencies"})
_NPM_SKIP_PREFS = ("workspace:", "file:", "link:", "portal:", "git+", "github:", "https://", "ht" + "tp://")
_CRG_SECS = frozenset({"dependencies", "dev-dependencies", "build-dependencies"})
_CRG_SUB_RE = re.compile(
    r"^(?:workspace\.|target\.[^.]+\.)?(?:dependencies|dev-dependencies|build-dependencies)\.([A-Za-z0-9_-]+)$"
)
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


@dataclass(frozen=True)
class AddedLine:
    path: str
    line: int
    content: str


def parse_unified_diff(diff_text: str) -> list[AddedLine]:
    out: list[AddedLine] = []
    path: str | None = None
    ln, old_rem, new_rem, in_h = 0, 0, 0, False
    for raw in diff_text.splitlines():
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
    name = PurePosixPath(path).name
    low = name.lower()
    if low.startswith("requirements") and low.endswith(".txt"):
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
    if _DIRECT_URL.search(base) or " @ " in base or not (m := _REQ.match(base)):
        return None
    vm = _VER.search(m[2])
    return Dependency("pip", m[1], vm[1].strip() if vm else None, path, ln, text.strip(), "manifest")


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
    if target.startswith("@"):
        idx = target.find("@", 1)
        return (target[:idx], target[idx + 1 :] or None) if idx > 0 else (target, None)
    idx = target.find("@")
    return (target[:idx], target[idx + 1 :] or None) if idx > 0 else (target, None)


def _toml(text: str) -> dict[str, Any]:
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    return d if isinstance(d, dict) else {}


def _t_secs(text: str) -> dict[int, str]:
    sec, out = "", {}
    for i, ln in enumerate(text.splitlines(), 1):
        if m := _T_SEC.match(ln):
            sec = m[1].strip()
        out[i] = sec
    return out


def _j_secs(text: str) -> dict[int, str]:
    depth, cur, out = 0, "", {}
    for i, ln in enumerate(text.splitlines(), 1):
        if depth == 1 and (m := _J_SEC.match(ln)):
            cur = m[1]
        out[i] = cur
        depth += ln.count("{") - ln.count("}")
        if depth <= 1:
            cur = ""
    return out


def _go_secs(text: str) -> dict[int, str]:
    cur, out = "", {}
    for i, ln in enumerate(text.splitlines(), 1):
        st = ln.split("//", 1)[0].strip()
        if m := _GO_BLK.match(st):
            cur = m[1]
            out[i] = ""
            continue
        if st == ")" and cur:
            cur = ""
            out[i] = ""
            continue
        out[i] = cur
    return out


def _py_names(text: str) -> set[str]:
    d, names = _toml(text), set()
    raw_proj = d.get("project")
    proj: dict[str, Any] = raw_proj if isinstance(raw_proj, dict) else {}
    lists: list[Any] = [proj.get("dependencies", [])]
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
                    names.add(k.lower())
    return names


def _cargo_deps(text: str) -> dict[str, str | None]:
    d = _toml(text)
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
                    ver = raw_ver if isinstance(raw_ver, str) else None
                    out[pkg] = ver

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


def _npm_names(text: str) -> set[str]:
    try:
        d = json.loads(text)
    except json.JSONDecodeError:
        return set()
    if not isinstance(d, dict):
        return set()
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
            "project.optional-dependencies",
            "dependency-groups",
            "tool.poetry.dependencies",
            "tool.poetry.dev-dependencies",
        }
        or s.startswith("project.optional-dependencies.")
        or (s.startswith("tool.poetry.group.") and s.endswith(".dependencies"))
    )


def _crg_sec(s: str) -> bool:
    return (
        s in _CRG_SECS
        or s == "workspace.dependencies"
        or (s.startswith("target.") and s.endswith((".dependencies", ".dev-dependencies", ".build-dependencies")))
    )


def _structured(it: AddedLine, kind: str, ctx: dict[str, Any], sec_override: str | None = None) -> list[Dependency]:
    sec: str | None = ctx.get("sections", {}).get(it.line) if ctx else sec_override
    if kind == "pyproject":
        if sec is not None and not _py_sec(sec):
            return []
        kn = ctx.get("names")
        if arr_m := _T_INLINE_ARR.match(it.content):
            out_arr: list[Dependency] = []
            for qm in _QUOTED_ITEM.finditer(arr_m[1]):
                d = _pip(it.path, it.line, qm[1])
                if d and (kn is None or d.name.lower() in kn):
                    out_arr.append(d)
            return out_arr
        if m := _T_STR.match(it.content):
            d = _pip(it.path, it.line, m[1])
            return [d] if d and (kn is None or d.name.lower() in kn) else []
        if (kv := _T_KV.match(it.content)) and kv[1].lower() != "python" and not _NON_REG_PATH_RE.search(kv[2]):
            if sec is None and kv[1].lower() in _PY_META:
                return []
            if sec is not None and "poetry" not in sec:
                return []
            if kn is None or kv[1].lower() in kn:
                vm = _T_VER.search(kv[2])
                return [
                    Dependency(
                        "pip",
                        kv[1],
                        vm[1] if vm else kv[2].strip("\"', "),
                        it.path,
                        it.line,
                        it.content.strip(),
                        "manifest",
                    )
                ]
        return []
    if kind == "package_json":
        out_npm: list[Dependency] = []
        if inline_matches := list(_J_INLINE.finditer(it.content)):
            kn = ctx.get("names")
            for im in inline_matches:
                for pm in _J_PAIR.finditer(im[2]):
                    dep = _npm_dep(it.path, it.line, pm[1], pm[2], it.content)
                    if dep and (kn is None or dep.name in kn):
                        out_npm.append(dep)
            return out_npm
        if (sec is not None and sec not in _NPM_SECS) or not (kv := _J_KV.match(it.content)):
            return []
        name, val, kn = kv[1], kv[2], ctx.get("names")
        if name in _NPM_SECS:
            return []
        if sec is None and not (val and (val[0] in "0123456789^~><=*" or val.lower().startswith("npm:"))):
            return []
        dep = _npm_dep(it.path, it.line, name, val, it.content)
        return [dep] if dep and (kn is None or dep.name in kn) else []
    # cargo_toml
    if sec is not None and _CRG_SUB_RE.match(sec):
        return []
    if (
        (sec is not None and not _crg_sec(sec))
        or not (kv := _T_KV.match(it.content))
        or _NON_REG_PATH_RE.search(kv[2])
        or _WS_TRUE_RE.search(kv[2])
    ):
        return []
    pm_t = _T_PKG.search(kv[2])
    crate_name = pm_t[1] if pm_t else kv[1]
    kd: dict[str, str | None] | None = ctx.get("deps")
    if kd is not None and crate_name not in kd:
        return []
    vm = _T_VER.search(kv[2])
    return [
        Dependency(
            "cargo",
            crate_name,
            kd[crate_name] if kd is not None else (vm[1] if vm else kv[2].strip("\"', ")),
            it.path,
            it.line,
            it.content.strip(),
            "manifest",
        )
    ]


def _cargo_subtables(items: list[AddedLine], known: dict[str, str | None] | None) -> list[Dependency]:
    """Extract `[dependencies.<crate>]` table declarations from sequential lines."""
    out: list[Dependency] = []
    cur_crate: str | None = None
    cur_line = 1
    buf: list[str] = []

    def _flush() -> None:
        if cur_crate is None:
            return
        body = "\n".join(buf)
        if _NON_REG_PATH_RE.search(body) or _WS_TRUE_RE.search(body):
            return
        pm = _T_PKG.search(body)
        name = pm[1] if pm else cur_crate
        if known is not None and name not in known:
            return
        vm = _T_VER.search(body)
        ver = known[name] if known is not None else (vm[1] if vm else None)
        out.append(Dependency("cargo", name, ver, items[0].path, cur_line, f"[{cur_crate}]", "manifest"))

    for it in items:
        if m := _T_SEC.match(it.content):
            _flush()
            sm = _CRG_SUB_RE.match(m[1].strip())
            cur_crate, cur_line, buf = (sm[1], it.line, []) if sm else (None, 1, [])
        elif cur_crate is not None:
            buf.append(it.content)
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


def _parse_uvx_pkg(arg_str: str) -> str | None:
    toks = arg_str.split()
    i = 0
    chosen: str | None = None
    while i < len(toks):
        raw = toks[i]
        tok = raw.strip(_TRIM)
        if not tok:
            i += 1
            continue
        if tok in {"--from", "--with"} and i + 1 < len(toks):
            chosen = toks[i + 1]
            break
        if tok.startswith(("--from=", "--with=")):
            chosen = raw.split("=", 1)[1]
            break
        if tok in {"--python", "-p", "--index", "--default-index"}:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        chosen = raw
        break
    if not chosen or _is_local_or_url_tok(chosen):
        return None
    return _EXTRAS_RE.sub("", _strip_v(chosen))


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
            pkg = _parse_npx_pkg(rest) if cmd == "npx" else _parse_uvx_pkg(rest)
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
        return {"sections": _t_secs(text), "names": _py_names(text), "raw": text}
    if kind == "package_json":
        return {"sections": _j_secs(text), "names": _npm_names(text), "raw": text}
    if kind == "cargo_toml":
        return {"sections": _t_secs(text), "deps": _cargo_deps(text), "raw": text}
    if kind == "go_mod":
        return {"sections": _go_secs(text), "raw": text}
    if kind == "cargo_lock":
        pkgs = _toml(text).get("package", [])
        return {
            "raw": text,
            "sourced": {
                p["name"]
                for p in pkgs
                if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("source"), str)
            }
            if isinstance(pkgs, list)
            else set(),
        }
    return {}


def _context_matches(text: str, items: list[AddedLine]) -> bool:
    lines = text.splitlines()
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
    elif kind == "package_lock" and (m := _L_NM.search(it.content)) and m[2].strip():
        out.append(Dependency("npm", m[2].strip(), None, it.path, it.line, it.content.strip(), "manifest"))
    elif kind == "cargo_lock" and (m := _L_NAME.match(it.content)) and ((s := ctx.get("sourced")) is None or m[1] in s):
        out.append(Dependency("cargo", m[1], None, it.path, it.line, it.content.strip(), "manifest"))
    elif kind == "go_mod":
        st = it.content.split("//", 1)[0].strip()
        active_blk = ctx.get("sections", {}).get(it.line, go_blk) if ctx else go_blk
        if (
            st
            and "=>" not in st
            and st not in {"(", ")"}
            and active_blk in {"", "require"}
            and (st.startswith("require ") or active_blk == "require")
            and not st.endswith("(")
            and (m := _GO.match(st))
            and "/" in m[1]
        ):
            out.append(Dependency("go", m[1], m[2], it.path, it.line, it.content.strip(), "manifest"))
    elif kind == "github_actions" and (m := _USES.match(it.content)):
        tr = m[2]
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
    for it in items:
        if kind in {"pyproject", "cargo_toml"} and not ctx and (tm := _T_SEC.match(it.content)):
            cur_sec = tm[1].strip()
        if kind == "go_mod" and not ctx:
            st = it.content.split("//", 1)[0].strip()
            if gm := _GO_BLK.match(st):
                go_blk = gm[1]
                continue
            if st == ")" and go_blk:
                go_blk = ""
                continue
        deps.extend(_line(it, kind, ctx, skip_l, skip_d, sec_override=cur_sec, go_blk=go_blk))
    if kind == "cargo_toml":
        deps.extend(_cargo_subtables(items, ctx.get("deps")))
    return deps


def extract_from_diff(
    diff_text: str,
    file_reader: Callable[[str], str | None] | None = None,
    skip_local_actions: bool = True,
    skip_docker_actions: bool = True,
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
        deps.extend(_process_file_lines(items, k, ctx, skip_local_actions, skip_docker_actions))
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
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    data = None
                if isinstance(data, dict):
                    sm, lns = _j_secs(text), text.splitlines()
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
            items = [AddedLine(rel, i, line) for i, line in enumerate(text.splitlines(), 1)]
            deps.extend(_process_file_lines(items, k, _ctx(rel, k, _r), skip_local_actions, skip_docker_actions))
    return _dedupe(deps)
