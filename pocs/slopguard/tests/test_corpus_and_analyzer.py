from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from analyzer import analyze
from models import Dependency, HttpResponse
from policy import default_policy, load_policy
from registries import RegistryClient, escape_go_module

NOW = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _jr(status: int, payload: object) -> HttpResponse:
    return HttpResponse(status, {}, json.dumps(payload).encode("utf-8"))


def test_seeded_corpus_55_entries_100pct_phantom_recall() -> None:
    deps: list[Dependency] = []
    expected: set[tuple[str, str]] = set()
    for eco, pref, fn, ver in [
        ("pip", "phantom-py-", "requirements.txt", "1.0"),
        ("npm", "phantom-js-", "package.json", "1.0"),
        ("cargo", "phantom-rs-", "Cargo.toml", "1.0"),
        ("go", "example.invalid/OrgCap/phantom-go-", "go.mod", "v1.0.0"),
        ("github_actions", "ghost-org/fake-action-", ".github/workflows/ci.yml", "v1"),
    ]:
        for i in range(10):
            name = f"{pref}{i}"
            src = "workflow" if eco == "github_actions" else "manifest"
            rk = "action" if eco == "github_actions" else None
            deps.append(Dependency(eco, name, ver, fn, i + 1, "", src, rk))
            expected.add((eco, name))
    deps.extend(
        [
            Dependency("pip", "est-py", "2.0", "requirements.txt", 20),
            Dependency("npm", "est-js", "3.0", "package.json", 20),
            Dependency("cargo", "est-rs", "1.5", "Cargo.toml", 20),
            Dependency("go", "github.com/Azure/est-go", "v1.2.0", "go.mod", 20),
            Dependency(
                "github_actions", "actions/checkout", "v4", ".github/workflows/ci.yml", 20, "", "workflow", "action"
            ),
        ]
    )
    esc = escape_go_module("github.com/Azure/est-go")
    routes = {
        "https://pypi.org/pypi/est-py/json": _jr(
            200, {"releases": {"1": [{"upload_time_iso_8601": "2018-01-01T00:00:00Z"}]}}
        ),
        "https://registry.npmjs.org/est-js": _jr(200, {"time": {"created": "2018-01-01T00:00:00Z"}}),
        "https://api.npmjs.org/downloads/point/last-week/est-js": _jr(200, {"downloads": 50000}),
        "https://crates.io/api/v1/crates/est-rs": _jr(
            200, {"crate": {"created_at": "2018-01-01T00:00:00Z", "recent_downloads": 90000}}
        ),
        f"https://proxy.golang.org/{esc}/@v/v1.2.0.info": _jr(200, {"Time": "2024-01-01T00:00:00Z"}),
        f"https://proxy.golang.org/{esc}/@v/list": HttpResponse(200, {}, b"v1.0.0\nv1.2.0\n"),
        f"https://proxy.golang.org/{esc}/@v/v1.0.0.info": _jr(200, {"Time": "2019-01-01T00:00:00Z"}),
        "https://api.github.com/repos/actions/checkout": _jr(200, {}),
        "https://api.github.com/repos/actions/checkout/commits/v4": _jr(200, {}),
        "https://api.github.com/repos/actions/checkout/contents/action.yml?ref=v4": _jr(200, {}),
    }
    report = analyze(
        deps,
        default_policy(),
        RegistryClient(
            transport=lambda u, h, t: routes.get(u, HttpResponse(404, {}, b"{}")), max_retries=0, now_fn=lambda: NOW
        ),
    )
    assert {(f.ecosystem, f.name) for f in report.findings if f.status == "block"} == expected
    assert report.hard_block_count == 50 and report.warning_count == 0 and report.exit_code == 2


def test_cross_registry_collision_variants_and_exclusions() -> None:
    queried: list[str] = []
    routes = {
        "https://pypi.org/pypi/cool-py/json": _jr(
            200, {"releases": {"1": [{"upload_time_iso_8601": "2026-10-01T00:00:00Z"}]}}
        ),
        "https://registry.npmjs.org/cool_py": _jr(200, {"time": {"created": "2020-01-01T00:00:00Z"}}),
        "https://pypi.org/pypi/requests/json": _jr(
            200, {"releases": {"1": [{"upload_time_iso_8601": "2026-10-01T00:00:00Z"}]}}
        ),
        "https://registry.npmjs.org/requests": _jr(200, {"time": {"created": "2018-01-01T00:00:00Z"}}),
        "https://registry.npmjs.org/@scope%2fpkg": _jr(200, {"time": {"created": "2020-01-01T00:00:00Z"}}),
        "https://api.npmjs.org/downloads/point/last-week/@scope%2fpkg": _jr(200, {"downloads": 5000}),
        "https://proxy.golang.org/example.test/team/pkg/@latest": _jr(200, {"Time": "2020-01-01T00:00:00Z"}),
        "https://proxy.golang.org/example.test/team/pkg/@v/list": HttpResponse(200, {}, b"v1.0.0\n"),
        "https://proxy.golang.org/example.test/team/pkg/@v/v1.0.0.info": _jr(200, {"Time": "2020-01-01T00:00:00Z"}),
    }

    def tr(url: str, h: dict[str, str], t: float) -> HttpResponse:
        queried.append(url)
        return routes.get(url, HttpResponse(404, {}, b"{}"))

    deps = [
        Dependency("pip", "cool_py", "1.0", "requirements.txt", 1),
        Dependency("pip", "requests", "2.32", "requirements.txt", 2),
        Dependency("npm", "@scope/pkg", "1.0", "package.json", 1),
        Dependency("go", "example.test/team/pkg", None, "go.mod", 1),
    ]
    r = analyze(deps, default_policy(), RegistryClient(transport=tr, max_retries=0, now_fn=lambda: NOW))
    assert "https://registry.npmjs.org/cool-py" in queried and "https://registry.npmjs.org/cool_py" in queried
    assert all("@scope" not in u or "npmjs.org" in u for u in queried)
    assert all("team/pkg" not in u or "proxy.golang.org" in u for u in queried)
    assert [(f.ecosystem, f.name, f.status) for f in r.findings if f.rule_id == "SG006"] == [("pip", "cool_py", "warn")]
    assert r.exit_code == 0


def test_blocklist_squat_internal_prefix_and_trusted_org(tmp_path: Path) -> None:
    calls: list[str] = []

    def tr(url: str, h: dict[str, str], t: float) -> HttpResponse:
        calls.append(url)
        return (
            _jr(200, {"time": {"created": "2020-01-01T00:00:00Z"}})
            if "react-codeshift" in url
            else HttpResponse(404, {}, b"{}")
        )

    cfg = tmp_path / ".slopguard.yml"
    cfg.write_text(
        "internal_prefixes:\n  npm: ['@secret/*']\n  pip: [corp-priv-]\ntrusted_orgs: [mytrust]\n", encoding="utf-8"
    )
    deps = [
        Dependency("npm", "@secret/billing", "1.0", "package.json", 1),
        Dependency("pip", "corp-priv-auth", "1.0", "requirements.txt", 1),
        Dependency("npm", "react-codeshift", "1.0", "package.json", 2),
        Dependency("github_actions", "mytrust/priv", "v1", ".github/workflows/ci.yml", 1, "", "workflow", "action"),
    ]
    r = analyze(deps, load_policy(cfg, tmp_path), RegistryClient(transport=tr, max_retries=0, now_fn=lambda: NOW))
    assert all("secret" not in u and "corp-priv" not in u for u in calls)
    assert [(f.name, f.status) for f in r.findings if f.rule_id == "SG003"] == [("react-codeshift", "block")]
    assert [(f.name, f.status) for f in r.findings if f.name == "mytrust/priv"] == [("mytrust/priv", "unverified")]
    assert r.exit_code == 2


def test_warnings_unverified_age_and_exit_precedence() -> None:
    routes = {
        "https://crates.io/api/v1/crates/new-rs": _jr(
            200, {"crate": {"created_at": "2026-12-20T00:00:00Z", "recent_downloads": 12}}
        ),
        "https://proxy.golang.org/example.test/p/@latest": _jr(200, {"Time": "2026-12-20T00:00:00Z"}),
        "https://proxy.golang.org/example.test/p/@v/list": HttpResponse(200, {}, b""),
    }
    deps = [
        Dependency("cargo", "new-rs", "0.1", "Cargo.toml", 1),
        Dependency("go", "example.test/p", None, "go.mod", 1),
        Dependency("install_url", "g/fake", None, "AGENTS.md", 5, "", "install_ref", "repo"),
        Dependency("install_url", "g-npx", None, "AGENTS.md", 6, "", "install_ref", "npx"),
        Dependency("install_url", "g-uvx", None, "AGENTS.md", 7, "", "install_ref", "uvx"),
    ]
    r = analyze(
        deps,
        default_policy(),
        RegistryClient(
            transport=lambda u, h, t: routes.get(u, HttpResponse(404, {}, b"{}")), max_retries=0, now_fn=lambda: NOW
        ),
        fail_on_registry_error=True,
    )
    rules = {(f.rule_id, f.name, f.status) for f in r.findings}
    assert {
        ("SG004", "new-rs", "warn"),
        ("SG005", "new-rs", "warn"),
        ("SG004", "example.test/p", "unverified"),
        ("SG007", "g/fake", "warn"),
        ("SG007", "g-npx", "warn"),
        ("SG007", "g-uvx", "warn"),
    } <= rules
    assert r.exit_code == 0

    cl = RegistryClient(
        transport=lambda u, h, t: HttpResponse(503, {}, b"") if "outage" in u else HttpResponse(404, {}, b"{}"),
        max_retries=0,
        now_fn=lambda: NOW,
    )
    out = [Dependency("pip", "outage", "1.0", "requirements.txt", 1)]
    assert analyze(out, default_policy(), cl, fail_on_registry_error=False).exit_code == 0
    assert analyze(out, default_policy(), cl, fail_on_registry_error=True).exit_code == 3
    both = out + [Dependency("pip", "missing", "1.0", "requirements.txt", 2)]
    rb = analyze(both, default_policy(), cl, fail_on_registry_error=True)
    assert rb.exit_code == 2 and rb.hard_block_count == 1 and rb.unverified_count == 1
