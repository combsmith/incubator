#!/usr/bin/env bats
# Compliance regression guard for push-protection.md#required-ci-job:
# ci.yml must carry the canonical gitleaks secret-scan job and the repo must
# ship a .gitleaks.toml config, or the `Secret scan (gitleaks)` required check
# cannot run.

CI_YML="${BATS_TEST_DIRNAME}/../.github/workflows/ci.yml"
GITLEAKS_TOML="${BATS_TEST_DIRNAME}/../.gitleaks.toml"

@test "ci.yml defines a secret-scan job" {
  grep -qE '^  secret-scan:' "$CI_YML"
}

@test "secret-scan job has the required display name" {
  grep -qF 'name: Secret scan (gitleaks)' "$CI_YML"
}

@test "secret-scan checks out full git history" {
  grep -qE 'fetch-depth: 0' "$CI_YML"
}

@test "secret-scan installs the pinned, checksum-verified gitleaks version" {
  grep -qF 'GITLEAKS_VERSION: "8.30.1"' "$CI_YML"
  grep -qF 'GITLEAKS_CHECKSUM: "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"' "$CI_YML"
}

@test "secret-scan runs gitleaks detect with the required flags" {
  grep -qF 'gitleaks detect --source . --config .gitleaks.toml --redact --verbose --exit-code 1' "$CI_YML"
}

@test ".gitleaks.toml config exists at the repo root" {
  [ -f "$GITLEAKS_TOML" ]
}

@test ".gitleaks.toml declares an allowlist section" {
  grep -qE '^\[allowlist\]' "$GITLEAKS_TOML"
}

@test ".gitleaks.toml enables the default ruleset" {
  grep -qE '^[[:space:]]*\[extend\]' "$GITLEAKS_TOML"
  grep -qE '^[[:space:]]*useDefault[[:space:]]*=[[:space:]]*true' "$GITLEAKS_TOML"
  # useDefault must live inside the [extend] table, not a later one (e.g. [allowlist]).
  run awk '/^[[:space:]]*\[/{sub(/#.*/, ""); gsub(/[[:space:]]/, ""); t=$0} /^[[:space:]]*useDefault[[:space:]]*=[[:space:]]*true/{print t}' "$GITLEAKS_TOML"
  [ "$status" -eq 0 ]
  [ "$output" = "[extend]" ]
}

# ── Scan scope (issue #268) ──────────────────────────────────────────────────
# `fetch-depth: 0` fetches every branch, and gitleaks walks `git log --all` unless
# told otherwise, so a finding on one PR's branch failed this required check on
# every other open PR. The tests below run the workflow's own log options through
# git, as gitleaks does, against a scratch repo shaped like a CI checkout.

# Print the value of --log-opts from the `gitleaks detect` command in ci.yml.
# Limitation: this is a line-based parse. It expects the command and a
# double-quoted --log-opts="..." on one line; a multi-line, backslash-continued
# or single-quoted form will not match. scanned_files then fails loudly
# ("no --log-opts ...") rather than passing silently, so update this helper if
# the workflow is reformatted. (No YAML tool is assumed in the test environment.)
scan_log_opts() {
  sed -nE 's/^[[:space:]]*(run: )?gitleaks detect .*--log-opts="([^"]*)".*/\2/p' "$CI_YML"
}

# Build a repo whose HEAD is a detached merge of `pr` into `main` (what
# actions/checkout gives a pull_request run), next to an unrelated remote branch.
make_ci_checkout() {
  REPO="${BATS_TEST_TMPDIR}/repo"
  git init -q -b main "$REPO"
  git -C "$REPO" config user.name test
  git -C "$REPO" config user.email test@example.com
  git -C "$REPO" config commit.gpgsign false
  commit_file "$REPO" main-old
  git -C "$REPO" checkout -q -b pr
  commit_file "$REPO" pr-first
  commit_file "$REPO" pr-second
  git -C "$REPO" checkout -q -b unrelated main
  commit_file "$REPO" unrelated
  git -C "$REPO" update-ref refs/remotes/origin/unrelated unrelated
  git -C "$REPO" checkout -q main
  commit_file "$REPO" main-new
  git -C "$REPO" checkout -q --detach
  git -C "$REPO" merge -q --no-ff -m merge pr
}

# Usage: commit_file <repo-path> <name>
commit_file() {
  local repo="$1" name="$2"
  echo "$name" > "${repo}/${name}.txt"
  git -C "$repo" add "${name}.txt"
  git -C "$repo" commit -q -m "$name"
}

# List the files whose patches the configured scan would read.
scanned_files() {
  local -a opts
  read -r -a opts <<< "$(scan_log_opts)"
  [ "${#opts[@]}" -gt 0 ] || { echo "no --log-opts on the gitleaks detect command" >&2; return 1; }
  git -C "$REPO" log --format= --name-only "${opts[@]}" | sort
}

@test "secret-scan ignores commits that exist only on unrelated branches" {
  make_ci_checkout
  run scanned_files
  [ "$status" -eq 0 ]
  [[ "$output" != *unrelated.txt* ]]
}

@test "secret-scan still covers the full history of the commit under test" {
  make_ci_checkout
  run scanned_files
  [ "$status" -eq 0 ]
  [ "$output" = "$(printf '%s\n' main-new.txt main-old.txt pr-first.txt pr-second.txt)" ]
}
