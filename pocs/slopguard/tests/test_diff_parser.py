from __future__ import annotations

from pathlib import Path

from diff_parser import extract_from_diff, extract_from_directory, parse_unified_diff


def test_parse_unified_diff_added_only() -> None:
    diff = (
        "diff --git a/requirements.txt b/requirements.txt\n+++ b/requirements.txt\n@@ -1,3 +1,4 @@\n"
        " requests==2.32.0\n-old==1.0\n+phantom-py==0.1\n+pytest>=8.0\n"
        "diff --git a/del.txt b/del.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone==1.0\n"
    )
    assert [(a.path, a.line, a.content) for a in parse_unified_diff(diff)] == [
        ("requirements.txt", 2, "phantom-py==0.1"),
        ("requirements.txt", 3, "pytest>=8.0"),
    ]


def test_extract_pip_npm_cargo_go() -> None:
    pyproject = (
        '[project]\nname = "d"\ndependencies = [\n  "fake-ai-sdk==0.0.1",\n]\n'
        '[project.urls]\nHomepage = "https://example.test/x"\n'
        '[project.optional-dependencies]\ndev = [\n  "ruff==0.16.5",\n]\n'
        '[tool.poetry.dependencies]\npython = "^3.11"\nghost-poetry = "^1.0"\n'
    )
    pkg = '{\n  "dependencies": {\n    "react-codeshift": "^1",\n    "@myorg/ui": "^2"\n  },\n  "scripts": {\n    "test": "vitest"\n  }\n}\n'
    lock = '{\n  "packages": {\n    "": {},\n    "node_modules/lodash": {},\n    "node_modules/a/node_modules/@scope/n": {}\n  }\n}\n'
    cargo_t = (
        '[dependencies]\nserde = { version = "1.0" }\nloc = { path = "../l" }\n[dev-dependencies]\nfake-rs = "0.2"\n'
    )
    cargo_l = '[[package]]\nname = "ws-local"\n[[package]]\nname = "tokio"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n'
    files = {
        "pyproject.toml": pyproject,
        "package.json": pkg,
        "package-lock.json": lock,
        "Cargo.toml": cargo_t,
        "Cargo.lock": cargo_l,
    }
    diff = (
        "diff --git a/requirements-dev.txt b/requirements-dev.txt\n+++ b/requirements-dev.txt\n@@ -1,0 +1,3 @@\n"
        "+--index-url https://example.test/s\n+-r base.txt\n+my-lib[extra]>=1.2 # note\n"
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n"
        '@@ -1,0 +4,1 @@\n+  "fake-ai-sdk==0.0.1",\n@@ -1,0 +6,1 @@\n+Homepage = "https://example.test/x"\n'
        '@@ -1,0 +9,1 @@\n+  "ruff==0.16.5",\n@@ -1,0 +13,1 @@\n+ghost-poetry = "^1.0"\n'
        "diff --git a/package.json b/package.json\n+++ b/package.json\n"
        '@@ -1,0 +3,2 @@\n+    "react-codeshift": "^1",\n+    "@myorg/ui": "^2"\n@@ -1,0 +7,1 @@\n+    "test": "vitest"\n'
        "diff --git a/package-lock.json b/package-lock.json\n+++ b/package-lock.json\n"
        '@@ -1,0 +4,2 @@\n+    "node_modules/lodash": {},\n+    "node_modules/a/node_modules/@scope/n": {}\n'
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n"
        '@@ -1,0 +2,2 @@\n+serde = { version = "1.0" }\n+loc = { path = "../l" }\n@@ -1,0 +5,1 @@\n+fake-rs = "0.2"\n'
        'diff --git a/Cargo.lock b/Cargo.lock\n+++ b/Cargo.lock\n@@ -1,0 +2,1 @@\n+name = "ws-local"\n@@ -1,0 +4,1 @@\n+name = "tokio"\n'
        "diff --git a/go.mod b/go.mod\n+++ b/go.mod\n@@ -1,0 +1,4 @@\n+require (\n"
        "+    github.com/Azure/azure-sdk-for-go v68.0.0 // indirect\n+)\n+require example.invalid/fake/mod v0.1.0\n"
    )
    got = {(d.ecosystem, d.file, d.name) for d in extract_from_diff(diff, file_reader=files.get)}
    for expected in [
        ("pip", "requirements-dev.txt", "my-lib"),
        ("pip", "pyproject.toml", "fake-ai-sdk"),
        ("pip", "pyproject.toml", "ruff"),
        ("pip", "pyproject.toml", "ghost-poetry"),
        ("npm", "package.json", "react-codeshift"),
        ("npm", "package.json", "@myorg/ui"),
        ("npm", "package-lock.json", "lodash"),
        ("npm", "package-lock.json", "@scope/n"),
        ("cargo", "Cargo.toml", "serde"),
        ("cargo", "Cargo.toml", "fake-rs"),
        ("cargo", "Cargo.lock", "tokio"),
        ("go", "go.mod", "github.com/Azure/azure-sdk-for-go"),
        ("go", "go.mod", "example.invalid/fake/mod"),
    ]:
        assert expected in got
    assert ("npm", "package.json", "test") not in got
    assert ("cargo", "Cargo.toml", "loc") not in got
    assert ("cargo", "Cargo.lock", "ws-local") not in got
    assert all("example.test" not in n for _, _, n in got)


def test_extract_actions_and_hallusquatting() -> None:
    diff = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n@@ -1,0 +1,5 @@\n"
        "+  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7\n"
        "+  - uses: acme/sub/path/to@v2\n+  uses: acme/rw/.github/workflows/l.yml@main\n"
        "+  - uses: ./local\n+  - uses: docker://alpine:3.20\n"
        "diff --git a/action.yml b/action.yml\n+++ b/action.yml\n@@ -1,0 +1,1 @@\n+  uses: 'evil/ghost@v1'\n"
        "diff --git a/AGENTS.md b/AGENTS.md\n+++ b/AGENTS.md\n@@ -1,0 +1,9 @@\n"
        "+`git clone https://github.com/g/fake-tool.git`\n+`gh repo clone g/helper`\n"
        "+`npx -y ghost-cli@latest`\n+`uvx phantom-run`\n"
        "+Install skill from https://github.com/g/fake-skill\n"
        "+`git clone https://example.com/a/b.git`\n+`git clone https://github.com/<o>/<r>.git`\n"
        "+`git clone https://github.com/your-org/your-repo.git`\n+`uvx --help`\n"
    )
    deps = extract_from_diff(diff)
    gha = {(d.name, d.version, d.subpath, d.ref_kind) for d in deps if d.ecosystem == "github_actions"}
    assert gha == {
        ("actions/checkout", "3d3c42e5aac5ba805825da76410c181273ba90b1", None, "action"),
        ("acme/sub", "v2", "path/to", "action"),
        ("acme/rw", "main", ".github/workflows/l.yml", "reusable_workflow"),
        ("evil/ghost", "v1", None, "action"),
    }
    refs = {(d.ref_kind, d.name) for d in deps if d.ecosystem == "install_url"}
    assert refs == {
        ("repo", "g/fake-tool"),
        ("repo", "g/helper"),
        ("npx", "ghost-cli"),
        ("uvx", "phantom-run"),
        ("skill", "g/fake-skill"),
    }


def test_extract_from_directory_full_and_non_utf8(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("requests==2.32.0\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"dependencies": {"zod": "^3.23.0"}}\n', encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text('[dependencies]\nserde = "1.0"\n', encoding="utf-8")
    (tmp_path / "go.mod").write_text("module example.test/app\nrequire golang.org/x/sync v0.8.0\n", encoding="utf-8")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("- uses: actions/checkout@v4\n", encoding="utf-8")
    (tmp_path / "SKILL.md").write_text("Run `npx fake-skill-pkg`\n", encoding="utf-8")
    (tmp_path / "requirements-bin.txt").write_bytes(b"\xff\xfe\x00requests==2.32.0\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "package.json").write_text('{"dependencies": {"ignored": "1"}}\n', encoding="utf-8")
    ecos = {(d.ecosystem, d.name) for d in extract_from_directory(tmp_path)}
    assert {
        ("pip", "requests"),
        ("npm", "zod"),
        ("cargo", "serde"),
        ("go", "golang.org/x/sync"),
        ("github_actions", "actions/checkout"),
        ("install_url", "fake-skill-pkg"),
    } <= ecos
    assert ("npm", "ignored") not in ecos


def test_hunk_counts_no_newline_tab_ts_and_plus_body() -> None:
    diff = (
        "diff --git a/requirements.txt b/requirements.txt\n"
        "+++ b/requirements.txt\t2026-12-26 12:00:00 +0000\n"
        "@@ -1,1 +1,2 @@\n"
        "-old==1.0\n"
        "\\ No newline at end of file\n"
        "++++ not-a-header\n"
        "+real-py==2.0\n"
    )
    added = parse_unified_diff(diff)
    assert [(a.path, a.line, a.content) for a in added] == [
        ("requirements.txt", 1, "+++ not-a-header"),
        ("requirements.txt", 2, "real-py==2.0"),
    ]


def test_extract_from_diff_ignores_mismatched_context_and_edge_manifests() -> None:
    # Mismatched file_reader content must fall back to diff-only context.
    stale_pkg = '{\n  "scripts": {\n    "ghost-dep": "^1.0.0"\n  }\n}\n'
    pkg_diff = (
        'diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +3,1 @@\n+    "real-dep": "^1.0.0"\n'
    )
    assert ("npm", "real-dep") in {
        (d.ecosystem, d.name) for d in extract_from_diff(pkg_diff, file_reader=lambda _p: stale_pkg)
    }

    # Inline arrays, npm aliases, workspace/file/vcs skips, Cargo package rename & section tables, go.mod blocks, PEP 508 URLs.
    diff = (
        "diff --git a/requirements.txt b/requirements.txt\n+++ b/requirements.txt\n@@ -1,0 +1,5 @@\n"
        "+pkg@https://example.test/p.whl\n+svn+https://example.test/s\n+hg+https://example.test/h\n+bzr+https://example.test/b\n+/abs/local/pkg\n"
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,4 @@\n"
        '+dependencies = ["alpha>=1", "beta>=2"]\n'
        '+name = "my-proj"\n'
        "+[tool.poetry.dev-dependencies]\n"
        '+dev-ghost = "^1.0"\n'
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,5 @@\n"
        '+    "alias-a": "npm:real-alias@^1.0.0",\n'
        '+    "ws-pkg": "workspace:*",\n'
        '+    "f-pkg": "file:../f",\n'
        '+    "gh-pkg": "github:org/repo",\n'
        '+    "ln-pkg": "link:../l"\n'
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,6 @@\n"
        '+renamed = { package = "actual-crate", version = "1.0" }\n'
        "+ws_dep = { workspace = true }\n"
        "+[dependencies.sub-crate]\n"
        '+version = "0.5"\n'
        "+[dependencies.local-sub]\n"
        '+path = "../local"\n'
        "diff --git a/go.mod b/go.mod\n+++ b/go.mod\n@@ -1,0 +1,7 @@\n"
        "+exclude (\n"
        "+    example.invalid/excl v0.1.0\n"
        "+)\n"
        "+replace (\n"
        "+    example.invalid/a v1.0.0 => example.invalid/b v1.0.1\n"
        "+)\n"
        "+require example.invalid/real-go v1.0.0\n"
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n@@ -1,0 +1,2 @@\n"
        "+  - uses: acme/repo/.github/workflows/not-yaml.txt@v1\n"
        "+  - uses: acme/repo/.github/workflows/ok.yaml@v1\n"
        "diff --git a/AGENTS.md b/AGENTS.md\n+++ b/AGENTS.md\n@@ -1,0 +1,6 @@\n"
        "+npx --package=pkg-eq run\n"
        "+npx -p pkg-flag cmd\n"
        "+npx ./local-bin\n"
        "+uvx --python 3.12 --from real-uvx[extra] cli\n"
        "+uvx --from=eq-uvx[foo] run\n"
        "+npx a; npx b\n"
    )
    deps = extract_from_diff(diff)
    got = {(d.ecosystem, d.name) for d in deps}
    assert ("pip", "alpha") in got and ("pip", "beta") in got and ("pip", "dev-ghost") in got
    assert ("pip", "my-proj") not in got and ("pip", "pkg") not in got
    assert ("npm", "real-alias") in got
    assert not ({"ws-pkg", "f-pkg", "gh-pkg", "ln-pkg"} & {n for e, n in got if e == "npm"})
    assert ("cargo", "actual-crate") in got and ("cargo", "sub-crate") in got
    assert ("cargo", "ws_dep") not in got and ("cargo", "local-sub") not in got
    assert ("go", "example.invalid/real-go") in got
    assert ("go", "example.invalid/excl") not in got and ("go", "example.invalid/a") not in got
    gha = {(d.name, d.subpath, d.ref_kind) for d in deps if d.ecosystem == "github_actions"}
    assert ("acme/repo", ".github/workflows/not-yaml.txt", "action") in gha
    assert ("acme/repo", ".github/workflows/ok.yaml", "reusable_workflow") in gha
    inst = {d.name for d in deps if d.ecosystem == "install_url"}
    assert {"pkg-eq", "pkg-flag", "real-uvx", "eq-uvx", "a", "b"} <= inst
    assert "./local-bin" not in inst and "3.12" not in inst


def test_extract_from_directory_skips_symlinks(tmp_path: Path) -> None:
    ext = tmp_path / "ext"
    ext.mkdir()
    (ext / "requirements.txt").write_text("leak-py==1.0\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").symlink_to(ext / "requirements.txt")
    assert extract_from_directory(repo) == []


def test_gomod_bare_require_uvx_with_and_pkgjson_allman_braces() -> None:
    diff = (
        "diff --git a/go.mod b/go.mod\n+++ b/go.mod\n@@ -5,0 +6,3 @@\n"
        "+\texample.invalid/added/mod v1.2.3\n"
        '+\t"example.invalid/quoted/mod" v0.4.0\n'
        "+\tgo 1.23\n"
        "diff --git a/AGENTS.md b/AGENTS.md\n+++ b/AGENTS.md\n@@ -1,0 +1,3 @@\n"
        "+uvx --with requests phantom-uv-tool\n"
        "+uvx --with=helper-x --from real-from[extra]>=1.0 cli-cmd\n"
        "+uvx ruff==0.9.0 check\n"
    )
    deps = extract_from_diff(diff)
    go_names = {(d.name, d.version) for d in deps if d.ecosystem == "go"}
    assert go_names == {("example.invalid/added/mod", "v1.2.3"), ("example.invalid/quoted/mod", "v0.4.0")}
    uvx_names = {d.name for d in deps if d.ecosystem == "install_url" and d.ref_kind == "uvx"}
    assert uvx_names == {"requests", "phantom-uv-tool", "helper-x", "real-from", "ruff"}

    allman_pkg = '{\n  "dependencies"\n  :\n  {\n    "allman-dep": "^1.0.0"\n  }\n}\n'
    pkg_diff = (
        'diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +5,1 @@\n+    "allman-dep": "^1.0.0"\n'
    )
    pkg_deps = extract_from_diff(pkg_diff, file_reader=lambda _p: allman_pkg)
    assert [(d.ecosystem, d.name) for d in pkg_deps] == [("npm", "allman-dep")]


def test_pkgjson_alias_with_ctx_scripts_guard_and_pyproject_scalars() -> None:
    pkg_text = (
        "{\n"
        '  "dependencies": {\n'
        '    "alias-a": "npm:real-alias@^1.0.0"\n'
        "  },\n"
        '  "devDependencies": {\n'
        '    "eslint": "^9.0.0"\n'
        "  },\n"
        '  "scripts": {\n'
        '    "eslint": "eslint ."\n'
        "  }\n"
        "}\n"
    )
    pkg_diff = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n"
        '@@ -1,0 +3,1 @@\n+    "alias-a": "npm:real-alias@^1.0.0"\n'
        '@@ -1,0 +9,1 @@\n+    "eslint": "eslint ."\n'
    )
    pkg_got = [(d.ecosystem, d.name) for d in extract_from_diff(pkg_diff, file_reader=lambda _p: pkg_text)]
    assert pkg_got == [("npm", "real-alias")]

    py_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,5 @@\n"
        "+dependencies = [\n"
        "+disallow_untyped_defs = true\n"
        "+line-length = 120\n"
        '+dependencies = ["gamma>=1"] # inline comment\n'
        "+my-extra = [\n"
    )
    py_got = [(d.ecosystem, d.name) for d in extract_from_diff(py_diff)]
    assert py_got == [("pip", "gamma")]


def test_pkgjson_no_context_section_tracking_dist_tags() -> None:
    diff = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,8 @@\n"
        '+  "dependencies": {\n'
        '+    "foo-dist": "latest",\n'
        '+    "bar-next": "next"\n'
        "+  },\n"
        '+  "scripts": {\n'
        '+    "build": "latest"\n'
        "+  }\n"
    )
    got = [(d.ecosystem, d.name, d.version) for d in extract_from_diff(diff)]
    assert got == [("npm", "foo-dist", "latest"), ("npm", "bar-next", "next")]


def test_lockfile_workspaces_aliases_cargo_git_and_multiline_pyproject() -> None:
    lock_text = (
        "{\n"
        '  "packages": {\n'
        '    "": {},\n'
        '    "node_modules/my-ws": {\n'
        '      "resolved": "packages/my-ws",\n'
        '      "link": true\n'
        "    },\n"
        '    "node_modules/local-dir": {\n'
        '      "resolved": "file:../local-dir"\n'
        "    },\n"
        '    "node_modules/alias-pkg": {\n'
        '      "name": "real-npm-pkg",\n'
        '      "resolved": "https://registry.npmjs.org/real-npm-pkg/-/real-npm-pkg-1.0.0.tgz"\n'
        "    },\n"
        '    "node_modules/normal-pkg": {\n'
        '      "version": "1.0.0"\n'
        "    }\n"
        "  }\n"
        "}\n"
    )
    lock_diff = (
        "diff --git a/package-lock.json b/package-lock.json\n+++ b/package-lock.json\n"
        '@@ -1,0 +4,1 @@\n+    "node_modules/my-ws": {\n'
        '@@ -1,0 +8,1 @@\n+    "node_modules/local-dir": {\n'
        '@@ -1,0 +11,1 @@\n+    "node_modules/alias-pkg": {\n'
        '@@ -1,0 +15,1 @@\n+    "node_modules/normal-pkg": {\n'
    )
    ctx_got = [(d.ecosystem, d.name) for d in extract_from_diff(lock_diff, file_reader=lambda _p: lock_text)]
    assert ctx_got == [("npm", "real-npm-pkg"), ("npm", "normal-pkg")]

    # No-context diff-only hunk for package-lock.json
    diff_only = (
        "diff --git a/package-lock.json b/package-lock.json\n+++ b/package-lock.json\n@@ -1,0 +1,12 @@\n"
        '+    "node_modules/ws-only": {\n'
        '+      "resolved": "packages/ws-only",\n'
        '+      "link": true\n'
        "+    },\n"
        '+    "node_modules/alias-only": {\n'
        '+      "name": "real-only",\n'
        '+      "resolved": "https://registry.npmjs.org/real-only/-/real-only-1.0.0.tgz"\n'
        "+    },\n"
        '+    "node_modules/plain-only": {\n'
        '+      "version": "2.0.0"\n'
        "+    }\n"
    )
    no_ctx_got = [(d.ecosystem, d.name) for d in extract_from_diff(diff_only)]
    assert no_ctx_got == [("npm", "real-only"), ("npm", "plain-only")]

    # Cargo.lock must skip git+ sources (only registry+ sources).
    cargo_l = (
        '[[package]]\nname = "git-crate"\nsource = "git+https://github.com/org/repo#abc"\n'
        '[[package]]\nname = "reg-crate"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n'
    )
    cargo_diff = (
        "diff --git a/Cargo.lock b/Cargo.lock\n+++ b/Cargo.lock\n"
        '@@ -1,0 +2,1 @@\n+name = "git-crate"\n'
        '@@ -1,0 +5,1 @@\n+name = "reg-crate"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(cargo_diff, file_reader=lambda _p: cargo_l)] == [
        ("cargo", "reg-crate")
    ]

    # Multiple deps on one line inside a multi-line pyproject.toml array.
    py_multi = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,2 @@\n"
        '+  "requests>=2.31", "ghost-py-two", # trailing comment\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(py_multi)] == [
        ("pip", "requests"),
        ("pip", "ghost-py-two"),
    ]


def test_cycle2_toml_comments_pep508_quotes_ctl_chars_multi_json_meta_and_cargo_lock() -> None:
    # Major #1: TOML section headers with trailing # comments (context mode for Cargo.toml & pyproject.toml).
    cargo_txt = '[dependencies] # runtime\nghost-crate = "0.1.0"\n'
    cargo_diff = 'diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +2,1 @@\n+ghost-crate = "0.1.0"\n'
    assert [(d.ecosystem, d.name) for d in extract_from_diff(cargo_diff, file_reader=lambda _p: cargo_txt)] == [
        ("cargo", "ghost-crate")
    ]
    py_txt = '[project.optional-dependencies] # test\ndev = [\n  "ghost-opt>=1.0",\n]\n'
    py_diff = (
        'diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +3,1 @@\n+  "ghost-opt>=1.0",\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(py_diff, file_reader=lambda _p: py_txt)] == [
        ("pip", "ghost-opt")
    ]

    # Major #2: nested quotes inside PEP 508 markers must not drop subsequent items.
    marker_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,2 @@\n"
        '+dependencies = ["tomli>=2; python_version < \'3.11\'", "ghost-after-marker"]\n'
        '+  "tomli>=2; python_version < \'3.11\'", "ghost-multiline",\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(marker_diff)] == [
        ("pip", "tomli"),
        ("pip", "ghost-after-marker"),
        ("pip", "tomli"),
        ("pip", "ghost-multiline"),
    ]

    # Minor #1: control chars (\x0c, \x0b, \u2028, lone \r) must not split unified diff lines.
    ctl_diff = (
        "diff --git a/requirements.txt b/requirements.txt\n+++ b/requirements.txt\n@@ -1,0 +1,2 @@\n"
        "+safe-pkg==1.0 # \x0c\x0b\u2028\rnot-a-new-line\n"
        "+ghost-after-ctl==1.0\n"
    )
    assert [d.name for d in extract_from_diff(ctl_diff)] == ["safe-pkg", "ghost-after-ctl"]

    # Minor #2: multiple "k": "v" pairs on one package.json line.
    multi_pkg_diff = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,1 @@\n"
        '+    "good-npm": "^1.0.0", "ghost-npm": "^2.0.0"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(multi_pkg_diff)] == [
        ("npm", "good-npm"),
        ("npm", "ghost-npm"),
    ]

    # Minor #6: diff-only metadata guards for Cargo.toml and package.json.
    meta_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,2 @@\n"
        '+edition = "2021"\n'
        '+license = "MIT"\n'
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,2 @@\n"
        '+  "version": "1.2.3",\n'
        '+  "license": "MIT"\n'
    )
    assert extract_from_diff(meta_diff) == []

    # Minor #7: Cargo.lock duplicate crate name across registry+ and git+ blocks.
    dup_lock = (
        "[[package]]\n"
        'name = "dup-crate"\n'
        'version = "1.0.0"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\n'
        "[[package]]\n"
        'name = "dup-crate"\n'
        'version = "2.0.0"\n'
        'source = "git+https://github.com/org/dup-crate#abc"\n'
    )
    dup_diff = (
        "diff --git a/Cargo.lock b/Cargo.lock\n+++ b/Cargo.lock\n"
        '@@ -1,0 +2,1 @@\n+name = "dup-crate"\n'
        '@@ -1,0 +6,1 @@\n+name = "dup-crate"\n'
    )
    dup_got = [(d.name, d.line) for d in extract_from_diff(dup_diff, file_reader=lambda _p: dup_lock)]
    assert dup_got == [("dup-crate", 2)]

    # Diff-only Cargo.lock duplicate blocks.
    dup_diff_only = (
        "diff --git a/Cargo.lock b/Cargo.lock\n+++ b/Cargo.lock\n@@ -1,0 +1,8 @@\n"
        "+[[package]]\n"
        '+name = "dup-only"\n'
        '+source = "registry+https://github.com/rust-lang/crates.io-index"\n'
        "+[[package]]\n"
        '+name = "dup-only"\n'
        '+source = "git+https://github.com/org/dup-only#abc"\n'
    )
    assert [(d.name, d.line) for d in extract_from_diff(dup_diff_only)] == [("dup-only", 2)]


def test_codeant_pyproject_meta_arrays_and_pkgjson_closing_line() -> None:
    # PRRT_kwDOTWRdAs7JOxIN: keywords/classifiers arrays must not emit pip deps with or without [project] ctx.
    kw_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +2,1 @@\n"
        '+keywords = ["cli", "security"]\n'
    )
    assert extract_from_diff(kw_diff) == []
    kw_file = '[project]\nkeywords = ["cli", "security"]\n'
    assert extract_from_diff(kw_diff, file_reader=lambda _p: kw_file) == []

    # PRRT_kwDOTWRdAs7JOxIU: closing line carrying final pair and single-line inline object in no-context diff.
    pkg_diff = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,3 @@\n"
        '+  "dependencies": {\n'
        '+    "lodash": "^4.17.21" }\n'
        '+  "devDependencies": {"vitest": "^2.0.0"}\n'
    )
    got = [(d.ecosystem, d.name, d.version) for d in extract_from_diff(pkg_diff)]
    assert got == [("npm", "lodash", "^4.17.21"), ("npm", "vitest", "^2.0.0")]


def test_cycle3_comments_bom_parse_failure_lf_build_system_and_spellings(tmp_path: Path) -> None:
    # Major #2: trailing # comments must not trigger path/git/workspace skips (all 3 forms in context mode).
    c_kv_file = '[dependencies]\nghost-crate = "1.0" # path = "../ghost"\n'
    c_kv_diff = 'diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +2,1 @@\n+ghost-crate = "1.0" # path = "../ghost"\n'
    assert [(d.ecosystem, d.name) for d in extract_from_diff(c_kv_diff, file_reader=lambda _p: c_kv_file)] == [
        ("cargo", "ghost-crate")
    ]

    p_kv_file = '[tool.poetry.dependencies]\npython = "^3.11"\nghost-py = "^1.0" # git = "https://github.com/o/r"\n'
    p_kv_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +3,1 @@\n"
        '+ghost-py = "^1.0" # git = "https://github.com/o/r"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(p_kv_diff, file_reader=lambda _p: p_kv_file)] == [
        ("pip", "ghost-py")
    ]

    c_sub_file = '[dependencies.ghost-sub]\nversion = "0.1"\n# path = "../ghost"\n'
    c_sub_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,3 @@\n"
        "+[dependencies.ghost-sub]\n"
        '+version = "0.1"\n'
        '+# path = "../ghost"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(c_sub_diff, file_reader=lambda _p: c_sub_file)] == [
        ("cargo", "ghost-sub")
    ]

    # Major #3: UTF-8 BOM and malformed manifest parse failure must not drop dependencies.
    bom_pkg = '\ufeff{\n  "dependencies": {\n    "bom-dep": "^1.0.0"\n  }\n}\n'
    bom_diff = (
        'diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +3,1 @@\n+    "bom-dep": "^1.0.0"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(bom_diff, file_reader=lambda _p: bom_pkg)] == [
        ("npm", "bom-dep")
    ]
    bom_dir = tmp_path / "bom_repo"
    bom_dir.mkdir()
    (bom_dir / "package.json").write_text(bom_pkg, encoding="utf-8")
    assert {(d.ecosystem, d.name) for d in extract_from_directory(bom_dir)} == {("npm", "bom-dep")}

    bad_pkg = '{\n  "dependencies": {\n    "surviving-npm": "^1.0.0",\n  }\n'
    bad_pkg_diff = 'diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +3,1 @@\n+    "surviving-npm": "^1.0.0",\n'
    assert [(d.ecosystem, d.name) for d in extract_from_diff(bad_pkg_diff, file_reader=lambda _p: bad_pkg)] == [
        ("npm", "surviving-npm")
    ]

    bad_py = '<<<<<<< HEAD\n[project]\ndependencies = [\n  "surviving-py>=1.0",\n]\n'
    bad_py_diff = (
        'diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +4,1 @@\n+  "surviving-py>=1.0",\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(bad_py_diff, file_reader=lambda _p: bad_py)] == [
        ("pip", "surviving-py")
    ]

    bad_cargo = '<<<<<<< HEAD\n[dependencies]\nsurviving-rs = "1.0"\n'
    bad_cargo_diff = 'diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +3,1 @@\n+surviving-rs = "1.0"\n'
    assert [(d.ecosystem, d.name) for d in extract_from_diff(bad_cargo_diff, file_reader=lambda _p: bad_cargo)] == [
        ("cargo", "surviving-rs")
    ]

    # Major #4: U+2028 / U+0085 inside comments or JSON strings must not shift section maps.
    py_ls = '# comment \u2028\u0085 here\n[project]\ndependencies = [\n  "ls-py>=1.0",\n]\n'
    py_ls_diff = (
        'diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +4,1 @@\n+  "ls-py>=1.0",\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(py_ls_diff, file_reader=lambda _p: py_ls)] == [
        ("pip", "ls-py")
    ]

    pkg_ls = '{\n  "description": "a\u2028b\u0085c",\n  "dependencies": {\n    "ls-npm": "^1.0.0"\n  }\n}\n'
    pkg_ls_diff = (
        'diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +4,1 @@\n+    "ls-npm": "^1.0.0"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(pkg_ls_diff, file_reader=lambda _p: pkg_ls)] == [
        ("npm", "ls-npm")
    ]
    ls_dir = tmp_path / "ls_repo"
    ls_dir.mkdir()
    (ls_dir / "package.json").write_text(pkg_ls, encoding="utf-8")
    assert {(d.ecosystem, d.name) for d in extract_from_directory(ls_dir)} == {("npm", "ls-npm")}

    go_ls = "module example.test/app\n// \u2028\u0085\nrequire (\n  example.invalid/ls-go v1.0.0\n)\n"
    go_ls_diff = "diff --git a/go.mod b/go.mod\n+++ b/go.mod\n@@ -1,0 +4,1 @@\n+  example.invalid/ls-go v1.0.0\n"
    assert [(d.ecosystem, d.name) for d in extract_from_diff(go_ls_diff, file_reader=lambda _p: go_ls)] == [
        ("go", "example.invalid/ls-go")
    ]

    # Minor #4: [build-system] requires in context mode.
    bs_file = '[build-system]\nrequires = [\n  "phantom-build>=1.0",\n]\nbuild-backend = "hatchling.build"\n'
    bs_diff = 'diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +3,1 @@\n+  "phantom-build>=1.0",\n'
    assert [(d.ecosystem, d.name) for d in extract_from_diff(bs_diff, file_reader=lambda _p: bs_file)] == [
        ("pip", "phantom-build")
    ]

    # Minor #5: quoted/dotted Cargo keys, JSON unicode escapes, flow-style workflow steps.
    sp_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,6 @@\n"
        "+[dependencies]\n"
        '+"quoted-crate" = "1.0"\n'
        '+dotted-crate.version = "1.0"\n'
        '+local-dotted.path = "../local"\n'
        '+[dependencies."sub-quoted"]\n'
        '+version = "0.2"\n'
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,3 @@\n"
        '+  "dependencies": {\n'
        '+    "\\u0067host-esc": "^1.0.0"\n'
        "+  }\n"
        "diff --git a/.github/workflows/flow.yml b/.github/workflows/flow.yml\n+++ b/.github/workflows/flow.yml\n@@ -1,0 +1,2 @@\n"
        "+  - {name: run, uses: acme/flow-act@v1}\n"
        "+  - {uses: acme/flow2@v2}\n"
    )
    sp_got = {(d.ecosystem, d.name) for d in extract_from_diff(sp_diff)}
    assert {
        ("cargo", "quoted-crate"),
        ("cargo", "dotted-crate"),
        ("cargo", "sub-quoted"),
        ("npm", "ghost-esc"),
        ("github_actions", "acme/flow-act"),
        ("github_actions", "acme/flow2"),
    } <= sp_got
    assert ("cargo", "local-dotted") not in sp_got


def test_ordinary_pkgjson_poetry_and_cargo_multiline_and_target_syntax() -> None:
    # 1. package.json unbalanced '{' inside string literal must not corrupt brace depth (context + diff-only).
    pkg_brace = (
        "{\n"
        '  "scripts": {\n'
        '    "check": "awk \'{print $1"\n'
        "  },\n"
        '  "dependencies": {\n'
        '    "after-brace": "^1.0.0"\n'
        "  }\n"
        "}\n"
    )
    pkg_brace_diff = (
        'diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +6,1 @@\n+    "after-brace": "^1.0.0"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(pkg_brace_diff, file_reader=lambda _p: pkg_brace)] == [
        ("npm", "after-brace")
    ]
    pkg_brace_no_ctx = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,7 @@\n"
        '+  "scripts": {\n'
        '+    "check": "echo \'{\'"\n'
        "+  },\n"
        '+  "dependencies": {\n'
        '+    "after-brace-noctx": "^1.0.0"\n'
        "+  }\n"
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(pkg_brace_no_ctx)] == [("npm", "after-brace-noctx")]

    # 2. package.json Prettier two-line wrapped entry.
    pkg_wrap = '{\n  "dependencies": {\n    "very-long-wrapped-pkg":\n      "^2.3.4"\n  }\n}\n'
    pkg_wrap_diff = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +3,2 @@\n"
        '+    "very-long-wrapped-pkg":\n'
        '+      "^2.3.4"\n'
    )
    assert [
        (d.ecosystem, d.name, d.version) for d in extract_from_diff(pkg_wrap_diff, file_reader=lambda _p: pkg_wrap)
    ] == [("npm", "very-long-wrapped-pkg", "^2.3.4")]
    pkg_wrap_no_ctx = (
        "diff --git a/package.json b/package.json\n+++ b/package.json\n@@ -1,0 +1,4 @@\n"
        '+  "dependencies": {\n'
        '+    "wrapped-noctx":\n'
        '+      "^1.0.0"\n'
        "+  }\n"
    )
    assert [(d.ecosystem, d.name, d.version) for d in extract_from_diff(pkg_wrap_no_ctx)] == [
        ("npm", "wrapped-noctx", "^1.0.0")
    ]

    # 3. Poetry dependency subtables (context + diff-only) and path/git skips.
    poetry_sub = (
        "[tool.poetry.dependencies.ghost-p-sub]\n"
        'version = "^1.0"\n'
        "[tool.poetry.dev-dependencies.ghost-p-dev]\n"
        'version = "^2.0"\n'
        "[tool.poetry.group.lint.dependencies.ghost-p-grp]\n"
        'version = "^3.0"\n'
        "[tool.poetry.dependencies.local-p-sub]\n"
        'path = "../local"\n'
    )
    poetry_sub_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,8 @@\n"
        "+[tool.poetry.dependencies.ghost-p-sub]\n"
        '+version = "^1.0"\n'
        "+[tool.poetry.dev-dependencies.ghost-p-dev]\n"
        '+version = "^2.0"\n'
        "+[tool.poetry.group.lint.dependencies.ghost-p-grp]\n"
        '+version = "^3.0"\n'
        "+[tool.poetry.dependencies.local-p-sub]\n"
        '+path = "../local"\n'
    )
    assert {(d.ecosystem, d.name) for d in extract_from_diff(poetry_sub_diff, file_reader=lambda _p: poetry_sub)} == {
        ("pip", "ghost-p-sub"),
        ("pip", "ghost-p-dev"),
        ("pip", "ghost-p-grp"),
    }
    assert {(d.ecosystem, d.name) for d in extract_from_diff(poetry_sub_diff)} == {
        ("pip", "ghost-p-sub"),
        ("pip", "ghost-p-dev"),
        ("pip", "ghost-p-grp"),
    }

    # 4. Poetry multi-line inline table (full block AND opening-line-only with context).
    poetry_ml = (
        '[tool.poetry.dependencies]\npython = "^3.11"\nghost-py-ml = {\n  version = "^1.2",\n  optional = true,\n}\n'
    )
    poetry_ml_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +3,4 @@\n"
        "+ghost-py-ml = {\n"
        '+  version = "^1.2",\n'
        "+  optional = true,\n"
        "+}\n"
    )
    assert [(d.ecosystem, d.name, d.version) for d in extract_from_diff(poetry_ml_diff)] == [
        ("pip", "ghost-py-ml", "^1.2")
    ]
    poetry_ml_open_only = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +3,1 @@\n+ghost-py-ml = {\n"
    )
    assert [
        (d.ecosystem, d.name) for d in extract_from_diff(poetry_ml_open_only, file_reader=lambda _p: poetry_ml)
    ] == [("pip", "ghost-py-ml")]

    # 5. Cargo multi-line inline table (including package rename) and quoted target cfg subtables.
    cargo_ml_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,11 @@\n"
        "+[dependencies]\n"
        "+ghost-cargo-ml = {\n"
        '+  version = "1.0",\n'
        '+  features = ["a"],\n'
        "+}\n"
        "+aliased-ml = {\n"
        '+  package = "real-cargo-ml",\n'
        '+  version = "0.5",\n'
        "+}\n"
        "+local-ml = {\n"
        '+  path = "../loc",\n'
        "+}\n"
    )
    assert {(d.ecosystem, d.name, d.version) for d in extract_from_diff(cargo_ml_diff)} == {
        ("cargo", "ghost-cargo-ml", "1.0"),
        ("cargo", "real-cargo-ml", "0.5"),
    }

    cargo_tgt_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,4 @@\n"
        "+[target.'cfg(unix)'.dependencies.ghost-unix]\n"
        '+version = "0.1"\n'
        '+[target."cfg(target_os = \\"linux\\")".dependencies.ghost-linux]\n'
        '+version = "0.2"\n'
    )
    assert {(d.ecosystem, d.name) for d in extract_from_diff(cargo_tgt_diff)} == {
        ("cargo", "ghost-unix"),
        ("cargo", "ghost-linux"),
    }


def test_cycle1_reset_aot_hunk_gap_poetry_array_dotted_ast_v1_reqs_and_quoted_uses() -> None:
    # Major #1: [[bin]] / [[tool.poetry.source]] array-of-tables and hunk gaps must flush subtables.
    c_aot_file = '[dependencies.ghost-crate]\nversion = "1.0"\n\n[[bin]]\nname = "app"\npath = "src/main.rs"\n'
    c_aot_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,6 @@\n"
        "+[dependencies.ghost-crate]\n"
        '+version = "1.0"\n'
        "+\n"
        "+[[bin]]\n"
        '+name = "app"\n'
        '+path = "src/main.rs"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(c_aot_diff, file_reader=lambda _p: c_aot_file)] == [
        ("cargo", "ghost-crate")
    ]
    assert [(d.ecosystem, d.name) for d in extract_from_diff(c_aot_diff)] == [("cargo", "ghost-crate")]

    # Non-contiguous hunk gap must not bleed [[bin]] path into [dependencies.ghost-gap].
    c_gap_file = '[dependencies.ghost-gap]\nversion = "1.0"\n[[bin]]\npath = "src/main.rs"\n'
    c_gap_diff = (
        "diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n"
        '@@ -1,0 +1,2 @@\n+[dependencies.ghost-gap]\n+version = "1.0"\n'
        '@@ -1,0 +4,1 @@\n+path = "src/main.rs"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(c_gap_diff, file_reader=lambda _p: c_gap_file)] == [
        ("cargo", "ghost-gap")
    ]

    p_aot_file = (
        "[tool.poetry.dependencies.ghost-py-aot]\n"
        'version = "^1.0"\n'
        "[[tool.poetry.source]]\n"
        'url = "https://example.test/simple"\n'
    )
    p_aot_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,4 @@\n"
        "+[tool.poetry.dependencies.ghost-py-aot]\n"
        '+version = "^1.0"\n'
        "+[[tool.poetry.source]]\n"
        '+url = "https://example.test/simple"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(p_aot_diff, file_reader=lambda _p: p_aot_file)] == [
        ("pip", "ghost-py-aot")
    ]
    assert [(d.ecosystem, d.name) for d in extract_from_diff(p_aot_diff)] == [("pip", "ghost-py-aot")]

    # Major #2: Poetry multiple-constraints array (single-line and multi-line, context and diff-only).
    p_arr_file = (
        "[tool.poetry.dependencies]\n"
        'python = "^3.11"\n'
        'ghost-multi = [{version = "<=1.9", python = "<3.8"}, {version = "^2.0", python = ">=3.8"}]\n'
        'local-multi = [{path = "../a"}, {git = "https://github.com/o/r"}]\n'
    )
    p_arr_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +3,2 @@\n"
        '+ghost-multi = [{version = "<=1.9", python = "<3.8"}, {version = "^2.0", python = ">=3.8"}]\n'
        '+local-multi = [{path = "../a"}, {git = "https://github.com/o/r"}]\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(p_arr_diff, file_reader=lambda _p: p_arr_file)] == [
        ("pip", "ghost-multi")
    ]
    assert [(d.ecosystem, d.name) for d in extract_from_diff(p_arr_diff)] == [("pip", "ghost-multi")]

    p_arr_ml = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -1,0 +1,5 @@\n"
        "+[tool.poetry.dependencies]\n"
        "+ghost-ml-arr = [\n"
        '+  {version = "<=1.9", python = "<3.8"},\n'
        '+  {version = "^2.0", python = ">=3.8"},\n'
        "+]\n"
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(p_arr_ml)] == [("pip", "ghost-ml-arr")]

    # Minor #1: top-level dotted Cargo keys before any [section] header in context mode.
    top_cargo = 'dependencies.ghost-top = "1.0"\n[package]\nname = "demo"\n'
    top_cargo_diff = (
        'diff --git a/Cargo.toml b/Cargo.toml\n+++ b/Cargo.toml\n@@ -1,0 +1,1 @@\n+dependencies.ghost-top = "1.0"\n'
    )
    assert [(d.ecosystem, d.name) for d in extract_from_diff(top_cargo_diff, file_reader=lambda _p: top_cargo)] == [
        ("cargo", "ghost-top")
    ]

    # Minor #2: [project] optional-dependencies.dev + inline table caught via base_reader AST diff safety net.
    opt_base = '[project]\nname = "demo"\ndependencies = ["requests>=2.31"]\n'
    opt_head = (
        '[project]\nname = "demo"\ndependencies = ["requests>=2.31"]\n'
        'optional-dependencies = { dev = ["ghost-inline-opt>=1.0"] }\n'
    )
    opt_diff = (
        "diff --git a/pyproject.toml b/pyproject.toml\n+++ b/pyproject.toml\n@@ -3,0 +4,1 @@\n"
        '+optional-dependencies = { dev = ["ghost-inline-opt>=1.0"] }\n'
    )
    assert {
        (d.ecosystem, d.name)
        for d in extract_from_diff(opt_diff, file_reader=lambda _p: opt_head, base_reader=lambda _p: opt_base)
    } == {("pip", "ghost-inline-opt")}

    # Minor #3: requirements/dev.txt, dev-requirements.txt, and package-lock.json v1 dependencies.
    v1_lock = (
        "{\n"
        '  "lockfileVersion": 1,\n'
        '  "dependencies": {\n'
        '    "ghost-v1": {\n'
        '      "version": "1.0.0",\n'
        '      "resolved": "https://registry.npmjs.org/ghost-v1/-/ghost-v1-1.0.0.tgz"\n'
        "    },\n"
        '    "bundled-v1": {\n'
        '      "version": "1.0.0",\n'
        '      "bundled": true\n'
        "    },\n"
        '    "file-v1": {\n'
        '      "version": "1.0.0",\n'
        '      "resolved": "file:../local"\n'
        "    }\n"
        "  }\n"
        "}\n"
    )
    req_v1_diff = (
        "diff --git a/requirements/dev.txt b/requirements/dev.txt\n+++ b/requirements/dev.txt\n@@ -1,0 +1,1 @@\n"
        "+ghost-nested-req==1.0\n"
        "diff --git a/dev-requirements.txt b/dev-requirements.txt\n+++ b/dev-requirements.txt\n@@ -1,0 +1,1 @@\n"
        "+ghost-prefix-req==1.0\n"
        "diff --git a/package-lock.json b/package-lock.json\n+++ b/package-lock.json\n@@ -1,0 +4,1 @@\n"
        '+    "ghost-v1": {\n'
    )
    req_v1_got = {
        (d.ecosystem, d.name)
        for d in extract_from_diff(req_v1_diff, file_reader=lambda _p: v1_lock, base_reader=lambda _p: None)
    }
    assert {("pip", "ghost-nested-req"), ("pip", "ghost-prefix-req"), ("npm", "ghost-v1")} <= req_v1_got
    assert ("npm", "bundled-v1") not in req_v1_got and ("npm", "file-v1") not in req_v1_got

    # Minor #4: quoted "uses": and 'uses': in block-style workflow steps.
    qu_diff = (
        "diff --git a/.github/workflows/qu.yml b/.github/workflows/qu.yml\n+++ b/.github/workflows/qu.yml\n"
        "@@ -1,0 +1,2 @@\n"
        '+  - "uses": acme/dq-act@v1\n'
        "+  - 'uses': acme/sq-act@v2\n"
    )
    assert {(d.ecosystem, d.name) for d in extract_from_diff(qu_diff)} == {
        ("github_actions", "acme/dq-act"),
        ("github_actions", "acme/sq-act"),
    }
