#!/usr/bin/env bats
# Compliance regression guard for ci.yml concurrency (issue #219; supersedes #190).
#
# The org standard (combsmith/.github standards/ci-standards.md#1-ci-pipeline-ciyml,
# template standards/workflows/ci.yml) requires a SHA-scoped concurrency group:
#
#   concurrency:
#     group: ci-${{ github.ref }}-${{ github.sha }}
#     cancel-in-progress: true
#
# A per-ref group (`ci-${{ github.ref }}`) with cancel-in-progress can race: if the
# final push arrives while the previous cancellation is in flight, GitHub may not
# fire a new `pull_request: synchronize` event, leaving the HEAD commit with no CI
# results and blocking the PR. Scoping the group to the commit SHA gives every
# commit its own slot so CI always runs to completion on HEAD. Issue #190 had moved
# this repo to a per-ref group; the weekly compliance audit flagged that as drift
# (`ci-concurrency-missing-sha`), so this guard now pins the org standard.

CI_YML="${BATS_TEST_DIRNAME}/../.github/workflows/ci.yml"

# Print the top-level `concurrency:` block — from the `concurrency:` line up to the
# next top-level (column-0) key — so assertions are scoped to it. Comment lines are
# dropped so a commented-out key can never satisfy a guard.
concurrency_block() {
  local file="${1:-$CI_YML}"
  awk '
    /^concurrency:[[:space:]]*(#.*)?$/ { f = 1; print; next }
    f && /^[A-Za-z0-9_-]/ { f = 0 }
    f { print }
  ' "$file" | grep -v '^[[:space:]]*#'
}

# The value of the concurrency `group:` key (everything after `group:`), or empty.
# An inline YAML comment (` # …`) is stripped so comment text can never satisfy a
# guard — e.g. `group: ci-static # github.ref is required` must NOT pass the
# github.ref check on the strength of the comment alone.
group_value() {
  local file="${1:-$CI_YML}"
  concurrency_block "$file" | grep -E '^[[:space:]]+group:' | head -1 \
    | sed -E 's/^[[:space:]]+group:[[:space:]]*//; s/[[:space:]]+#.*$//; s/[[:space:]]+$//'
}

# Assert that a workflow file's concurrency group references the exact `github.ref`
# property (and not a prefix match like `github.ref_type` or `github.ref_name`).
assert_group_keyed_by_github_ref() {
  local file="${1:-$CI_YML}"
  local group
  group="$(group_value "$file")"
  printf '%s\n' "$group" | grep -qE 'github\.ref([^A-Za-z0-9_]|$)' \
    || { echo "concurrency group must be keyed by github.ref so pushes to a ref share a group: $group"; return 1; }
}

# Assert that a workflow file's concurrency group is scoped to the commit SHA via the
# exact `github.sha` property (not e.g. `github.event.pull_request.head.sha`).
assert_group_scoped_by_github_sha() {
  local file="${1:-$CI_YML}"
  local group
  group="$(group_value "$file")"
  printf '%s\n' "$group" | grep -qE '\$[{][{][[:space:]]*github\.sha[[:space:]]*[}][}]' \
    || { echo "concurrency group must include \${{ github.sha }} so every commit gets its own slot: $group"; return 1; }
}

@test "ci.yml exists at the expected path" {
  [ -f "$CI_YML" ]
}

@test "ci.yml declares a top-level concurrency block" {
  grep -qE '^concurrency:[[:space:]]*(#.*)?$' "$CI_YML"
}

@test "concurrency block defines the canonical ci-\${{ github.ref }}-\${{ github.sha }} group" {
  local group
  group="$(group_value)"
  [ "$group" = "ci-\${{ github.ref }}-\${{ github.sha }}" ] \
    || { echo "expected concurrency group 'ci-\${{ github.ref }}-\${{ github.sha }}', got: $group"; return 1; }
}

@test "concurrency group is keyed by github.ref" {
  assert_group_keyed_by_github_ref "$CI_YML"
}

@test "concurrency group check rejects github.ref_type substring" {
  local fixture="${BATS_TEST_TMPDIR}/ci-ref-type.yml"
  cat > "$fixture" <<'EOF'
concurrency:
  group: ci-${{ github.ref_type }}
  cancel-in-progress: true
jobs:
  build:
    runs-on: ubuntu-latest
EOF
  run assert_group_keyed_by_github_ref "$fixture"
  [ "$status" -ne 0 ]
}

@test "concurrency group is scoped by github.sha" {
  assert_group_scoped_by_github_sha "$CI_YML"
}

@test "concurrency group sha check rejects per-ref-only and head.sha groups" {
  local fixture_ref="${BATS_TEST_TMPDIR}/ci-ref-only.yml"
  cat > "$fixture_ref" <<'EOF'
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
jobs:
  build:
    runs-on: ubuntu-latest
EOF
  run assert_group_scoped_by_github_sha "$fixture_ref"
  [ "$status" -ne 0 ]

  local fixture_head="${BATS_TEST_TMPDIR}/ci-head-sha.yml"
  cat > "$fixture_head" <<'EOF'
concurrency:
  group: ci-${{ github.ref }}-${{ github.event.pull_request.head.sha }}
  cancel-in-progress: true
jobs:
  build:
    runs-on: ubuntu-latest
EOF
  run assert_group_scoped_by_github_sha "$fixture_head"
  [ "$status" -ne 0 ]

  local fixture_comment="${BATS_TEST_TMPDIR}/ci-sha-comment.yml"
  cat > "$fixture_comment" <<'EOF'
concurrency:
  group: ci-${{ github.ref }} # ${{ github.sha }}
  cancel-in-progress: true
jobs:
  build:
    runs-on: ubuntu-latest
EOF
  run assert_group_scoped_by_github_sha "$fixture_comment"
  [ "$status" -ne 0 ]
}

@test "cancel-in-progress is true per the org standard" {
  concurrency_block | grep -qE '^[[:space:]]+cancel-in-progress:[[:space:]]*true([[:space:]]*|[[:space:]]+#.*)$' \
    || { echo "concurrency must set cancel-in-progress: true"; return 1; }
}

@test "group_value strips inline YAML comments so comments cannot satisfy guards" {
  local fixture="${BATS_TEST_TMPDIR}/ci-inline-comment.yml"
  cat > "$fixture" <<'EOF'
concurrency:
  group: ci-static # github.ref would be ignored here
  cancel-in-progress: true
jobs:
  build:
    runs-on: ubuntu-latest
EOF
  local group
  group="$(group_value "$fixture")"
  [ "$group" = "ci-static" ]
  if printf '%s\n' "$group" | grep -qE 'github\.ref([^A-Za-z0-9_]|$)'; then
    echo "inline comment leaked into group_value: $group"
    return 1
  fi
}

@test "AGENTS.md and copilot-instructions.md document the exact CI commands from ci.yml" {
  local agents_md="${BATS_TEST_DIRNAME}/../AGENTS.md"
  local copilot_md="${BATS_TEST_DIRNAME}/../.github/copilot-instructions.md"
  local cmd

  # Every DemandRadar command documented in AGENTS.md / copilot-instructions.md must
  # also exist verbatim in .github/workflows/ci.yml so docs and CI never drift.
  for cmd in \
    'python3 -m pip install -q --only-binary :all: --require-hashes -r requirements-ci.txt' \
    'ruff check .' \
    'ruff format --check .' \
    'mypy --ignore-missing-imports .' \
    'python3 -m pytest tests/ -q --tb=short' \
    'python3 -m pytest tests/ --cov=. --cov-report=xml:coverage.xml --cov-report=term-missing --cov-fail-under=80'
  do
    grep -qF "$cmd" "$CI_YML" \
      || { echo "ci.yml no longer contains expected command: $cmd"; return 1; }
    for doc in "$agents_md" "$copilot_md"; do
      [ -f "$doc" ]
      grep -qF "$cmd" "$doc" \
        || { echo "$doc is missing CI command: $cmd"; return 1; }
    done
  done

  # Both docs must also document the PyYAML install step alongside bats tests/*.bats.
  for doc in "$agents_md" "$copilot_md"; do
    grep -qF 'python3 -m pip install -q pyyaml==6.0.3' "$doc"
    grep -qF 'bats tests/*.bats' "$doc"
  done
}
