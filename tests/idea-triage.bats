#!/usr/bin/env bats
# Hermetic unit tests for scripts/idea-triage.sh
# Run: bats tests/idea-triage.bats

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/.." && pwd)"
  TRIAGE_SCRIPT="$REPO_ROOT/scripts/idea-triage.sh"
  WORK="$(mktemp -d)"
  IDEAS="$WORK/ideas"
  mkdir -p "$IDEAS"
}
teardown() { rm -rf "${WORK:-}"; }

_seed_ideas() {
  mkdir -p "$IDEAS/spendcomb" "$IDEAS/worldchest" "$IDEAS/content-twin" "$IDEAS/_TEMPLATE"
  cat > "$IDEAS/spendcomb/brief.md" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/spendcomb
graduated_at: 2026-12-24
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/229
EOF
  cat > "$IDEAS/worldchest/brief.md" <<'EOF'
---
artifact: brief
status: final
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/5
EOF
  cat > "$IDEAS/content-twin/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Zero discovery evidence"
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/6
EOF
  printf -- '---\nstatus: draft\n---\n' > "$IDEAS/_TEMPLATE/brief.md"
}

@test "idea-triage.sh: classifies GraphQL envelope into all six buckets and filters non-Ideas" {
  _seed_ideas
  cat > "$WORK/discussions.json" <<'EOF'
{
  "data": {
    "repository": {
      "discussions": {
        "nodes": [
          {"number": 229, "title": "💡 SpendComb — subscription watchdog", "url": "https://github.com/combsmith/incubator/discussions/229", "category": {"name": "Ideas"}, "labels": {"nodes": []}},
          {"number": 5, "title": "BlockVault — Minecraft world backup", "url": "https://github.com/combsmith/incubator/discussions/5", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "idea:approved"}, {"name": "needs-brief"}]}},
          {"number": 6, "title": "ContentTwin — AI social agent", "url": "https://github.com/combsmith/incubator/discussions/6", "category": {"name": "Ideas"}, "labels": {"nodes": []}},
          {"number": 96, "title": "💡 SlopGuard — slopsquatting defense", "url": "https://github.com/combsmith/incubator/discussions/96", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "idea:ripe"}]}},
          {"number": 98, "title": "💡 WorkflowLab — contract tests", "url": "https://github.com/combsmith/incubator/discussions/98", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "needs-brief"}]}},
          {"number": 101, "title": "Duplicate pitch", "url": "https://github.com/combsmith/incubator/discussions/101", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "idea:duplicate"}]}},
          {"number": 102, "title": "Graduated by label", "url": "https://github.com/combsmith/incubator/discussions/102", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "idea:graduated"}]}},
          {"number": 103, "title": "Parked by label", "url": "https://github.com/combsmith/incubator/discussions/103", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "idea:parked"}]}},
          {"number": 104, "title": "Raw brainstorm", "url": "https://github.com/combsmith/incubator/discussions/104", "category": {"name": "Ideas"}, "labels": {"nodes": [{"name": "enhancement"}]}},
          {"number": 209, "title": "DemandRadar — weekly signals", "url": "https://github.com/combsmith/incubator/discussions/209", "category": {"name": "General"}, "labels": {"nodes": []}}
        ]
      }
    }
  }
}
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/discussions.json" --ideas-dir "$IDEAS" --output "$WORK/queue.md"
  [ "$status" -eq 0 ]

  local content; content="$(cat "$WORK/queue.md")"
  [[ "$content" == *"🧭 Idea Promotion Queue"* ]]
  [[ "$content" == *"## Ripe"* ]]
  [[ "$content" == *"## Approved / In Package"* ]]
  [[ "$content" == *"## Graduated"* ]]
  [[ "$content" == *"## Parked"* ]]
  [[ "$content" == *"## Duplicates"* ]]
  [[ "$content" == *"## Untriaged"* ]]
  [[ "$content" != *"#209"* ]]

  # Verify section placement precisely
  awk '/^## Ripe/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#96'
  awk '/^## Ripe/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#98'
  awk '/^## Approved \/ In Package/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#5'
  awk '/^## Graduated/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#229'
  awk '/^## Graduated/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#102'
  awk '/^## Parked/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#6'
  awk '/^## Parked/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#103'
  awk '/^## Duplicates/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#101'
  awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' "$WORK/queue.md" | grep -q '#104'
}

@test "idea-triage.sh: accepts plain JSON array and matches slug-normalized lead title" {
  mkdir -p "$IDEAS/workflow-lab"
  printf -- '---\nartifact: brief\nstatus: final\n---\n' > "$IDEAS/workflow-lab/brief.md"
  cat > "$WORK/arr.json" <<'EOF'
[
  {"number": 98, "title": "💡 WorkflowLab — contract testing framework", "category": {"name": "Ideas"}, "labels": {"nodes": []}}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/arr.json" --ideas-dir "$IDEAS"
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" | awk '/^## Approved \/ In Package/{p=1;next} /^## /{p=0} p' | grep -q 'workflow-lab'
}

@test "idea-triage.sh: does not collide substring titles with existing package" {
  mkdir -p "$IDEAS/demand-radar"
  cat > "$IDEAS/demand-radar/brief.md" <<'EOF'
---
artifact: brief
status: final
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/44
EOF
  cat > "$WORK/sub.json" <<'EOF'
[
  {"number": 44, "title": "DemandRadar — discovery engine", "category": {"name": "Ideas"}, "labels": {"nodes": []}},
  {"number": 165, "title": "💡 DemandRadar dashboard on GitHub Pages — auto-refreshed URL", "category": {"name": "Ideas"}, "labels": {"nodes": []}}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/sub.json" --ideas-dir "$IDEAS"
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" | awk '/^## Approved \/ In Package/{p=1;next} /^## /{p=0} p' | grep -q '#44'
  printf '%s\n' "$output" | awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' | grep -q '#165'
}

@test "idea-triage.sh: upsert_discussion refuses Ideas category" {
  # shellcheck disable=SC1091
  source "$TRIAGE_SCRIPT"
  run _validate_upsert_category "Ideas"
  [ "$status" -ne 0 ]
  run _validate_upsert_category "ideas"
  [ "$status" -ne 0 ]
  run _validate_upsert_category "General"
  [ "$status" -eq 0 ]
}
