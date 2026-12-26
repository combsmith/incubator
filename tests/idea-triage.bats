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

@test "idea-triage.sh: escapes literal pipes with a single backslash" {
  mkdir -p "$IDEAS/pipe-parked"
  cat > "$IDEAS/pipe-parked/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Cost | timeline"
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/202
EOF
  cat > "$WORK/pipes.json" <<'EOF'
[
  {"number": 201, "title": "Green runner | new", "category": {"name": "Ideas"}, "labels": {"nodes": []}},
  {"number": 202, "title": "PipeParked — reason test", "category": {"name": "Ideas"}, "labels": {"nodes": []}}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/pipes.json" --ideas-dir "$IDEAS"
  [ "$status" -eq 0 ]
  [[ "$output" == *'Green runner \| new'* ]]
  [[ "$output" != *'Green runner \\| new'* ]]
  [[ "$output" == *'Cost \| timeline'* ]]
  [[ "$output" != *'Cost \\| timeline'* ]]
}

@test "idea-triage.sh: handles flat string label arrays and empty/missing labels" {
  cat > "$WORK/flat.json" <<'EOF'
[
  {"number": 99, "title": "FlatLabelIdea", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 100, "title": "EmptyLabelsObj", "category": {"name": "Ideas"}, "labels": {}},
  {"number": 101, "title": "MissingLabels", "category": {"name": "Ideas"}}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/flat.json" --ideas-dir "$IDEAS"
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" | awk '/^## Ripe/{p=1;next} /^## /{p=0} p' | grep -q '#99'
  printf '%s\n' "$output" | awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' | grep -q '#100'
  printf '%s\n' "$output" | awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' | grep -q '#101'
}

@test "idea-triage.sh: matches open incubate/* PRs and excludes them from Ripe" {
  mkdir -p "$IDEAS/worldchest"
  cat > "$IDEAS/worldchest/brief.md" <<'EOF'
---
artifact: brief
status: final
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/5
EOF
  cat > "$WORK/disc_prs.json" <<'EOF'
[
  {"number": 5, "title": "BlockVault — Minecraft backup", "url": "https://github.com/combsmith/incubator/discussions/5", "category": {"name": "Ideas"}, "labels": ["idea:approved"]},
  {"number": 96, "title": "💡 SlopGuard — slopsquatting defense", "url": "https://github.com/combsmith/incubator/discussions/96", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 98, "title": "💡 WorkflowLab — contract tests", "url": "https://github.com/combsmith/incubator/discussions/98", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 115, "title": "💡 AgentFirewall — prompt injection", "url": "https://github.com/combsmith/incubator/discussions/115", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 156, "title": "💡 DepPhantom — duplicate ref", "url": "https://github.com/combsmith/incubator/discussions/156", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 227, "title": "💡 PhotoSpool (icloud-nas-bridge) — backup", "url": "https://github.com/combsmith/incubator/discussions/227", "category": {"name": "Ideas"}, "labels": ["idea:approved", "idea:graduated"]},
  {"number": 239, "title": "💡 LedgerComb — extractor", "url": "https://github.com/combsmith/incubator/discussions/239", "category": {"name": "Ideas"}, "labels": []},
  {"number": 299, "title": "💡 OnboardSample — onboard branch", "url": "https://github.com/combsmith/incubator/discussions/299", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 300, "title": "💡 NonIncubatePR — stays ripe", "url": "https://github.com/combsmith/incubator/discussions/300", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]}
]
EOF
  cat > "$WORK/prs.json" <<'EOF'
[
  {"number": 244, "headRefName": "feat/lifecycle-hygiene", "title": "feat: hygiene (#300)", "url": "https://github.com/combsmith/incubator/pull/244"},
  {"number": 243, "headRefName": "incubate/agent-firewall", "title": "feat(agent-firewall): complete 4/4 (#115)", "url": "https://github.com/combsmith/incubator/pull/243"},
  {"number": 242, "headRefName": "incubate/slopguard", "title": "feat(slopguard): complete 4/4 (discussions #96, #156)", "url": "https://github.com/combsmith/incubator/pull/242"},
  {"number": 241, "headRefName": "incubate/workflow-lab", "title": "feat(workflow-lab): complete 4/4 (Discussion #98)", "url": "https://github.com/combsmith/incubator/pull/241"},
  {"number": 240, "headRefName": "incubate/ledgercomb", "title": "feat(ledgercomb): complete 4/4 package", "url": "https://github.com/combsmith/incubator/pull/240"},
  {"number": 228, "headRefName": "incubate/photo-spool-icloud-nas-bridge", "title": "brief(photo-spool): draft (discussion #227)", "url": "https://github.com/combsmith/incubator/pull/228"},
  {"number": 249, "headRefName": "onboard/onboard-sample", "title": "onboard(incubator): add OnboardSample", "url": "https://github.com/combsmith/incubator/pull/249"},
  {"number": 250, "headRefName": "incubate/worldchest", "title": "chore(worldchest): update (#5)", "url": "https://github.com/combsmith/incubator/pull/250"}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/disc_prs.json" --prs-input "$WORK/prs.json" --ideas-dir "$IDEAS" --output "$WORK/q_prs.md"
  [ "$status" -eq 0 ]

  local ripe approved graduated untriaged
  ripe="$(awk '/^## Ripe/{p=1;next} /^## /{p=0} p' "$WORK/q_prs.md")"
  approved="$(awk '/^## Approved \/ In Package/{p=1;next} /^## /{p=0} p' "$WORK/q_prs.md")"
  graduated="$(awk '/^## Graduated/{p=1;next} /^## /{p=0} p' "$WORK/q_prs.md")"
  untriaged="$(awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' "$WORK/q_prs.md")"

  [[ "$ripe" == *"#300"* ]]
  [[ "$ripe" != *"#96"* && "$ripe" != *"#98"* && "$ripe" != *"#115"* && "$ripe" != *"#156"* && "$ripe" != *"#299"* ]]
  [[ "$approved" == *"#299"* && "$approved" == *"[Open PR #249](https://github.com/combsmith/incubator/pull/249)"* ]]
  [[ "$untriaged" != *"#239"* ]]

  [[ "$approved" == *"#96"* && "$approved" == *"[Open PR #242](https://github.com/combsmith/incubator/pull/242)"* ]]
  [[ "$approved" == *"#156"* ]]
  [[ "$approved" == *"#98"* && "$approved" == *"[Open PR #241](https://github.com/combsmith/incubator/pull/241)"* ]]
  [[ "$approved" == *"#115"* && "$approved" == *"[Open PR #243](https://github.com/combsmith/incubator/pull/243)"* ]]
  [[ "$approved" == *"#239"* && "$approved" == *"[Open PR #240](https://github.com/combsmith/incubator/pull/240)"* ]]
  [[ "$approved" == *"Open PR #242 (do not re-brief)"* ]]
  [[ "$approved" == *"ideas/worldchest/brief.md (1/4)"* ]]
  [[ "$approved" != *"#250"* ]]

  [[ "$graduated" == *"#227"* && "$graduated" == *"[Open PR #228](https://github.com/combsmith/incubator/pull/228)"* ]]

  # Without --prs-input, --input defaults PRs to []
  run bash "$TRIAGE_SCRIPT" --input "$WORK/disc_prs.json" --ideas-dir "$IDEAS"
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" | awk '/^## Ripe/{p=1;next} /^## /{p=0} p' | grep -q '#96'
}

@test "idea-triage.sh: slug fallback skips packages and PRs bound to another discussion" {
  mkdir -p "$IDEAS/spendcomb"
  cat > "$IDEAS/spendcomb/brief.md" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/spendcomb
graduated_at: 2026-12-24
---
- **Source Discussion:** https://github.com/combsmith/incubator/discussions/229
EOF
  cat > "$WORK/bound_disc.json" <<'EOF'
[
  {"number": 229, "title": "💡 SpendComb — subscription watchdog", "url": "https://github.com/combsmith/incubator/discussions/229", "category": {"name": "Ideas"}, "labels": []},
  {"number": 310, "title": "💡 SpendComb — v2 enterprise pivot", "url": "https://github.com/combsmith/incubator/discussions/310", "category": {"name": "Ideas"}, "labels": []},
  {"number": 96, "title": "💡 SlopGuard — slopsquatting defense", "url": "https://github.com/combsmith/incubator/discussions/96", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 311, "title": "💡 SlopGuard — browser extension", "url": "https://github.com/combsmith/incubator/discussions/311", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]}
]
EOF
  cat > "$WORK/bound_prs.json" <<'EOF'
[
  {"number": 242, "headRefName": "incubate/slopguard", "title": "feat(slopguard): complete 4/4 (#96)", "url": "https://github.com/combsmith/incubator/pull/242"}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/bound_disc.json" --prs-input "$WORK/bound_prs.json" --ideas-dir "$IDEAS" --output "$WORK/q_bound.md"
  [ "$status" -eq 0 ]

  local ripe approved graduated untriaged
  ripe="$(awk '/^## Ripe/{p=1;next} /^## /{p=0} p' "$WORK/q_bound.md")"
  approved="$(awk '/^## Approved \/ In Package/{p=1;next} /^## /{p=0} p' "$WORK/q_bound.md")"
  graduated="$(awk '/^## Graduated/{p=1;next} /^## /{p=0} p' "$WORK/q_bound.md")"
  untriaged="$(awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' "$WORK/q_bound.md")"

  [[ "$graduated" == *"#229"* && "$graduated" != *"#310"* ]]
  [[ "$untriaged" == *"#310"* ]]
  [[ "$approved" == *"#96"* && "$approved" == *"[Open PR #242]"* && "$approved" != *"#311"* ]]
  [[ "$ripe" == *"#311"* && "$ripe" != *"#96"* ]]
}

@test "idea-triage.sh: extracts all #num and /discussions/num tokens intersected with open Ideas" {
  cat > "$WORK/tok_disc.json" <<'EOF'
[
  {"number": 5, "title": "💡 Alpha — unrelated title", "url": "https://github.com/combsmith/incubator/discussions/5", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 96, "title": "💡 Beta — unrelated title", "url": "https://github.com/combsmith/incubator/discussions/96", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 156, "title": "💡 Gamma — unrelated title", "url": "https://github.com/combsmith/incubator/discussions/156", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 170, "title": "💡 Delta — unrelated title", "url": "https://github.com/combsmith/incubator/discussions/170", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 171, "title": "💡 Epsilon — unrelated title", "url": "https://github.com/combsmith/incubator/discussions/171", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 227, "title": "💡 Zeta — unrelated title", "url": "https://github.com/combsmith/incubator/discussions/227", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]},
  {"number": 99, "title": "💡 Unmatched — word boundary test", "url": "https://github.com/combsmith/incubator/discussions/99", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]}
]
EOF
  cat > "$WORK/tok_prs.json" <<'EOF'
[
  {"number": 301, "headRefName": "incubate/pkg-a", "title": "feat: bundle (#96, #156)", "url": "https://github.com/combsmith/incubator/pull/301"},
  {"number": 302, "headRefName": "incubate/pkg-b", "title": "feat: pair (discussions #170 and #171)", "url": "https://github.com/combsmith/incubator/pull/302"},
  {"number": 303, "headRefName": "incubate/pkg-c", "title": "brief: draft for #5", "url": "https://github.com/combsmith/incubator/pull/303"},
  {"number": 304, "headRefName": "incubate/pkg-d", "title": "brief: refs https://github.com/combsmith/incubator/discussions/227", "url": "https://github.com/combsmith/incubator/pull/304"},
  {"number": 305, "headRefName": "incubate/pkg-e", "title": "feat: C#99 not a discussion ref", "url": "https://github.com/combsmith/incubator/pull/305"}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/tok_disc.json" --prs-input "$WORK/tok_prs.json" --ideas-dir "$IDEAS" --output "$WORK/q_tok.md"
  [ "$status" -eq 0 ]

  local ripe approved
  ripe="$(awk '/^## Ripe/{p=1;next} /^## /{p=0} p' "$WORK/q_tok.md")"
  approved="$(awk '/^## Approved \/ In Package/{p=1;next} /^## /{p=0} p' "$WORK/q_tok.md")"

  for n in 5 96 156 170 171 227; do
    [[ "$ripe" != *"#${n}]"* ]]
    [[ "$approved" == *"[#${n}]"* ]]
  done
  [[ "$approved" == *"[Open PR #301]"* ]]
  [[ "$approved" == *"[Open PR #302]"* ]]
  [[ "$approved" == *"[Open PR #303]"* ]]
  [[ "$approved" == *"[Open PR #304]"* ]]
  [[ "$ripe" == *"[#99]"* ]]
  [[ "$approved" != *"#305"* ]]
}

@test "idea-triage.sh: handles concatenated paginate arrays, nullable nodes, and >132 KiB bodies" {
  local pad
  pad="$(printf '%*s' 140000 '' | tr ' ' 'x')"
  cat > "$WORK/large.json" <<EOF
[
  null,
  {"number": 11, "title": "FirstPageIdea — large body", "body": "$pad", "category": {"name": "Ideas"}, "labels": ["idea:ripe"]}
]
[
  {"number": 12, "title": null, "category": {"name": "Ideas"}, "labels": []}
]
EOF
  run bash "$TRIAGE_SCRIPT" --input "$WORK/large.json" --ideas-dir "$IDEAS" --output "$WORK/q_large.md"
  [ "$status" -eq 0 ]
  awk '/^## Ripe/{p=1;next} /^## /{p=0} p' "$WORK/q_large.md" | grep -q '#11'
  awk '/^## Untriaged/{p=1;next} /^## /{p=0} p' "$WORK/q_large.md" | grep -q '#12'
}

@test "idea-triage.sh: _upsert_discussion uses states:[OPEN] for update, create, and propagates GraphQL errors" {
  mkdir -p "$WORK/bin"
  cat > "$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
args="$*"
printf '%s\n' "$args" >> "$GH_LOG"

case "$GH_MODE" in
  error)
    echo "gh: Bad credentials (HTTP 401)" >&2
    exit 1
    ;;
  update)
    if [[ "$args" == *"discussionCategories"* ]]; then
      printf '%s\n' '{"data":{"repository":{"id":"R_1","discussionCategories":{"nodes":[{"id":"C_ideas","name":"Ideas","slug":"ideas"},{"id":"C_gen","name":"General","slug":"general"}]}}}}'
    elif [[ "$args" == *"discussions(first:100"* ]]; then
      if [[ "$args" != *"states:[OPEN]"* ]]; then
        echo "missing states:[OPEN]" >&2
        exit 99
      fi
      printf '%s\n' '{"data":{"repository":{"discussions":{"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[{"id":"D_open","title":"🧭 Idea Promotion Queue"}]}}}}'
    elif [[ "$args" == *"updateDiscussion"* ]]; then
      printf '%s\n' '{"data":{"updateDiscussion":{"discussion":{"url":"https://github.com/combsmith/incubator/discussions/401"}}}}'
    else
      echo "unexpected query: $args" >&2
      exit 98
    fi
    ;;
  create)
    if [[ "$args" == *"discussionCategories"* ]]; then
      printf '%s\n' '{"data":{"repository":{"id":"R_1","discussionCategories":{"nodes":[null,{"id":"C_other","name":"Other","slug":null},{"id":"C_gen","name":"General","slug":"general"}]}}}}'
    elif [[ "$args" == *"discussions(first:100"* ]]; then
      if [[ "$args" != *"states:[OPEN]"* ]]; then
        echo "missing states:[OPEN]" >&2
        exit 99
      fi
      printf '%s\n' '{"data":{"repository":{"discussions":{"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[]}}}}'
    elif [[ "$args" == *"createDiscussion"* ]]; then
      printf '%s\n' '{"data":{"createDiscussion":{"discussion":{"url":"https://github.com/combsmith/incubator/discussions/402"}}}}'
    else
      echo "unexpected query: $args" >&2
      exit 98
    fi
    ;;
esac
EOF
  chmod +x "$WORK/bin/gh"

  # shellcheck disable=SC1091
  source "$TRIAGE_SCRIPT"
  export PATH="$WORK/bin:$PATH"
  export GH_LOG="$WORK/gh.log"

  # Update existing open queue discussion
  : > "$GH_LOG"
  GH_MODE=update run _upsert_discussion "combsmith/incubator" "body text"
  [ "$status" -eq 0 ]
  [ "$output" = "https://github.com/combsmith/incubator/discussions/401" ]
  grep -q 'states:\[OPEN\]' "$GH_LOG"
  grep -q 'updateDiscussion' "$GH_LOG"
  grep -q 'D_open' "$GH_LOG"

  # Create when no open queue discussion matches (also tolerates null node/slug in categories)
  : > "$GH_LOG"
  GH_MODE=create run _upsert_discussion "combsmith/incubator" "body text"
  [ "$status" -eq 0 ]
  [ "$output" = "https://github.com/combsmith/incubator/discussions/402" ]
  grep -q 'states:\[OPEN\]' "$GH_LOG"
  grep -q 'createDiscussion' "$GH_LOG"
  grep -q 'C_gen' "$GH_LOG"

  # Error propagation without misleading missing-category message
  : > "$GH_LOG"
  GH_MODE=error run _upsert_discussion "combsmith/incubator" "body text"
  [ "$status" -ne 0 ]
  [[ "$output" == *"Bad credentials"* ]]
  [[ "$output" != *"could not find 'General' discussion category"* ]]
}
