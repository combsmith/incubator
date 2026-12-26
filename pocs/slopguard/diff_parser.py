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

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_REQ = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*)$")
_VER = re.compile(r"([=<>!~^]+\s*[A-Za-z0-9.*+_!-]+)")
_T_SEC = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_T_STR = re.compile(r'^\s*["\']([^"\']+)["\']')
_T_KV = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*(.+?)\s*$")
_T_VER = re.compile(r'version\s*=\s*["\']([^"\']+)["\']')
_L_NM = re.compile(r'"((?:[^"]*node_modules/)([^"]+))"\s*:')
_L_NAME = re.compile(r'^\s*name\s*=\s*["\']([^"\']+)["\']')
_GO = re.compile(r"^(?:require\s+)?([^\s]+)\s+(v[^\s]+)")
_USES = re.compile(r"""^\s*(?:-\s*)?uses\s*:\s*(["']?)([^"'\s#]+)\1""")
_J_KV = re.compile(r'^\s*"([^"]+)"\s*:\s*(.+?)\s*,?\s*$')
_J_SEC = re.compile(r'^\s*"([^"]+)"\s*:\s*\{\s*$')
_GIT = re.compile(r"\bgit\s+clone\s+(https://[^\s`'\"]+)")
_GH = re.compile(r"\bgh\s+repo\s+clone\s+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
_NPX = re.compile(r"\bnpx\s+((?:-[A-Za-z-]+(?:\s+[^\s`'\"]+)*\s+)*[^\s`'\"]+)")
_UVX = re.compile(r"\buvx\s+([^\s`'\"|;&]+(?:\s+[^\s`'\"|;&]+){0,3})")
_GHURL = re.compile(r"(https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
_HINTS = frozenset({"install", "skill", "clone", "curl", "wget", "download"})
_NPM_SECS = frozenset({"dependencies", "devDependencies", "peerDependencies", "optionalDependencies"})
_CRG_SECS = frozenset({"dependencies", "dev-dependencies", "build-dependencies"})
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


@dataclass(frozen=True)
class AddedLine:
    path: str
    line: int
    content: str


def parse_unified_diff(diff_text: str) -> list[AddedLine]:
    out: list[AddedLine] = []
    path: str | None = None
    ln, in_h = 0, False
    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            path, in_h = None, False
        elif raw.startswith("+++ "):
            p = raw[4:].strip().strip('"')
            path, in_h = (None if p == "/dev/null" else p.removeprefix("b/").replace("\\", "/")), False
        elif raw.startswith("@@ ") and (m := _HUNK.match(raw)):
            ln, in_h = int(m[1]), True
        elif in_h and path is not None:
            if raw.startswith("+"):
                out.append(AddedLine(path, ln, raw[1:]))
                ln += 1
            elif not raw.startswith("-"):
                ln += 1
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
    if not s or s.startswith(("-", "git+", "http", "file:")):
        return None
    base = s.split(";", 1)[0].strip()
    if " @ " in base or not (m := _REQ.match(base)):
        return None
    vm = _VER.search(m[2])
    return Dependency("pip", m[1], vm[1].strip() if vm else None, path, ln, text.strip(), "manifest")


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
        tbls: list[Any] = [po.get("dependencies")]
        if isinstance(pg := po.get("group"), dict):
            tbls.extend(g.get("dependencies") for g in pg.values() if isinstance(g, dict))
        for t in tbls:
            if isinstance(t, dict):
                names.update(k.lower() for k in t if isinstance(k, str) and k.lower() != "python")
    return names


def _cargo_deps(text: str) -> dict[str, str | None]:
    d = _toml(text)
    out: dict[str, str | None] = {}

    def _add(t: Any) -> None:
        if isinstance(t, dict):
            for k, v in t.items():
                if isinstance(k, str) and isinstance(v, str):
                    out[k] = v
                elif isinstance(k, str) and isinstance(v, dict) and "path" not in v and "git" not in v:
                    raw_ver = v.get("version")
                    out[k] = raw_ver if isinstance(raw_ver, str) else None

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
            out.update(k for k in b if isinstance(k, str))
    return out


def _py_sec(s: str) -> bool:
    return (
        s in {"project", "project.optional-dependencies", "dependency-groups", "tool.poetry.dependencies"}
        or s.startswith("project.optional-dependencies.")
        or (s.startswith("tool.poetry.group.") and s.endswith(".dependencies"))
    )


def _crg_sec(s: str) -> bool:
    return (
        s in _CRG_SECS
        or s == "workspace.dependencies"
        or (s.startswith("target.") and s.endswith((".dependencies", ".dev-dependencies", ".build-dependencies")))
    )


def _structured(it: AddedLine, kind: str, ctx: dict[str, Any]) -> Dependency | None:
    sec: str | None = ctx.get("sections", {}).get(it.line) if ctx else None
    if kind == "pyproject":
        if sec is not None and not _py_sec(sec):
            return None
        kn = ctx.get("names")
        if m := _T_STR.match(it.content):
            d = _pip(it.path, it.line, m[1])
            return d if d and (kn is None or d.name.lower() in kn) else None
        if (
            (kv := _T_KV.match(it.content))
            and (sec is None or "poetry" in sec)
            and kv[1].lower() != "python"
            and (kn is None or kv[1].lower() in kn)
        ):
            vm = _T_VER.search(kv[2])
            return Dependency(
                "pip", kv[1], vm[1] if vm else kv[2].strip("\"', "), it.path, it.line, it.content.strip(), "manifest"
            )
        return None
    if kind == "package_json":
        if (sec is not None and sec not in _NPM_SECS) or not (kv := _J_KV.match(it.content)):
            return None
        name, val, kn = kv[1], kv[2].strip('", '), ctx.get("names")
        if (
            name in _NPM_SECS
            or (kn is not None and name not in kn)
            or (sec is None and not (val and val[0] in "0123456789^~><=*"))
        ):
            return None
        return Dependency("npm", name, val or None, it.path, it.line, it.content.strip(), "manifest")
    if (
        (sec is not None and not _crg_sec(sec))
        or not (kv := _T_KV.match(it.content))
        or re.search(r"\b(?:path|git)\s*=", kv[2])
    ):
        return None
    kd: dict[str, str | None] | None = ctx.get("deps")
    if kd is not None and kv[1] not in kd:
        return None
    vm = _T_VER.search(kv[2])
    return Dependency(
        "cargo",
        kv[1],
        kd[kv[1]] if kd is not None else (vm[1] if vm else kv[2].strip("\"', ")),
        it.path,
        it.line,
        it.content.strip(),
        "manifest",
    )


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
    for m in _NPX.finditer(text):
        tok = next((t.strip(_TRIM) for t in m[1].split() if t and not t.startswith("-")), None)
        if tok and (pkg := _strip_v(tok)) and not _skip_ref(None, pkg):
            out.append(Dependency("install_url", pkg, None, path, ln, text.strip(), "install_ref", "npx"))
    for m in _UVX.finditer(text):
        ts = [t.strip(_TRIM) for t in m[1].split()]
        t = (
            ts[ts.index("--from") + 1]
            if "--from" in ts and ts.index("--from") + 1 < len(ts)
            else next((x for x in ts if x and not x.startswith("-")), None)
        )
        if t and (pkg := _strip_v(t)) and not _skip_ref(None, pkg):
            out.append(Dependency("install_url", pkg, None, path, ln, text.strip(), "install_ref", "uvx"))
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
        return {"sections": _t_secs(text), "names": _py_names(text)}
    if kind == "package_json":
        return {"sections": _j_secs(text), "names": _npm_names(text)}
    if kind == "cargo_toml":
        return {"sections": _t_secs(text), "deps": _cargo_deps(text)}
    if kind == "cargo_lock":
        pkgs = _toml(text).get("package", [])
        return {
            "sourced": {
                p["name"]
                for p in pkgs
                if isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("source"), str)
            }
            if isinstance(pkgs, list)
            else set()
        }
    return {}


def _line(it: AddedLine, kind: str | None, ctx: dict[str, Any], skip_l: bool, skip_d: bool) -> list[Dependency]:
    dep: Dependency | None = None
    if kind == "requirements":
        dep = _pip(it.path, it.line, it.content)
    elif kind in {"pyproject", "package_json", "cargo_toml"}:
        dep = _structured(it, kind, ctx)
    elif kind == "package_lock" and (m := _L_NM.search(it.content)) and m[2].strip():
        dep = Dependency("npm", m[2].strip(), None, it.path, it.line, it.content.strip(), "manifest")
    elif kind == "cargo_lock" and (m := _L_NAME.match(it.content)) and ((s := ctx.get("sourced")) is None or m[1] in s):
        dep = Dependency("cargo", m[1], None, it.path, it.line, it.content.strip(), "manifest")
    elif kind == "go_mod":
        st = it.content.split("//", 1)[0].strip()
        if (
            st
            and st not in {"(", ")"}
            and st.split()[0] not in {"module", "go", "replace", "exclude", "retract", "toolchain"}
            and not (st.startswith("require") and st.endswith("("))
            and (m := _GO.match(st))
            and "/" in m[1]
        ):
            dep = Dependency("go", m[1], m[2], it.path, it.line, it.content.strip(), "manifest")
    elif kind == "github_actions" and (m := _USES.match(it.content)):
        tr = m[2]
        if tr.startswith("./"):
            dep = (
                None
                if skip_l
                else Dependency("github_actions", tr, None, it.path, it.line, it.content.strip(), "workflow", "action")
            )
        elif tr.startswith("docker://"):
            dep = (
                None
                if skip_d
                else Dependency("github_actions", tr, None, it.path, it.line, it.content.strip(), "workflow", "action")
            )
        elif "@" in tr:
            tgt, ref = tr.rsplit("@", 1)
            ps = tgt.split("/")
            if len(ps) >= 2 and ps[0] and ps[1] and ref:
                sub = "/".join(ps[2:]) or None
                dep = Dependency(
                    "github_actions",
                    f"{ps[0]}/{ps[1]}",
                    ref,
                    it.path,
                    it.line,
                    it.content.strip(),
                    "workflow",
                    "reusable_workflow" if sub and sub.startswith(".github/workflows/") else "action",
                    sub,
                )
    out = [dep] if dep else []
    if _is_doc(it.path):
        out.extend(_hallusquat(it.path, it.line, it.content))
    return out


def _dedupe(deps: list[Dependency]) -> list[Dependency]:
    seen: set[tuple[str, str, str, int]] = set()
    out: list[Dependency] = []
    for d in deps:
        if (k := (d.ecosystem, d.name, d.file, d.line)) not in seen:
            seen.add(k)
            out.append(d)
    return out


def extract_from_diff(
    diff_text: str,
    file_reader: Callable[[str], str | None] | None = None,
    skip_local_actions: bool = True,
    skip_docker_actions: bool = True,
) -> list[Dependency]:
    ctxs: dict[str, dict[str, Any]] = {}
    deps: list[Dependency] = []
    for it in parse_unified_diff(diff_text):
        k = _kind(it.path)
        ctxs.setdefault(it.path, _ctx(it.path, k, file_reader))
        deps.extend(_line(it, k, ctxs[it.path], skip_local_actions, skip_docker_actions))
    return _dedupe(deps)


def extract_from_directory(
    root: Path, skip_local_actions: bool = True, skip_docker_actions: bool = True
) -> list[Dependency]:
    res, deps = root.resolve(), []
    for dp, dns, fns in os.walk(res):
        dns[:] = sorted(d for d in dns if d not in _SKIP_DIRS)
        for fn in sorted(fns):
            fp = Path(dp) / fn
            rel = fp.relative_to(res).as_posix()
            k = _kind(rel)
            if k is None and not _is_doc(rel):
                continue
            try:
                text = fp.read_text(encoding="utf-8", errors="replace")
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
                            if isinstance(n, str):
                                ln = next(
                                    (
                                        i
                                        for i, t in enumerate(lns, 1)
                                        if f'"{n}"' in t and (sm.get(i) == s or len(lns) == 1)
                                    ),
                                    1,
                                )
                                deps.append(
                                    Dependency(
                                        "npm", n, v if isinstance(v, str) else None, rel, ln, f'"{n}"', "manifest"
                                    )
                                )
                    continue
            ctx = _ctx(rel, k, _r)
            for i, line in enumerate(text.splitlines(), 1):
                deps.extend(_line(AddedLine(rel, i, line), k, ctx, skip_local_actions, skip_docker_actions))
    return _dedupe(deps)
