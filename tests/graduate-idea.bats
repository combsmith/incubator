#!/usr/bin/env bats
# Unit tests for scripts/graduate-idea.sh
# Run: bats tests/graduate-idea.bats

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/.." && pwd)"
  GRAD_SCRIPT="$REPO_ROOT/scripts/graduate-idea.sh"
  WORK="$(mktemp -d)"
  SPEC="$REPO_ROOT/ideas/package-spec.json"
  export SPEC
}
teardown() { rm -rf "${WORK:-}"; }

_make_complete_pkg() {
  local dir="$WORK/demo"; mkdir -p "$dir"
  local file
  for file in $(jq -r '.required_artifacts[].file' "$SPEC"); do
    cp "$REPO_ROOT/ideas/_TEMPLATE/$file" "$dir/$file"
    sed -i.bak 's/^status: draft.*/status: final/' "$dir/$file"
    sed -i.bak 's/<Idea Title>/Demo/g; s/<slug>/demo/g; s/<YYYY-MM-DD>/2026-07-12/g; s/<who>/tester/g; s#<link>#https://example.com#g' "$dir/$file"
    rm -f "$dir/$file.bak"
  done
  printf -- '---\nartifact: brief\nstatus: final\ncustom_note: keep-me\n---\n\n# Demo Brief\n\n## Problem\nReal pain.\n\n## Target user\nDevs.\n\n## Recommendation\nGo.\n' > "$dir/brief.md"
  awk '
    { print }
    /^\| FR-1 / {
      print "| FR-2 | Export reports | should |"
      print "| FR-3 | Audit logs | P1 |"
    }
    /^## Success Metrics$/ {
      print "- Latency p95 < 200ms and >= 99% success rate."
    }
  ' "$dir/prd.md" > "$dir/prd.md.tmp" && mv "$dir/prd.md.tmp" "$dir/prd.md"
  echo "$dir"
}

@test "graduate-idea.sh: fails on missing arguments or invalid repo/date" {
  local dir; dir="$(_make_complete_pkg)"
  run bash "$GRAD_SCRIPT"
  [ "$status" -ne 0 ]

  run bash "$GRAD_SCRIPT" "$dir" "not-a-repo"
  [ "$status" -ne 0 ]
  [[ "$output" == *"owner/repo"* ]]

  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-13-01"
  [ "$status" -ne 0 ]
  [[ "$output" == *"YYYY-MM-DD"* ]]

  run bash "$GRAD_SCRIPT" "$WORK/missing" "combsmith/demo"
  [ "$status" -ne 0 ]
}

@test "graduate-idea.sh: rejects incomplete package" {
  local dir; dir="$(_make_complete_pkg)"
  rm "$dir/prd.md"
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-26"
  [ "$status" -ne 0 ]
  [ "$(awk '/^status:/{print $2; exit}' "$dir/brief.md")" = "final" ]
}

@test "graduate-idea.sh: rejects parked package" {
  local dir="$WORK/parked"; mkdir -p "$dir"
  cat > "$dir/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Pending interviews"
---
## Problem
Pain.
## Target user
Users.
## Recommendation
Park.
EOF
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/parked" --date "2026-12-26"
  [ "$status" -ne 0 ]
  [[ "$output" == *"parked"* ]]
}

@test "graduate-idea.sh: graduates complete package, preserves frontmatter and body, and passes gate" {
  local dir; dir="$(_make_complete_pkg)"
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-26"
  [ "$status" -eq 0 ]
  [[ "$output" == *"https://github.com/combsmith/demo"* ]]

  grep -qFx 'artifact: brief' "$dir/brief.md"
  grep -qFx 'custom_note: keep-me' "$dir/brief.md"
  grep -qFx 'status: graduated' "$dir/brief.md"
  grep -qFx 'graduated_repo: combsmith/demo' "$dir/brief.md"
  grep -qFx 'graduated_at: 2026-12-26' "$dir/brief.md"
  grep -qFx 'Real pain.' "$dir/brief.md"

  # Re-running is idempotent and does not duplicate keys
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-27"
  [ "$status" -eq 0 ]
  [ "$(grep -c '^status:' "$dir/brief.md")" -eq 1 ]
  [ "$(grep -c '^graduated_repo:' "$dir/brief.md")" -eq 1 ]
  [ "$(grep -c '^graduated_at:' "$dir/brief.md")" -eq 1 ]
  grep -qFx 'graduated_at: 2026-12-27' "$dir/brief.md"

  run bash "$REPO_ROOT/scripts/incubation-gate.sh" "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"4/4 — GRADUATED 🎓 (combsmith/demo)"* ]]
}

@test "graduate-idea.sh: replaces lifecycle keys with whitespace before colon" {
  local dir; dir="$(_make_complete_pkg)"
  printf -- '---\nartifact: brief\nstatus : final\ngraduated_repo : combsmith/old\ngraduated_at : 2026-01-01\ncustom_note: keep-me\n---\n\n# Demo Brief\n\n## Problem\nReal pain.\n\n## Target user\nDevs.\n\n## Recommendation\nGo.\n' > "$dir/brief.md"

  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-26"
  [ "$status" -eq 0 ]
  [ "$(grep -cE '^[[:space:]]*status[[:space:]]*:' "$dir/brief.md")" -eq 1 ]
  [ "$(grep -cE '^[[:space:]]*graduated_repo[[:space:]]*:' "$dir/brief.md")" -eq 1 ]
  [ "$(grep -cE '^[[:space:]]*graduated_at[[:space:]]*:' "$dir/brief.md")" -eq 1 ]
  grep -qFx 'status: graduated' "$dir/brief.md"
  grep -qFx 'graduated_repo: combsmith/demo' "$dir/brief.md"
  grep -qFx 'graduated_at: 2026-12-26' "$dir/brief.md"
  grep -qFx 'custom_note: keep-me' "$dir/brief.md"

  run bash "$REPO_ROOT/scripts/incubation-gate.sh" "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"4/4 — GRADUATED 🎓 (combsmith/demo)"* ]]
}

@test "graduate-idea.sh: --export-dir copies present planning artifacts including optional ost.md" {
  local dir; dir="$(_make_complete_pkg)"
  local out="$WORK/export"
  printf -- '# OST\n' > "$dir/ost.md"
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-26" --export-dir "$out"
  [ "$status" -eq 0 ]
  for f in brief.md market-research.md prd.md brainstorm.md ost.md; do
    [ -f "$out/_bmad-output/planning-artifacts/$f" ]
  done
  grep -qFx 'status: graduated' "$out/_bmad-output/planning-artifacts/brief.md"
}

@test "graduate-idea.sh: repairs stale graduated metadata while still enforcing required artifacts" {
  local dir; dir="$(_make_complete_pkg)"
  printf -- '---\nartifact: brief\nstatus: graduated\ngraduated_at: not-a-date\ncustom_note: keep-me\n---\n\n# Demo Brief\n\n## Problem\nReal pain.\n\n## Target user\nDevs.\n\n## Recommendation\nGo.\n' > "$dir/brief.md"

  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-26"
  [ "$status" -eq 0 ]
  grep -qFx 'status: graduated' "$dir/brief.md"
  grep -qFx 'graduated_repo: combsmith/demo' "$dir/brief.md"
  grep -qFx 'graduated_at: 2026-12-26' "$dir/brief.md"
  grep -qFx 'custom_note: keep-me' "$dir/brief.md"

  run bash "$REPO_ROOT/scripts/incubation-gate.sh" "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"4/4 — GRADUATED 🎓 (combsmith/demo)"* ]]

  # Still rejects if a required artifact is missing
  printf -- '---\nartifact: brief\nstatus: graduated\ngraduated_at: bad\n---\n\n# Demo Brief\n\n## Problem\nReal pain.\n\n## Target user\nDevs.\n\n## Recommendation\nGo.\n' > "$dir/brief.md"
  rm "$dir/prd.md"
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date "2026-12-26"
  [ "$status" -ne 0 ]
  grep -qFx 'graduated_at: bad' "$dir/brief.md"
}

@test "graduate-idea.sh: preserves CRLF line endings in the body and nested status keys" {
  local dir; dir="$(_make_complete_pkg)"
  printf -- '---\r\nartifact: brief\r\nmeta:\r\n  status: nested\r\nstatus: final\r\n---\r\n\r\n# Demo\r\n\r\n## Problem\r\nReal pain.\r\n\r\n## Target user\r\nDevs.\r\n\r\n## Recommendation\r\nbody line\r\n' > "$dir/brief.md"
  run bash "$GRAD_SCRIPT" "$dir" "combsmith/demo" --date 2026-07-12
  [ "$status" -eq 0 ]
  grep -q '^  status: nested' "$dir/brief.md"
  [ "$(grep -c '^status: graduated' "$dir/brief.md")" -eq 1 ]
  grep -q $'^body line\r$' "$dir/brief.md"
}
