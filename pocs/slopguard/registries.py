"""Registry HTTP client: HTTPS/SSRF guards, Go case-encoding, retry, cache."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from models import HttpResponse, LookupResult

USER_AGENT = "SlopGuard/0.1 (+https://github.com/combsmith/incubator)"
_RETRY = frozenset({429, 500, 502, 503, 504})
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?")
Transport = Callable[[str, dict[str, str], float], HttpResponse]


class SSRFError(ValueError):
    """Blocked non-HTTPS or non-public-IP URL."""


def _q(val: str) -> str:
    return urllib.parse.quote(val, safe="")


def escape_go_module(module: str) -> str:
    """Case-encode Go module path per proxy protocol (`A` -> `!a`)."""
    return "".join(f"!{c.lower()}" if "A" <= c <= "Z" else c for c in module)


def normalize_pypi(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def npm_collision_variants(name: str) -> list[str]:
    low = name.lower()
    d, u = low.replace("_", "-"), low.replace("-", "_")
    return [d] if d == u else [d, u]


def _check_ip(ip_s: str) -> None:
    a = ipaddress.ip_address(ip_s)
    if a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified:
        raise SSRFError(f"Blocked non-public IP: {ip_s}")


def validate_https_url(url: str, resolver: Callable[..., Any] | None = None) -> None:
    p = urllib.parse.urlparse(url)
    host = p.hostname
    if p.scheme != "https" or not host or host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise SSRFError(f"Blocked URL: {url}")
    try:
        ipaddress.ip_address(host)
        lit = True
    except ValueError:
        lit = False
    if lit:
        _check_ip(host)
        return
    if resolver is not None:
        try:
            infos = resolver(host, p.port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise SSRFError(f"DNS failed for {host}: {exc}") from exc
        for info in infos:
            sa = info[4]
            if isinstance(sa, tuple) and sa and isinstance(sa[0], str):
                _check_ip(sa[0])


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        validate_https_url(newurl, resolver=socket.getaddrinfo)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
    validate_https_url(url, resolver=socket.getaddrinfo)
    opener = urllib.request.build_opener(_SafeRedirect())
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener.open(req, timeout=timeout) as r:
            h = dict(r.headers.items())
            return HttpResponse(int(r.status), h, r.read(), r.headers.get("ETag"))
    except urllib.error.HTTPError as exc:
        h = dict(exc.headers.items()) if exc.headers else {}
        return HttpResponse(int(exc.code), h, exc.read() if exc.fp else b"", h.get("ETag"))


def _hdr(headers: dict[str, str], target: str) -> str | None:
    low = target.lower()
    return next((v for k, v in headers.items() if k.lower() == low), None)


def _age(iso: str | None, now: datetime) -> tuple[str | None, int | None, str]:
    if not isinstance(iso, str) or not iso:
        return None, None, "unverified_age"
    try:
        dt = datetime.fromisoformat(f"{iso[:-1]}+00:00" if iso.endswith("Z") else iso)
    except ValueError:
        return None, None, "unverified_age"
    dt = (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(UTC)
    return dt.isoformat().replace("+00:00", "Z"), max(0, (now - dt).days), "ok"


def _gh_rl(url: str, status: int, hdrs: dict[str, str]) -> bool:
    return (
        status == 403
        and "api.github.com" in url
        and (_hdr(hdrs, "X-RateLimit-Remaining") == "0" or _hdr(hdrs, "Retry-After") is not None)
    )


def _sem_key(v: str) -> tuple[int, int, int, int, str]:
    m = _SEMVER.match(v.strip())
    return (int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1, m[4] or "") if m else (999999, 999999, 999999, 1, v)


def _dl_pair(raw: Any) -> tuple[int | None, str]:
    return (raw, "ok") if isinstance(raw, int) and not isinstance(raw, bool) else (None, "unverified")


class RegistryCache:
    """In-memory single-run cache (+ negative) and positive-only disk cache."""

    def __init__(
        self, cache_dir: Path | None = None, ttl_seconds: int = 3600, clock: Callable[[], float] = time.time
    ) -> None:
        self._lock = threading.Lock()
        self._mem: dict[tuple[str, str], LookupResult] = {}
        self._ttl, self._clock = ttl_seconds, clock
        self._path = cache_dir / "slopguard-positive-cache.json" if cache_dir else None
        self._disk: dict[str, dict[str, Any]] = {}
        if self._path and self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._disk = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass

    @staticmethod
    def _dkey(url: str) -> str:
        return f"{url}#{hashlib.sha256(url.encode()).hexdigest()[:12]}"

    def get_mem(self, key: tuple[str, str]) -> LookupResult | None:
        with self._lock:
            return self._mem.get(key)

    def set_mem(self, key: tuple[str, str], res: LookupResult) -> LookupResult:
        with self._lock:
            self._mem[key] = res
        return res

    def get_disk(self, url: str) -> tuple[HttpResponse | None, str | None, bool]:
        with self._lock:
            e = self._disk.get(self._dkey(url))
        if not e:
            return None, None, False
        etag = e.get("etag") if isinstance(e.get("etag"), str) else None
        resp = HttpResponse(
            int(e.get("status", 200)), {"ETag": etag} if etag else {}, str(e.get("body", "")).encode(), etag
        )
        return resp, etag, (self._clock() - float(e.get("stored_at", 0.0))) < self._ttl

    def set_disk(self, url: str, status: int, body: bytes, etag: str | None, exists: bool) -> None:
        if not exists or status != 200 or self._path is None:
            return
        with self._lock:
            self._disk[self._dkey(url)] = {
                "stored_at": self._clock(),
                "status": 200,
                "etag": etag,
                "body": body.decode("utf-8", errors="replace"),
            }
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(json.dumps(self._disk, sort_keys=True), encoding="utf-8")
            except OSError:
                pass


class RegistryClient:
    """Thread-safe multi-registry client."""

    def __init__(
        self,
        transport: Transport | None = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        backoff_base: float = 0.2,
        cache: RegistryCache | None = None,
        github_token: str | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        jitter_fn: Callable[[], float] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        resolver: Callable[..., Any] | None = None,
    ) -> None:
        self._tr, self._to, self._retries, self._bo = (
            transport or _default_transport,
            timeout,
            max_retries,
            backoff_base,
        )
        self._cache = cache or RegistryCache()
        self._tok, self._sleep = github_token, sleep_fn
        self._jitter = jitter_fn or (lambda: secrets.randbelow(100) / 1000.0)
        self._now = now_fn or (lambda: datetime.now(UTC))
        self._res = resolver

    def _memo(self, key: tuple[str, str], fn: Callable[[], LookupResult]) -> LookupResult:
        if (hit := self._cache.get_mem(key)) is not None:
            return hit
        return self._cache.set_mem(key, fn())

    def _delay(self, attempt: int, hdrs: dict[str, str]) -> float:
        if (ra := _hdr(hdrs, "Retry-After")) is not None:
            try:
                return min(float(ra), 5.0)
            except ValueError:
                pass
        return min(self._bo * (2**attempt) + self._jitter(), 5.0)

    def _fetch(self, url: str) -> tuple[HttpResponse | None, str | None]:
        validate_https_url(url, resolver=self._res)
        cached, etag, fresh = self._cache.get_disk(url)
        if cached and fresh:
            return cached, None
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if self._tok and url.startswith("https://api.github.com/"):
            hdrs["Authorization"] = f"Bearer {self._tok}"
        if etag:
            hdrs["If-None-Match"] = etag
        err: str | None = None
        for i in range(self._retries + 1):
            try:
                resp = self._tr(url, hdrs, self._to)
            except (TimeoutError, OSError, SSRFError) as exc:
                err = str(exc)
                if i < self._retries and not isinstance(exc, SSRFError):
                    self._sleep(self._delay(i, {}))
                    continue
                return None, err
            retag = resp.etag or _hdr(resp.headers, "ETag")
            if resp.status == 304 and cached:
                self._cache.set_disk(url, 200, cached.body, retag or etag, True)
                return cached, None
            if (resp.status in _RETRY or _gh_rl(url, resp.status, resp.headers)) and i < self._retries:
                self._sleep(self._delay(i, resp.headers))
                continue
            if resp.status == 200:
                self._cache.set_disk(url, 200, resp.body, retag, True)
            return resp, None
        return None, err

    def _get_json(self, url: str, nf: set[int]) -> tuple[Any, LookupResult | None]:
        resp, err = self._fetch(url)
        if not resp:
            return None, LookupResult(None, url=url, error=err or "Network failure")
        if resp.status in nf:
            return None, LookupResult(False, resp.status, url)
        if _gh_rl(url, resp.status, resp.headers):
            return None, LookupResult(None, 403, url, error="GitHub API rate limit exceeded")
        if resp.status != 200:
            return None, LookupResult(None, resp.status, url, error=f"HTTP {resp.status}")
        try:
            return json.loads(resp.body.decode("utf-8")), None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, LookupResult(None, 200, url, error=f"Malformed JSON: {exc}")

    def check_pypi(self, name: str) -> LookupResult:
        norm = normalize_pypi(name)

        def _run() -> LookupResult:
            url = f"https://pypi.org/pypi/{_q(norm)}/json"
            data, fail = self._get_json(url, {404})
            if fail:
                return fail
            earliest: str | None = None
            rels = data.get("releases", {}) if isinstance(data, dict) else {}
            for files in rels.values() if isinstance(rels, dict) else ():
                for fi in files if isinstance(files, list) else ():
                    ts = fi.get("upload_time_iso_8601") or fi.get("upload_time") if isinstance(fi, dict) else None
                    if isinstance(ts, str) and (earliest is None or ts < earliest):
                        earliest = ts
            ca, ad, ast = _age(earliest, self._now())
            return LookupResult(True, 200, url, ca, ad, None, "not_applicable", ast)

        return self._memo(("pypi", norm), _run)

    def check_npm(self, name: str, include_downloads: bool = True) -> LookupResult:
        enc = urllib.parse.quote(name.lower(), safe="@").replace("%2F", "%2f")

        def _run() -> LookupResult:
            url = f"https://registry.npmjs.org/{enc}"
            data, fail = self._get_json(url, {404})
            if fail:
                return fail
            tmap = data.get("time", {}) if isinstance(data, dict) else {}
            ca, ad, ast = _age(tmap.get("created") if isinstance(tmap, dict) else None, self._now())
            dl, dst = (None, "not_applicable")
            if include_downloads:
                dd, df = self._get_json(f"https://api.npmjs.org/downloads/point/last-week/{enc}", set())
                dl, dst = _dl_pair(dd.get("downloads") if not df and isinstance(dd, dict) else None)
            return LookupResult(True, 200, url, ca, ad, dl, dst, ast)

        return self._memo(("npm" if include_downloads else "npm_ex", enc), _run)

    def check_cargo(self, name: str) -> LookupResult:
        low = name.lower()

        def _run() -> LookupResult:
            url = f"https://crates.io/api/v1/crates/{_q(low)}"
            data, fail = self._get_json(url, {404})
            if fail:
                return fail
            cr = data.get("crate", {}) if isinstance(data, dict) else {}
            ca, ad, ast = _age(cr.get("created_at") if isinstance(cr, dict) else None, self._now())
            raw = (
                (cr.get("recent_downloads") if cr.get("recent_downloads") is not None else cr.get("downloads"))
                if isinstance(cr, dict)
                else None
            )
            dl, dst = _dl_pair(raw)
            return LookupResult(True, 200, url, ca, ad, dl, dst, ast)

        return self._memo(("cargo", low), _run)

    def check_go(self, module: str, version: str | None = None) -> LookupResult:
        def _run() -> LookupResult:
            esc = escape_go_module(module)
            url = (
                f"https://proxy.golang.org/{esc}/@v/{escape_go_module(version)}.info"
                if version
                else f"https://proxy.golang.org/{esc}/@latest"
            )
            _d, fail = self._get_json(url, {404, 410})
            if fail:
                return fail
            ca, ad, ast = None, None, "unverified_age"
            lr, _ = self._fetch(f"https://proxy.golang.org/{esc}/@v/list")
            if lr and lr.status == 200:
                vers = [v.strip() for v in lr.body.decode("utf-8", errors="replace").splitlines() if v.strip()]
                if vers:
                    idata, ifail = self._get_json(
                        f"https://proxy.golang.org/{esc}/@v/{escape_go_module(sorted(vers, key=_sem_key)[0])}.info",
                        {404, 410},
                    )
                    if not ifail and isinstance(idata, dict):
                        ca, ad, ast = _age(idata.get("Time"), self._now())
            return LookupResult(True, 200, url, ca, ad, None, "not_applicable", ast)

        return self._memo(("go", f"{module}@{version or ''}"), _run)

    def check_github_repo(self, owner: str, repo: str) -> LookupResult:
        def _run() -> LookupResult:
            url = f"https://api.github.com/repos/{_q(owner)}/{_q(repo)}"
            _d, fail = self._get_json(url, {404})
            return fail or LookupResult(True, 200, url)

        return self._memo(("gh_repo", f"{owner.lower()}/{repo.lower()}"), _run)

    def check_github_action(
        self, owner: str, repo: str, ref: str, subpath: str | None = None, ref_kind: str = "action"
    ) -> LookupResult:
        def _run() -> LookupResult:
            rr = self.check_github_repo(owner, repo)
            if rr.exists is not True:
                return LookupResult(
                    rr.exists,
                    rr.status_code,
                    rr.url,
                    error=rr.error,
                    detail="missing_repo" if rr.exists is False else rr.detail,
                )
            base = f"https://api.github.com/repos/{_q(owner)}/{_q(repo)}"
            ref_url = f"{base}/commits/{_q(ref)}"
            _rd, rf = self._get_json(ref_url, {404, 422})
            if rf:
                return LookupResult(
                    rf.exists,
                    rf.status_code,
                    ref_url,
                    error=rf.error,
                    detail="missing_ref" if rf.exists is False else None,
                )
            cands = (
                [subpath]
                if ref_kind == "reusable_workflow" and subpath
                else [f"{subpath}/{f}" if subpath else f for f in ("action.yml", "action.yaml", "Dockerfile")]
            )
            last = ""
            for rel in cands:
                qp = "/".join(_q(p) for p in rel.split("/"))
                last = f"{base}/contents/{qp}?ref={_q(ref)}"
                resp, err = self._fetch(last)
                if resp and resp.status == 200:
                    return LookupResult(True, 200, last)
                if not resp or resp.status != 404:
                    return LookupResult(
                        None,
                        resp.status if resp else None,
                        last,
                        error=err or f"HTTP {resp.status if resp else 'error'}",
                    )
            return LookupResult(False, 404, last, detail="missing_action_definition")

        return self._memo(("gh_act", f"{owner.lower()}/{repo.lower()}/{subpath or ''}@{ref}:{ref_kind}"), _run)

    def check_existence_only(self, ecosystem: str, name: str) -> LookupResult:
        if ecosystem == "pip":
            return self.check_pypi(name)
        if ecosystem == "npm":
            return self.check_npm(name, False)
        return self.check_cargo(name) if ecosystem == "cargo" else LookupResult(None, error=f"Unsupported: {ecosystem}")
