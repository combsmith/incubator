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
