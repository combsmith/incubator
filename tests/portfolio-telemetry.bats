#!/usr/bin/env bats
# Unit tests for scripts/portfolio-telemetry.sh
# Run: bats tests/portfolio-telemetry.bats

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/.." && pwd)"
  SCRIPT="$REPO_ROOT/scripts/portfolio-telemetry.sh"
  WORK="$(mktemp -d)"
  IDEAS="$WORK/ideas"
  POCS="$WORK/pocs"
  mkdir -p "$IDEAS/_TEMPLATE" "$POCS"
  printf -- '---\nstatus: draft\n---\n' > "$IDEAS/_TEMPLATE/brief.md"
}
teardown() { rm -rf "${WORK:-}"; }

_seed_fixture() {
  # 1. Graduated package matching Discussion #227 (via Source Discussion URL)
  mkdir -p "$IDEAS/photo-spool"
  cat > "$IDEAS/photo-spool/brief.md" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/cloudalbumsync
graduated_at: 2026-12-24
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/227
EOF
  touch "$IDEAS/photo-spool/brainstorm.md" "$IDEAS/photo-spool/market-research.md" "$IDEAS/photo-spool/prd.md"

  # 2. Approved 4/4 package matching Discussion #44 AND active POC dir
  mkdir -p "$IDEAS/demand-radar" "$POCS/demand-radar"
  cat > "$IDEAS/demand-radar/brief.md" <<'EOF'
---
artifact: brief
status: final
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/44
EOF
  touch "$IDEAS/demand-radar/brainstorm.md" "$IDEAS/demand-radar/market-research.md" "$IDEAS/demand-radar/prd.md"

  # 3. Parked package matching Discussion #6
  mkdir -p "$IDEAS/content-twin"
  cat > "$IDEAS/content-twin/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Zero evidence"
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/6
EOF

  # 4. Unmatched local graduated package (no open Discussion)
  mkdir -p "$IDEAS/orphan-grad"
  cat > "$IDEAS/orphan-grad/brief.md" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/orphan-grad
graduated_at: 2026-12-16
---
EOF
  touch "$IDEAS/orphan-grad/brainstorm.md" "$IDEAS/orphan-grad/market-research.md" "$IDEAS/orphan-grad/prd.md"

  # 5. Extra POC file (not a directory) should be ignored
  touch "$POCS/requirements-ci.txt" "$POCS/README.md"

  # Discussions JSON (includes non-Ideas category row that must be excluded)
  cat > "$WORK/discussions.json" <<'EOF'
[
  {
    "number": 246,
    "title": "🧭 Idea Promotion Queue",
    "createdAt": "2026-12-26T00:00:00Z",
    "category": { "name": "General" },
    "labels": { "nodes": [] }
  },
  {
    "number": 227,
    "title": "💡 PhotoSpool — backup bridge",
    "createdAt": "2026-12-16T00:00:00Z",
    "category": { "name": "Ideas" },
    "labels": { "nodes": [{ "name": "idea:approved" }, { "name": "idea:graduated" }] }
  },
  {
    "number": 44,
    "title": "💡 DemandRadar — demand discovery",
    "createdAt": "2026-12-06T00:00:00Z",
    "category": { "name": "Ideas" },
    "labels": { "nodes": [{ "name": "idea:approved" }] }
  },
  {
    "number": 6,
    "title": "💡 ContentTwin — creator twin",
    "createdAt": "2026-11-26T00:00:00Z",
    "category": { "name": "Ideas" },
    "labels": { "nodes": [{ "name": "idea:parked" }] }
  },
  {
    "number": 96,
    "title": "💡 SlopGuard — slopsquatting defense",
    "createdAt": "2026-12-21T00:00:00Z",
    "category": { "name": "Ideas" },
    "labels": { "nodes": [{ "name": "idea:ripe" }] }
  },
  {
    "number": 100,
    "title": "💡 RawIdea — untriaged concept",
    "createdAt": "2026-12-26T00:00:00Z",
    "category": { "name": "Ideas" },
    "labels": { "nodes": [] }
  }
]
EOF
}

@test "portfolio-telemetry.sh: JSON output reports stage counts, conversions, and ages" {
  _seed_fixture
  run bash "$SCRIPT" --input "$WORK/discussions.json" --ideas-dir "$IDEAS" --pocs-dir "$POCS" --as-of 2026-12-26 --format json
  [ "$status" -eq 0 ]
  local json="$output"

  # Verify counts (5 open Ideas discussions; General excluded; #227 deduplicated with photo-spool; orphan-grad counted in graduated)
  run jq -e '
    .stages.capture == 5 and
    .stages.ripe == 1 and
    .stages.approved_package == 1 and
    .stages.active_poc == 1 and
    .stages.graduated == 2 and
    .stages.parked == 1 and
    .stages.untriaged == 1 and
    .stages.complete_4of4_packages == 3 and
    .active_pocs == ["demand-radar"]
  ' <<< "$json"
  [ "$status" -eq 0 ]

  # Verify conversions (computed over capture discussions, except approved_to_active_poc_pct uses approved_total + graduated_total)
  # capture=5, reached_ripe={227,44,96}=3 -> 60.0%
  # reached_approved={227,44}=2 -> ripe_to_approved_package = 2/3 = 66.7%
  # active_poc=1, approved_total=1, graduated_total=2 -> 1/3 = 33.3%
  # discussion graduated=1, local+disc graduated=2
  run jq -e '
    .conversion_rates.capture_to_ripe_pct == 60 and
    .conversion_rates.ripe_to_approved_package_pct == 66.7 and
    .conversion_rates.approved_to_active_poc_pct == 33.3 and
    .conversion_rates.approved_to_graduated_pct == 50 and
    .conversion_rates.capture_to_parked_pct == 20 and
    .conversion_rates.capture_to_graduated_pct == 20
  ' <<< "$json"
  [ "$status" -eq 0 ]

  # Ages as of 2026-12-26:
  # Discussions: #227=10d, #44=20d, #6=30d, #96=5d, #100=0d -> min=0, max=30, avg=13, median=10
  # Graduated packages: photo-spool=2d (2026-12-24), orphan-grad=10d (2026-12-16) -> min=2, max=10, avg=6, median=6
  run jq -e '
    .age_summary.open_ideas_discussions.count == 5 and
    .age_summary.open_ideas_discussions.min_days == 0 and
    .age_summary.open_ideas_discussions.max_days == 30 and
    .age_summary.open_ideas_discussions.avg_days == 13 and
    .age_summary.open_ideas_discussions.median_days == 10 and
    .age_summary.graduated_packages.count == 2 and
    .age_summary.graduated_packages.min_days == 2 and
    .age_summary.graduated_packages.max_days == 10 and
    .age_summary.graduated_packages.avg_days == 6 and
    .age_summary.graduated_packages.median_days == 6
  ' <<< "$json"
  [ "$status" -eq 0 ]
}

@test "portfolio-telemetry.sh: default markdown output includes tables and metrics" {
  _seed_fixture
  run bash "$SCRIPT" --input "$WORK/discussions.json" --ideas-dir "$IDEAS" --pocs-dir "$POCS" --as-of 2026-12-26
  [ "$status" -eq 0 ]
  [[ "$output" == *"Portfolio Lifecycle Telemetry"* ]]
  [[ "$output" == *"Capture"* ]]
  [[ "$output" == *"Ripe"* ]]
  [[ "$output" == *"Approved / 4/4 Package"* ]]
  [[ "$output" == *"Active POC"* ]]
  [[ "$output" == *"Graduated"* ]]
  [[ "$output" == *"Parked"* ]]
  [[ "$output" == *"60.0%"* ]]
  [[ "$output" == *"demand-radar"* ]]
}

@test "portfolio-telemetry.sh: handles empty inputs and missing dirs without division by zero" {
  printf '[]\n' > "$WORK/empty.json"
  run bash "$SCRIPT" --input "$WORK/empty.json" --ideas-dir "$WORK/no-ideas" --pocs-dir "$WORK/no-pocs" --as-of 2026-12-26 --format json
  [ "$status" -eq 0 ]
  run jq -e '
    .stages.capture == 0 and
    .stages.ripe == 0 and
    .stages.approved_package == 0 and
    .stages.active_poc == 0 and
    .stages.graduated == 0 and
    .stages.parked == 0 and
    .conversion_rates.capture_to_ripe_pct == null and
    .conversion_rates.ripe_to_approved_package_pct == null and
    .conversion_rates.approved_to_active_poc_pct == null and
    .conversion_rates.approved_to_graduated_pct == null and
    .age_summary.open_ideas_discussions.count == 0 and
    .age_summary.open_ideas_discussions.avg_days == null and
    .age_summary.graduated_packages.count == 0 and
    .age_summary.graduated_packages.avg_days == null
  ' <<< "$output"
  [ "$status" -eq 0 ]

  run bash "$SCRIPT" --input "$WORK/empty.json" --ideas-dir "$WORK/no-ideas" --pocs-dir "$WORK/no-pocs" --as-of 2026-12-26 --format markdown
  [ "$status" -eq 0 ]
  [[ "$output" == *"—"* ]]
}

@test "portfolio-telemetry.sh: supports live --repo mode with paginated gh graphql" {
  _seed_fixture
  mkdir -p "$WORK/bin"
  local state_file="$WORK/gh-page"
  printf '0\n' > "$state_file"
  cat > "$WORK/bin/gh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
n=\$(cat "$state_file")
n=\$((n + 1))
printf '%s\n' "\$n" > "$state_file"
if [[ "\$n" -eq 1 ]]; then
  cat <<'JSON'
{"data":{"repository":{"discussions":{"pageInfo":{"hasNextPage":true,"endCursor":"CUR1"},"nodes":[{"number":44,"title":"💡 DemandRadar","createdAt":"2026-12-06T00:00:00Z","category":{"name":"Ideas"},"labels":{"nodes":[{"name":"idea:approved"}]}}]}}}}
JSON
else
  cat <<'JSON'
{"data":{"repository":{"discussions":{"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[{"number":96,"title":"💡 SlopGuard","createdAt":"2026-12-21T00:00:00Z","category":{"name":"Ideas"},"labels":{"nodes":[{"name":"idea:ripe"}]}}]}}}}
JSON
fi
EOF
  chmod +x "$WORK/bin/gh"

  PATH="$WORK/bin:$PATH" run bash "$SCRIPT" --repo combsmith/incubator --ideas-dir "$IDEAS" --pocs-dir "$POCS" --as-of 2026-12-26 --format json
  [ "$status" -eq 0 ]
  [ "$(cat "$state_file")" -eq 2 ]
  run jq -e '.stages.capture == 2 and .stages.ripe == 1 and .stages.approved_package == 1 and .stages.active_poc == 1' <<< "$output"
  [ "$status" -eq 0 ]
}

@test "portfolio-telemetry.sh: rejects invalid arguments" {
  printf '[]\n' > "$WORK/empty.json"
  run bash "$SCRIPT" --input "$WORK/empty.json" --format xml
  [ "$status" -ne 0 ]
  run bash "$SCRIPT" --repo "not-a-repo"
  [ "$status" -ne 0 ]
  run bash "$SCRIPT" --input "$WORK/empty.json" --as-of "2026-99-99"
  [ "$status" -ne 0 ]
  run bash "$SCRIPT" --input "$WORK/missing.json"
  [ "$status" -ne 0 ]
}

@test "portfolio-telemetry.sh: excludes draft/parked 4-file packages, ignores hidden/__pycache__ dirs, parses +00:00 offsets, and escapes markdown" {
  _seed_fixture
  # Add 4-file draft package and 4-file parked package (neither counts toward complete_4of4_packages)
  mkdir -p "$IDEAS/draft-four" "$IDEAS/parked-four"
  printf -- '---\nstatus: draft\n---\n' > "$IDEAS/draft-four/brief.md"
  touch "$IDEAS/draft-four/brainstorm.md" "$IDEAS/draft-four/market-research.md" "$IDEAS/draft-four/prd.md"
  printf -- '---\nstatus: parked\nparked_reason: "paused"\n---\n' > "$IDEAS/parked-four/brief.md"
  touch "$IDEAS/parked-four/brainstorm.md" "$IDEAS/parked-four/market-research.md" "$IDEAS/parked-four/prd.md"

  # Hidden and __pycache__ directories must be ignored in both ideas/ and pocs/
  mkdir -p "$IDEAS/.hidden" "$IDEAS/__pycache__" "$POCS/.pytest_cache" "$POCS/__pycache__" "$POCS/.venv"

  # Add a Discussion with +00:00 offset (2026-12-20T00:00:00+00:00 -> 6 days old as of 2026-12-26)
  cat > "$WORK/offsets.json" <<'EOF'
[
  {
    "number": 300,
    "title": "💡 OffsetIdea",
    "createdAt": "2026-12-20T00:00:00+00:00",
    "category": { "name": "Ideas" },
    "labels": { "nodes": [] }
  }
]
EOF

  run bash "$SCRIPT" --input "$WORK/offsets.json" --ideas-dir "$IDEAS" --pocs-dir "$POCS" --as-of 2026-12-26 --format json
  [ "$status" -eq 0 ]
  run jq -e '
    .stages.complete_4of4_packages == 3 and
    .stages.active_poc == 1 and
    .active_pocs == ["demand-radar"] and
    (.local_packages_total == 6) and
    .age_summary.open_ideas_discussions.min_days == 6 and
    .age_summary.open_ideas_discussions.max_days == 6
  ' <<< "$output"
  [ "$status" -eq 0 ]

  # Special chars in POC dir name must be escaped in Markdown table cell
  mkdir -p "$POCS/foo|bar\`baz"
  run bash "$SCRIPT" --input "$WORK/offsets.json" --ideas-dir "$IDEAS" --pocs-dir "$POCS" --as-of 2026-12-26 --format markdown
  [ "$status" -eq 0 ]
  [[ "$output" == *"pocs/foo\\|bar'baz/"* ]]
}
