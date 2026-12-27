"""Registry HTTP client: HTTPS/SSRF guards, DNS pinning, Go case-encoding, retry, cache."""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import tempfile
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
_NORM_SEP = re.compile(r"[-_.]+")
Transport = Callable[[str, dict[str, str], float], HttpResponse]


class SSRFError(ValueError):
    """Blocked non-HTTPS or non-public-IP URL."""


class TransientDNSError(OSError):
    """Transient DNS resolution error eligible for retry."""


def _q(val: str, safe: str = "") -> str:
    return urllib.parse.quote(val, safe=safe)


def escape_go_module(module: str) -> str:
    """Case-encode Go module path per proxy protocol (`A` -> `!a`)."""
    return "".join(f"!{c.lower()}" if "A" <= c <= "Z" else c for c in module)


def _valid_go_path(val: str) -> bool:
    if not val or any(ord(c) < 32 or ord(c) == 127 for c in val):
        return False
    return all(seg not in {"", ".", ".."} for seg in val.split("/"))


def normalize_pypi(name: str) -> str:
    return _NORM_SEP.sub("-", name).lower()


def npm_collision_variants(name: str) -> list[str]:
    low = name.lower()
    out: list[str] = []
    for cand in (_NORM_SEP.sub("-", low), _NORM_SEP.sub("_", low), low):
        if cand not in out:
            out.append(cand)
    return out


def _check_ip(ip_s: str) -> None:
    a = ipaddress.ip_address(ip_s)
    if (
        not a.is_global
        or a.is_private
        or a.is_loopback
        or a.is_link_local
        or a.is_reserved
        or a.is_multicast
        or a.is_unspecified
    ):
        raise SSRFError(f"Blocked non-public IP: {ip_s}")


def _is_noncanonical_ipv4(host: str) -> bool:
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        pass
    last = host.rsplit(".", 1)[-1]
    return last.isdigit()


def validate_https_url(url: str, resolver: Callable[..., Any] | None = None) -> list[str]:
    p = urllib.parse.urlparse(url)
    try:
        port = p.port
    except ValueError as exc:
        raise SSRFError(f"Invalid port in URL: {url}") from exc
    if p.scheme != "https" or not p.hostname:
        raise SSRFError(f"Blocked URL: {url}")
    host = p.hostname.rstrip(".")
    if not host or host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise SSRFError(f"Blocked URL host: {url}")
    try:
        ipaddress.ip_address(host)
        lit = True
    except ValueError:
        lit = False
    if lit:
        _check_ip(host)
        return [host]
    if _is_noncanonical_ipv4(host):
        raise SSRFError(f"Blocked non-canonical IPv4 host: {host}")
    if resolver is None:
        return []
    try:
        infos = resolver(host, port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise TransientDNSError(f"DNS failed for {host}: {exc}") from exc
    ips: list[str] = []
    for info in infos:
        sa = info[4]
        if isinstance(sa, tuple) and sa and isinstance(sa[0], str):
            _check_ip(sa[0])
            if sa[0] not in ips:
                ips.append(sa[0])
    if not ips:
        raise TransientDNSError(f"DNS returned no addresses for {host}")
    return ips


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection pinning TCP connect to DNS-validated public IPs."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        timeout: float | None = None,
        *,
        resolver: Callable[..., Any] = socket.getaddrinfo,
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout, context=context)
        self._resolver = resolver
        self._ssl_ctx = context

    def connect(self) -> None:
        port = self.port or 443
        host_part = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        ips = validate_https_url(f"https://{host_part}:{port}/", resolver=self._resolver)
        last_exc: OSError | None = None
        raw_sock: socket.socket | None = None
        for ip in ips:
            try:
                raw_sock = socket.create_connection((ip, port), self.timeout)
                break
            except OSError as exc:
                last_exc = exc
        if raw_sock is None:
            raise last_exc or OSError(f"Failed to connect to {self.host}:{port}")
        ctx = self._ssl_ctx
        if ctx is None:
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, resolver: Callable[..., Any] = socket.getaddrinfo) -> None:
        super().__init__()
        self._resolver = resolver

    def https_open(self, req: urllib.request.Request) -> Any:
        def _factory(host: str, **kwargs: Any) -> _PinnedHTTPSConnection:
            return _PinnedHTTPSConnection(
                host,
                port=kwargs.get("port"),
                timeout=kwargs.get("timeout"),
                resolver=self._resolver,
                context=kwargs.get("context"),
            )

        return self.do_open(_factory, req)


def _origin(url: str) -> tuple[str, int]:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").rstrip(".").lower()
    return host, p.port or (443 if p.scheme == "https" else 80)


def _strip_auth_headers(req: urllib.request.Request) -> None:
    for hdr_map in (req.headers, req.unredirected_hdrs):
        for key in [k for k in hdr_map if k.lower() == "authorization"]:
            del hdr_map[key]


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, resolver: Callable[..., Any] = socket.getaddrinfo) -> None:
        super().__init__()
        self._resolver = resolver

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        validate_https_url(newurl, resolver=self._resolver)
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and _origin(req.full_url) != _origin(newurl):
            _strip_auth_headers(new_req)
        return new_req


def _default_transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
    validate_https_url(url, resolver=None)
    opener = urllib.request.build_opener(_PinnedHTTPSHandler(socket.getaddrinfo), _SafeRedirect(socket.getaddrinfo))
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
        and urllib.parse.urlparse(url).hostname == "api.github.com"
        and (_hdr(hdrs, "X-RateLimit-Remaining") == "0" or _hdr(hdrs, "Retry-After") is not None)
    )


def _sem_key(v: str) -> tuple[int, int, int, int, str]:
    m = _SEMVER.match(v.strip())
    return (int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1, m[4] or "") if m else (999999, 999999, 999999, 1, v)


def _dl_pair(raw: Any) -> tuple[int | None, str]:
    return (raw, "ok") if isinstance(raw, int) and not isinstance(raw, bool) else (None, "unverified")


class RegistryCache:
    """In-memory single-run cache (+ negative) and atomic positive-only disk cache."""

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
        status = e.get("status")
        stored_at = e.get("stored_at")
        body = e.get("body")
        if (
            isinstance(status, bool)
            or status != 200
            or isinstance(stored_at, bool)
            or not isinstance(stored_at, (int, float))
            or not isinstance(body, str)
        ):
            return None, None, False
        etag = e.get("etag") if isinstance(e.get("etag"), str) else None
        resp = HttpResponse(200, {"ETag": etag} if etag else {}, body.encode("utf-8"), etag)
        return resp, etag, (self._clock() - float(stored_at)) < self._ttl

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
            tmp_name: str | None = None
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self._path.parent, delete=False, suffix=".tmp"
                ) as tf:
                    tmp_name = tf.name
                    tf.write(json.dumps(self._disk, sort_keys=True))
                    tf.flush()
                os.replace(tmp_name, self._path)
            except OSError:
                if tmp_name:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass


class RegistryClient:
    """Thread-safe multi-registry client with per-key singleflight deduplication."""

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
        self._sf_lock = threading.Lock()
        self._inflight: dict[tuple[str, str], threading.Event] = {}

    def _memo(self, key: tuple[str, str], fn: Callable[[], LookupResult]) -> LookupResult:
        while True:
            if (hit := self._cache.get_mem(key)) is not None:
                return hit
            with self._sf_lock:
                if (hit := self._cache.get_mem(key)) is not None:
                    return hit
                ev = self._inflight.get(key)
                if ev is None:
                    ev = threading.Event()
                    self._inflight[key] = ev
                    owner = True
                else:
                    owner = False
            if not owner:
                ev.wait()
                continue
            try:
                res = fn()
                return self._cache.set_mem(key, res)
            finally:
                with self._sf_lock:
                    self._inflight.pop(key, None)
                    ev.set()

    def _delay(self, attempt: int, hdrs: dict[str, str]) -> float:
        if (ra := _hdr(hdrs, "Retry-After")) is not None:
            try:
                return min(float(ra), 5.0)
            except ValueError:
                pass
        return min(self._bo * (2**attempt) + self._jitter(), 5.0)

    def _fetch(self, url: str, *, cache_positive: bool = True) -> tuple[HttpResponse | None, str | None]:
        cached, etag, fresh = self._cache.get_disk(url) if cache_positive else (None, None, False)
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
                validate_https_url(url, resolver=self._res)
                resp = self._tr(url, hdrs, self._to)
            except SSRFError as exc:
                return None, str(exc)
            except (TimeoutError, OSError, http.client.HTTPException) as exc:
                err = str(exc)
                if i < self._retries:
                    self._sleep(self._delay(i, {}))
                    continue
                return None, err
            retag = resp.etag or _hdr(resp.headers, "ETag")
            if resp.status == 304 and cached:
                if cache_positive:
                    self._cache.set_disk(url, 200, cached.body, retag or etag, True)
                return cached, None
            if (resp.status in _RETRY or _gh_rl(url, resp.status, resp.headers)) and i < self._retries:
                self._sleep(self._delay(i, resp.headers))
                continue
            if resp.status == 200 and cache_positive:
                self._cache.set_disk(url, 200, resp.body, retag, True)
            return resp, None
        return None, err

    def _get_json(self, url: str, nf: set[int]) -> tuple[Any, LookupResult | None]:
        cached, etag, fresh = self._cache.get_disk(url)
        if cached and fresh:
            try:
                return json.loads(cached.body.decode("utf-8")), None
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if self._tok and url.startswith("https://api.github.com/"):
            hdrs["Authorization"] = f"Bearer {self._tok}"
        if etag:
            hdrs["If-None-Match"] = etag
        resp, err = self._fetch_raw_with_headers(url, hdrs, cached, etag)
        if not resp:
            return None, LookupResult(None, url=url, error=err or "Network failure")
        if resp.status in nf:
            return None, LookupResult(False, resp.status, url)
        if _gh_rl(url, resp.status, resp.headers):
            return None, LookupResult(None, 403, url, error="GitHub API rate limit exceeded")
        if resp.status != 200:
            return None, LookupResult(None, resp.status, url, error=f"HTTP {resp.status}")
        try:
            data = json.loads(resp.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, LookupResult(None, 200, url, error=f"Malformed JSON: {exc}")
        retag = resp.etag or _hdr(resp.headers, "ETag")
        self._cache.set_disk(url, 200, resp.body, retag, True)
        return data, None

    def _fetch_raw_with_headers(
        self, url: str, hdrs: dict[str, str], cached: HttpResponse | None, etag: str | None
    ) -> tuple[HttpResponse | None, str | None]:
        err: str | None = None
        for i in range(self._retries + 1):
            try:
                validate_https_url(url, resolver=self._res)
                resp = self._tr(url, hdrs, self._to)
            except SSRFError as exc:
                return None, str(exc)
            except (TimeoutError, OSError, http.client.HTTPException) as exc:
                err = str(exc)
                if i < self._retries:
                    self._sleep(self._delay(i, {}))
                    continue
                return None, err
            if resp.status == 304 and cached:
                retag = resp.etag or _hdr(resp.headers, "ETag") or etag
                return HttpResponse(200, {"ETag": retag} if retag else {}, cached.body, retag), None
            if (resp.status in _RETRY or _gh_rl(url, resp.status, resp.headers)) and i < self._retries:
                self._sleep(self._delay(i, resp.headers))
                continue
            return resp, None
        return None, err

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

        def _meta() -> LookupResult:
            url = f"https://registry.npmjs.org/{enc}"
            data, fail = self._get_json(url, {404})
            if fail:
                return fail
            tmap = data.get("time", {}) if isinstance(data, dict) else {}
            ca, ad, ast = _age(tmap.get("created") if isinstance(tmap, dict) else None, self._now())
            return LookupResult(True, 200, url, ca, ad, None, "not_applicable", ast)

        base = self._memo(("npm", enc), _meta)
        if not include_downloads or base.exists is not True:
            return base

        def _dl() -> LookupResult:
            dd, df = self._get_json(f"https://api.npmjs.org/downloads/point/last-week/{enc}", set())
            dl, dst = _dl_pair(dd.get("downloads") if not df and isinstance(dd, dict) else None)
            return LookupResult(True, 200, base.url, base.created_at, base.age_days, dl, dst, base.age_status)

        return self._memo(("npm_dl", enc), _dl)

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
            if not _valid_go_path(module) or (version is not None and not _valid_go_path(version)):
                return LookupResult(None, error=f"Invalid Go module/version path: {module}@{version or ''}")
            esc = "/".join(_q(seg, safe="!") for seg in escape_go_module(module).split("/"))
            url = (
                f"https://proxy.golang.org/{esc}/@v/{_q(escape_go_module(version), safe='!')}.info"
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
                    first_v = sorted(vers, key=_sem_key)[0]
                    if _valid_go_path(first_v):
                        idata, ifail = self._get_json(
                            f"https://proxy.golang.org/{esc}/@v/{_q(escape_go_module(first_v), safe='!')}.info",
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
                cdata, cfail = self._get_json(last, {404})
                if cfail is None:
                    if isinstance(cdata, dict) and cdata.get("type") == "file":
                        return LookupResult(True, 200, last)
                    continue
                if cfail.exists is None:
                    return cfail
            return LookupResult(False, 404, last, detail="missing_action_definition")

        return self._memo(("gh_act", f"{owner.lower()}/{repo.lower()}/{subpath or ''}@{ref}:{ref_kind}"), _run)

    def check_existence_only(self, ecosystem: str, name: str) -> LookupResult:
        if ecosystem == "pip":
            return self.check_pypi(name)
        if ecosystem == "npm":
            return self.check_npm(name, False)
        return self.check_cargo(name) if ecosystem == "cargo" else LookupResult(None, error=f"Unsupported: {ecosystem}")
