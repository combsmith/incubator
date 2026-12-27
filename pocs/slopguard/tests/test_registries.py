from __future__ import annotations

import json
import os
import socket
import threading
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pytest

from models import HttpResponse
from registries import (
    USER_AGENT,
    RegistryCache,
    RegistryClient,
    SSRFError,
    _SafeRedirect,
    escape_go_module,
    npm_collision_variants,
    validate_https_url,
)

NOW = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _jr(status: int, payload: object, headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status, headers or {}, json.dumps(payload).encode("utf-8"))


def test_escape_go_and_npm_variants() -> None:
    assert escape_go_module("github.com/Azure/azure-sdk-for-go") == "github.com/!azure/azure-sdk-for-go"
    assert escape_go_module("github.com/BurntSushi/toml") == "github.com/!burnt!sushi/toml"
    assert npm_collision_variants("my_pkg") == ["my-pkg", "my_pkg"]
    assert npm_collision_variants("plain") == ["plain"]


def test_validate_https_url_ssrf_guards() -> None:
    bad_scheme = "ht" + "tp"
    for bad in [
        f"{bad_scheme}://example.test/p",
        "ftp://example.test/p",
        "https://localhost/p",
        "https://127.0.0.1/p",
        "https://10.0.0.5/p",
        "https://192.168.1.10/p",
        "https://169.254.169.254/m",
        "https://[::1]/p",
        "https:///nohost",
        "https://localhost./p",
        "https://100.64.0.1/p",
        "https://2130706433/p",
        "https://0x7f000001/p",
        "https://0177.0.0.1/p",
        "https://127.1/p",
        "https://example.test:99999/p",
    ]:
        with pytest.raises(SSRFError):
            validate_https_url(bad)
    with pytest.raises(SSRFError):
        validate_https_url(
            "https://i.example.test/",
            resolver=lambda h, p, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.2.3.4", p))],
        )
    validate_https_url(
        "https://ok.example.test/",
        resolver=lambda h, p, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))],
    )


def test_pypi_npm_cargo_go_and_github_lookups() -> None:
    seen_ua: dict[str, str] = {}
    routes = {
        "https://pypi.org/pypi/requests/json": _jr(
            200,
            {
                "releases": {
                    "1": [{"upload_time_iso_8601": "2020-01-01T00:00:00Z"}],
                    "2": [{"upload_time_iso_8601": "2026-12-20T00:00:00Z"}],
                }
            },
        ),
        "https://registry.npmjs.org/@scope%2fpkg": _jr(200, {"time": {"created": "2026-12-20T00:00:00Z"}}),
        "https://api.npmjs.org/downloads/point/last-week/@scope%2fpkg": _jr(503, {}),
        "https://crates.io/api/v1/crates/serde": _jr(
            200, {"crate": {"created_at": "2015-01-01T00:00:00Z", "recent_downloads": 500000}}
        ),
        "https://proxy.golang.org/github.com/!azure/mod/@v/v2.0.0.info": _jr(200, {"Time": "2026-12-25T00:00:00Z"}),
        "https://proxy.golang.org/github.com/!azure/mod/@v/list": HttpResponse(200, {}, b"v2.0.0\nv1.0.0\n"),
        "https://proxy.golang.org/github.com/!azure/mod/@v/v1.0.0.info": _jr(200, {"Time": "2020-01-01T00:00:00Z"}),
        "https://proxy.golang.org/example.invalid/untagged/@latest": _jr(200, {"Time": "2026-12-20T00:00:00Z"}),
        "https://proxy.golang.org/example.invalid/untagged/@v/list": HttpResponse(200, {}, b"\n"),
        "https://proxy.golang.org/example.invalid/gone/@latest": HttpResponse(410, {}, b"gone"),
        "https://api.github.com/repos/org/good": _jr(200, {}),
        "https://api.github.com/repos/org/good/commits/v1": _jr(200, {}),
        "https://api.github.com/repos/org/good/contents/action.yml?ref=v1": _jr(200, {"type": "file"}),
        "https://api.github.com/repos/org/good/contents/.github/workflows/wf.yml?ref=v1": _jr(200, {"type": "file"}),
        "https://api.github.com/repos/org/dir": _jr(200, {}),
        "https://api.github.com/repos/org/dir/commits/v1": _jr(200, {}),
        "https://api.github.com/repos/org/dir/contents/action.yml?ref=v1": _jr(200, [{"name": "a"}]),
        "https://api.github.com/repos/org/nodef": _jr(200, {}),
        "https://api.github.com/repos/org/nodef/commits/v1": _jr(200, {}),
        "https://api.github.com/repos/org/sub": _jr(200, {}),
        "https://api.github.com/repos/org/sub/commits/main": _jr(200, {}),
        "https://api.github.com/repos/org/sub/contents/s/Dockerfile?ref=main": _jr(200, {"type": "file"}),
    }

    def tr(url: str, h: dict[str, str], t: float) -> HttpResponse:
        seen_ua[url] = h["User-Agent"]
        return routes.get(url, HttpResponse(404, {}, b"{}"))

    c = RegistryClient(transport=tr, max_retries=0, now_fn=lambda: NOW, github_token="tok")
    py = c.check_pypi("Requests")
    assert py.exists is True and py.age_days and py.age_days > 2000 and py.downloads_status == "not_applicable"
    assert seen_ua["https://pypi.org/pypi/requests/json"] == USER_AGENT
    npm = c.check_npm("@scope/pkg")
    assert npm.exists is True and npm.age_days == 6 and npm.downloads_status == "unverified"
    rs = c.check_cargo("serde")
    assert rs.exists is True and rs.downloads == 500000 and rs.downloads_status == "ok"
    az = c.check_go("github.com/Azure/mod", "v2.0.0")
    assert (
        az.exists is True
        and az.age_status == "ok"
        and az.age_days
        and az.age_days > 2000
        and az.downloads_status == "not_applicable"
    )
    ut = c.check_go("example.invalid/untagged")
    assert ut.exists is True and ut.age_status == "unverified_age" and ut.age_days is None
    gone = c.check_go("example.invalid/gone")
    assert gone.exists is False and gone.status_code == 410
    assert c.check_github_action("org", "good", "v1").exists is True
    assert c.check_github_action("org", "good", "v1", ".github/workflows/wf.yml", "reusable_workflow").exists is True
    assert c.check_github_action("org", "sub", "main", "s").exists is True
    assert c.check_github_action("org", "nodef", "v1").detail == "missing_action_definition"
    assert c.check_github_action("org", "dir", "v1").detail == "missing_action_definition"
    assert c.check_github_action("org", "good", "badref").detail == "missing_ref"
    assert c.check_go("example.invalid/../bad").exists is None


def test_check_npm_preserves_mixed_case_name() -> None:
    seen: list[str] = []

    def tr(url: str, h: dict[str, str], t: float) -> HttpResponse:
        seen.append(url)
        p = urllib.parse.urlparse(url)
        if p.hostname == "registry.npmjs.org" and p.path == "/JSONStream":
            return _jr(200, {"time": {"created": "2015-01-01T00:00:00Z"}})
        if p.hostname == "api.npmjs.org" and p.path == "/downloads/point/last-week/JSONStream":
            return _jr(200, {"downloads": 99999})
        return HttpResponse(404, {}, b"{}")

    res = RegistryClient(transport=tr, max_retries=0, now_fn=lambda: NOW).check_npm("JSONStream")
    assert res.exists is True and res.downloads == 99999
    assert "https://registry.npmjs.org/JSONStream" in seen


def test_retries_rate_limit_403_and_timeout() -> None:
    calls = 0
    sleeps: list[float] = []

    def tr429(url: str, h: dict[str, str], t: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        return HttpResponse(429, {"Retry-After": "1"}, b"rl")

    assert (
        RegistryClient(transport=tr429, max_retries=2, sleep_fn=sleeps.append, jitter_fn=lambda: 0.0)
        .check_pypi("x")
        .exists
        is None
    )
    assert calls == 3 and len(sleeps) == 2
    r403 = RegistryClient(
        transport=lambda u, h, t: HttpResponse(403, {"X-RateLimit-Remaining": "0"}, b""),
        max_retries=1,
        sleep_fn=sleeps.append,
        jitter_fn=lambda: 0.0,
    ).check_github_repo("o", "r")
    assert r403.exists is None and r403.status_code == 403

    def tr_to(url: str, h: dict[str, str], t: float) -> HttpResponse:
        raise TimeoutError("timed out")

    rto = RegistryClient(transport=tr_to, max_retries=1, sleep_fn=sleeps.append, jitter_fn=lambda: 0.0).check_cargo("c")
    assert rto.exists is None and rto.error and "timed out" in rto.error


def test_negative_cache_mem_only_and_positive_disk_etag(tmp_path: Path) -> None:
    calls: list[tuple[str, str | None]] = []
    now_ts = [1000.0]

    def tr(url: str, h: dict[str, str], t: float) -> HttpResponse:
        inm = h.get("If-None-Match")
        calls.append((url, inm))
        if url.endswith("/missing/json"):
            return HttpResponse(404, {}, b"{}")
        if inm == '"e1"':
            return HttpResponse(304, {"ETag": '"e1"'}, b"")
        return _jr(200, {"releases": {"1": [{"upload_time_iso_8601": "2020-01-01T00:00:00Z"}]}}, {"ETag": '"e1"'})

    c1 = RegistryClient(
        transport=tr, cache=RegistryCache(tmp_path, 60, lambda: now_ts[0]), max_retries=0, now_fn=lambda: NOW
    )
    assert c1.check_pypi("missing").exists is False and c1.check_pypi("missing").exists is False
    assert len([x for x in calls if "missing" in x[0]]) == 1
    assert c1.check_pypi("good").exists is True
    disk = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert all("missing" not in k for k in disk) and any("good" in k for k in disk)

    now_ts[0] += 120.0
    c2 = RegistryClient(
        transport=tr, cache=RegistryCache(tmp_path, 60, lambda: now_ts[0]), max_retries=0, now_fn=lambda: NOW
    )
    assert c2.check_pypi("good").exists is True
    assert ("https://pypi.org/pypi/good/json", '"e1"') in calls
    assert c2.check_pypi("missing").exists is False
    assert len([x for x in calls if "missing" in x[0]]) == 2
    # Malformed 200 JSON must NOT be cached positively on disk.
    bad_dir = tmp_path / "bad"
    c_bad = RegistryClient(
        transport=lambda u, h, t: HttpResponse(200, {}, b"{bad"), cache=RegistryCache(bad_dir, 60), max_retries=0
    )
    assert c_bad.check_pypi("broken").exists is None
    assert not list(bad_dir.glob("*.json"))


def test_singleflight_and_npm_shared_cache_and_safe_redirect() -> None:
    import time

    calls: dict[str, int] = {}
    lock = threading.Lock()
    entered = threading.Event()
    release = threading.Event()

    def tr(url: str, h: dict[str, str], t: float) -> HttpResponse:
        parsed = urllib.parse.urlparse(url)
        if parsed.hostname == "registry.npmjs.org" and parsed.path == "/shared":
            entered.set()
            release.wait(timeout=2)
        with lock:
            calls[url] = calls.get(url, 0) + 1
        if parsed.hostname == "api.npmjs.org":
            return _jr(200, {"downloads": 1234})
        return _jr(200, {"time": {"created": "2020-01-01T00:00:00Z"}})

    c = RegistryClient(transport=tr, max_retries=0, now_fn=lambda: NOW)
    out: list[tuple[bool | None, int | None]] = []
    t1 = threading.Thread(
        target=lambda: out.append((c.check_npm("shared", True).exists, c.check_npm("shared", True).downloads))
    )
    t2 = threading.Thread(
        target=lambda: out.append((c.check_npm("shared", False).exists, c.check_npm("shared", False).downloads))
    )
    t1.start()
    assert entered.wait(timeout=2)
    t2.start()
    time.sleep(0.05)
    release.set()
    t1.join(timeout=3)
    t2.join(timeout=3)
    assert not t1.is_alive() and not t2.is_alive()
    assert sorted(out, key=lambda r: r[1] is None) == [(True, 1234), (True, None)]
    assert calls["https://registry.npmjs.org/shared"] == 1
    assert c.check_npm("shared", True).downloads == 1234

    redir = _SafeRedirect(
        resolver=lambda h, p, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))]
    )
    req = urllib.request.Request("https://api.github.com/repos/a/b", headers={"Authorization": "Bearer secret"})
    cross = redir.redirect_request(req, None, 302, "Found", {}, "https://other.example.test/x")
    assert cross is not None and "Authorization" not in cross.headers and "Authorization" not in cross.unredirected_hdrs
    same = redir.redirect_request(req, None, 302, "Found", {}, "https://api.github.com/repos/c/d")
    assert same is not None and same.get_header("Authorization") == "Bearer secret"
    rel = redir.redirect_request(req, None, 302, "Found", {}, "/repos/c/e")
    assert rel is not None and rel.full_url == "https://api.github.com/repos/c/e"
    assert rel.get_header("Authorization") == "Bearer secret"
    with pytest.raises(SSRFError):
        redir.redirect_request(req, None, 302, "Found", {}, f"{'ht' + 'tp'}://api.github.com/x")


def test_transient_dns_retries_and_pinned_https_connection() -> None:
    from unittest.mock import MagicMock, patch

    from registries import TransientDNSError, _default_transport, _PinnedHTTPSConnection

    attempts = 0

    def flaky_dns(host: str, port: int, *a: object, **k: object) -> list[tuple[object, ...]]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("temp dns failure")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    with pytest.raises(TransientDNSError):
        validate_https_url("https://dns.example.test/", resolver=flaky_dns)

    c = RegistryClient(
        transport=lambda u, h, t: _jr(200, {"releases": {}}),
        max_retries=1,
        resolver=flaky_dns,
        sleep_fn=lambda _d: None,
        jitter_fn=lambda: 0.0,
    )
    attempts = 0
    assert c.check_pypi("dns-retry").exists is True
    assert attempts == 2

    conn = _PinnedHTTPSConnection(
        "pin.example.test",
        443,
        resolver=lambda h, p, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))],
    )
    fake_sock = MagicMock()
    with (
        patch("registries.socket.create_connection", return_value=fake_sock) as cc,
        patch("registries.ssl.create_default_context") as sctx,
    ):
        conn.connect()
        cc.assert_called_once()
        assert cc.call_args[0][0] == ("93.184.216.34", 443)
        sctx.return_value.wrap_socket.assert_called_once_with(fake_sock, server_hostname="pin.example.test")

    with pytest.raises(SSRFError):
        _default_transport("https://127.0.0.1/x", {}, 1.0)


@pytest.mark.skipif(os.environ.get("SLOPGUARD_LIVE_SMOKE") != "1", reason="opt-in live smoke")
def test_live_smoke_pypi_known_package() -> None:
    assert RegistryClient(timeout=5.0, max_retries=0).check_pypi("requests").exists is True


def test_default_transport_uses_client_resolver() -> None:
    """A RegistryClient(resolver=custom) must validate/pin with `custom`, not system DNS."""
    from unittest.mock import patch

    seen: list[str] = []

    def custom(host: str, port: int, *a: object, **k: object) -> list[tuple[object, ...]]:
        seen.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    client = RegistryClient(resolver=custom, max_retries=0)
    with patch("registries.socket.getaddrinfo", side_effect=AssertionError("system DNS used")):
        with pytest.raises(SSRFError):
            client._tr("https://custom-only.example.test/x", {}, 1.0)
    assert seen == ["custom-only.example.test"]
