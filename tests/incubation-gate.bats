#!/usr/bin/env bats
# Unit tests for scripts/incubation-gate.sh — the structural completeness gate.
# Run: bats tests/incubation-gate.bats

setup() {
  REPO_ROOT="$(cd "$(dirname "$BATS_TEST_FILENAME")/.." && pwd)"
  SPEC="$REPO_ROOT/ideas/package-spec.json"
  export SPEC
  # shellcheck disable=SC1091
  source "$REPO_ROOT/scripts/incubation-gate.sh"
  WORK="$(mktemp -d)"
}
teardown() { rm -rf "${WORK:-}"; }

# Write a complete, gate-passing package into $WORK/<slug> from the templates,
# flipping each required artifact's status to `final` and filling placeholders.
_make_complete_pkg() {
  local dir="$WORK/demo"; mkdir -p "$dir"
  local file
  for file in $(jq -r '.required_artifacts[].file' "$SPEC"); do
    cp "$REPO_ROOT/ideas/_TEMPLATE/$file" "$dir/$file"
    # mark final + strip the literal placeholders the gate rejects
    sed -i.bak 's/^status: draft.*/status: final/' "$dir/$file"
    sed -i.bak 's/<Idea Title>/Demo/g; s/<slug>/demo/g; s/<YYYY-MM-DD>/2026-07-12/g; s/<who>/tester/g; s#<link>#https://example.com#g' "$dir/$file"
    rm -f "$dir/$file.bak"
  done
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

@test "fm_status: reads final from frontmatter" {
  printf -- '---\nstatus: final\n---\n# x\n' > "$WORK/a.md"
  [ "$(fm_status "$WORK/a.md")" = "final" ]
}

@test "fm_status: reads draft, ignores trailing comment" {
  printf -- '---\nstatus: draft   # draft | final\n---\n' > "$WORK/a.md"
  [ "$(fm_status "$WORK/a.md")" = "draft" ]
}

@test "fm_status: empty when no frontmatter" {
  printf -- '# no frontmatter\n' > "$WORK/a.md"
  [ -z "$(fm_status "$WORK/a.md")" ]
}

@test "has_section: matches header substring case-insensitively" {
  printf -- '## 1. Problem\ntext\n' > "$WORK/a.md"
  has_section "$WORK/a.md" "Problem"
}

@test "has_section: false when header absent" {
  printf -- '## Something else\n' > "$WORK/a.md"
  if has_section "$WORK/a.md" "Problem"; then
    return 1
  fi
}

@test "has_placeholder: detects the needs-discovery marker and angle placeholders" {
  printf -- 'TODO — needs discovery\n' > "$WORK/a.md"; has_placeholder "$WORK/a.md"
  printf -- 'slug is <slug>\n'        > "$WORK/b.md"; has_placeholder "$WORK/b.md"
  printf -- 'all filled in here\n'    > "$WORK/c.md"
  if has_placeholder "$WORK/c.md"; then
    return 1
  fi
}

@test "check_package: a fully-filled package passes (exit 0, COMPLETE)" {
  local dir; dir="$(_make_complete_pkg)"
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]
}

@test "check_package: missing artifact fails and is named" {
  local dir; dir="$(_make_complete_pkg)"
  rm "$dir/prd.md"
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"prd.md"* && "$output" == *"missing"* ]]
  [[ "$output" == *"INCOMPLETE ❌"* ]]
}

@test "check_package: a draft-status artifact fails the gate" {
  local dir; dir="$(_make_complete_pkg)"
  sed -i.bak 's/^status: final/status: draft/' "$dir/brief.md"
  rm -f "$dir/brief.md.bak"
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"brief.md"* && "$output" == *"draft"* ]]
}

@test "check_package: a leftover placeholder fails even when marked final" {
  local dir; dir="$(_make_complete_pkg)"
  printf -- '\nleftover <Idea Title>\n' >> "$dir/brief.md"
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"placeholder"* ]]
}

@test "main: exits non-zero and prints header when a package is incomplete" {
  local dir; dir="$(_make_complete_pkg)"
  rm "$dir/prd.md"
  run main "$dir"
  [ "$status" -ne 0 ]
  [[ "$output" == *"Incubation package gate"* ]]
}

@test "main: no args in scope exits 0 with a nothing-to-gate note" {
  run main
  [ "$status" -eq 0 ]
  [[ "$output" == *"nothing to gate"* ]]
}

@test "package-spec.json: is valid JSON and lists the four required artifacts" {
  run jq -e '.required_artifacts | map(.file) == ["brainstorm.md","market-research.md","brief.md","prd.md"]' "$SPEC"
  [ "$status" -eq 0 ]
}

@test "package-spec.json: declares parked and graduated terminal statuses" {
  run jq -e '.terminal_statuses == ["parked","graduated"]' "$SPEC"
  [ "$status" -eq 0 ]
}

@test "fm_field: reads quoted, single-quoted, and unquoted scalars and strips trailing comments" {
  cat > "$WORK/fm.md" <<'EOF'
---
artifact: brief
status: "parked"   # draft | final | parked | graduated
parked_reason: "Zero evidence (#6); awaiting interviews" # trailing note
graduated_repo: 'combsmith/spendcomb'
graduated_at: 2026-12-24 # release date
empty_val: ""
---
# Body
EOF
  [ "$(fm_field "$WORK/fm.md" "artifact")" = "brief" ]
  [ "$(fm_field "$WORK/fm.md" "status")" = "parked" ]
  [ "$(fm_field "$WORK/fm.md" "parked_reason")" = "Zero evidence (#6); awaiting interviews" ]
  [ "$(fm_field "$WORK/fm.md" "graduated_repo")" = "combsmith/spendcomb" ]
  [ "$(fm_field "$WORK/fm.md" "graduated_at")" = "2026-12-24" ]
  [ -z "$(fm_field "$WORK/fm.md" "empty_val")" ]
  [ -z "$(fm_field "$WORK/fm.md" "missing_key")" ]
}

@test "fm_field: empty when file missing or lacks frontmatter" {
  [ -z "$(fm_field "$WORK/nonexistent.md" "status")" ]
  printf -- '# No frontmatter\nstatus: final\n' > "$WORK/nofm.md"
  [ -z "$(fm_field "$WORK/nofm.md" "status")" ]
}

@test "check_package: valid parked package passes with PARKED banner" {
  local dir="$WORK/parked-ok"; mkdir -p "$dir"
  cat > "$dir/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Zero discovery evidence; awaiting interviews"
---
## Problem
Real problem statement.
## Target user
Small orgs.
## Recommendation
Park until interviews complete.
EOF
  cat > "$dir/market-research.md" <<'EOF'
---
artifact: market-research
status: parked
---
## Market signal
unknown — needs discovery
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PARKED ⏸️ (Zero discovery evidence; awaiting interviews)"* ]]
}

@test "check_package: parked package missing parked_reason fails" {
  local dir="$WORK/parked-noreason"; mkdir -p "$dir"
  cat > "$dir/brief.md" <<'EOF'
---
artifact: brief
status: parked
---
## Problem
Real problem statement.
## Target user
Small orgs.
## Recommendation
Park it.
EOF
  run check_package "$dir"
  [ "$status" -ne 0 ]
  [[ "$output" == *"parked_reason"* ]]
}

@test "check_package: parked package with leftover placeholder in sibling md fails" {
  local dir="$WORK/parked-ph"; mkdir -p "$dir"
  cat > "$dir/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Waiting on interviews"
---
## Problem
Real problem.
## Target user
Users.
## Recommendation
Park.
EOF
  printf -- 'TODO — needs discovery\n' > "$dir/ost.md"
  run check_package "$dir"
  [ "$status" -ne 0 ]
  [[ "$output" == *"ost.md"* && "$output" == *"placeholder"* ]]
}

@test "check_package: valid graduated package passes with GRADUATED banner" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/brief.md.new" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/demo
graduated_at: 2026-12-24
---
EOF
  awk 'NR==1 && $0=="---"{skip=1;next} skip && $0=="---"{skip=0;next} !skip{print}' "$dir/brief.md" >> "$dir/brief.md.new"
  mv "$dir/brief.md.new" "$dir/brief.md"
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"4/4 — GRADUATED 🎓 (combsmith/demo)"* ]]
}

@test "check_package: graduated package missing graduated_repo fails" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/brief.md.new" <<'EOF'
---
artifact: brief
status: graduated
graduated_at: 2026-12-24
---
EOF
  awk 'NR==1 && $0=="---"{skip=1;next} skip && $0=="---"{skip=0;next} !skip{print}' "$dir/brief.md" >> "$dir/brief.md.new"
  mv "$dir/brief.md.new" "$dir/brief.md"
  run check_package "$dir"
  [ "$status" -ne 0 ]
  [[ "$output" == *"graduated_repo"* ]]
}

@test "check_package: graduated package with invalid graduated_at fails" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/brief.md.new" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/demo
graduated_at: 2026-13-45
---
EOF
  awk 'NR==1 && $0=="---"{skip=1;next} skip && $0=="---"{skip=0;next} !skip{print}' "$dir/brief.md" >> "$dir/brief.md.new"
  mv "$dir/brief.md.new" "$dir/brief.md"
  run check_package "$dir"
  [ "$status" -ne 0 ]
  [[ "$output" == *"graduated_at"* ]]
}

@test "provenance guard: rejects uncited market sizing claim in market-research.md" {
  local dir; dir="$(_make_complete_pkg)"
  printf -- '\nThe TAM is $4.2B and growing fast.\n' >> "$dir/market-research.md"
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"market-research.md"* && "$output" == *"uncited market claim on line "* ]]
}

@test "provenance guard: rejects uncited percentage-of-users claim in brief.md" {
  local dir; dir="$(_make_complete_pkg)"
  printf -- '\nOver 62.5%% of developers abandon local scripts.\n' >> "$dir/brief.md"
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"brief.md"* && "$output" == *"uncited market claim on line "* ]]
}

@test "provenance guard: allows cited claims and ignores fenced code blocks and headings" {
  local dir; dir="$(_make_complete_pkg)"
  cat >> "$dir/market-research.md" <<'EOF'

## $10B market heading ignored
The segment is $4.2 billion (https://example.com/report).
Roughly 30% of developers need this [ASSUMPTION].
Around $150M in spend [record: disc-44].
About 12% of orgs reported pain [deep-dive: mood-tracker].
Size is $25M per [analyst note](https://example.com/note).
Market cap is $900K — unknown — needs discovery.
```text
Unchecked $99 billion example and 99% of users inside code fence.
```
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]
}

@test "fm_field: decodes doubled apostrophe in single-quoted scalar" {
  printf -- "---\nparked_reason: 'It''s parked'\n---\n" > "$WORK/q.md"
  [ "$(fm_field "$WORK/q.md" "parked_reason")" = "It's parked" ]
}

@test "_is_valid_repo: rejects dot-only owner/repo segments" {
  run _is_valid_repo "../evil"; [ "$status" -ne 0 ]
  run _is_valid_repo "./demo"; [ "$status" -ne 0 ]
  run _is_valid_repo "combsmith/.."; [ "$status" -ne 0 ]
  run _is_valid_repo "combsmith/demo.app"; [ "$status" -eq 0 ]
}

@test "fm_field ignores indented nested keys and returns the top-level value" {
  f="$BATS_TEST_TMPDIR/brief.md"
  printf -- '---\nmetadata:\n  status: draft\nstatus: final\n---\nbody\n' > "$f"
  source "$BATS_TEST_DIRNAME/../scripts/incubation-gate.sh"
  run fm_field "$f" status
  [ "$output" = "final" ]
}

@test "tier-3 PRD gate: rejects fewer than 3 unique FR-<N> IDs" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Deliver value.
## Target User
Developers.
## Functional Requirements
- FR-1: First requirement (must)
- FR-1: Repeated FR-1 again (should)
- FR-2: Second requirement (could)
## Success Metrics
- Latency < 200ms and 99% uptime.
## Scope & Non-Goals
Non-goals: hosted UI.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"prd.md"* && "$output" == *"FR-"* ]]
}

@test "tier-3 PRD gate: rejects missing priority markers and ignores non-word substrings" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Deliver mustard over the shoulder.
## Target User
Teams running P10 servers.
## Functional Requirements
- FR-1: First requirement
- FR-2: Second requirement
- FR-3: Third requirement
## Success Metrics
- Adopt >= 3 teams.
## Scope & Non-Goals
Out of scope: billing.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"prd.md"* && "$output" == *"priority"* ]]
}

@test "tier-3 PRD gate: rejects unquantified Success Metrics section and bare blockquotes" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Deliver value with 100% focus outside metrics.
## Target User
Developers.
## Functional Requirements
- FR-1,FR-2,FR-3 (must)
## Success Metrics
> qualitative note only
- Users report satisfaction.
## Scope & Non-Goals
Non-goals: enterprise SSO.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"prd.md"* && "$output" == *"Metrics"* ]]
}

@test "tier-3 PRD gate: rejects missing Non-Goals / Out of Scope" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Deliver value.
## Target User
Developers.
## Functional Requirements
- FR-1: One (P0)
- FR-2: Two (P1)
- FR-3: Three (P2)
## Success Metrics
- Error rate < 1%.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"prd.md"* && "$output" == *"Non-Goals"* ]]
}

@test "tier-3 PRD gate: ignores template HTML comments and fenced code blocks" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
<!-- FR-1, FR-2, FR-3 must Non-Goals -->
## Vision
Deliver value.
## Target User
Developers.
## Functional Requirements
```text
FR-1 FR-2 FR-3 must
```
## Success Metrics
```text
100% >= 5
```
## Summary
No real requirements here.
<!-- Out of Scope -->
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"prd.md"* && "$output" == *"FR-"* ]]
}

@test "tier-3 PRD gate: accepts adjacent FR IDs, numbered Success Metrics, and Out of Scope text" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Deliver value.
## Target User
Developers.
## Functional Requirements
Covers FR-1,FR-2,FR-3.
Priority: P2.
## 8. Success Metrics
- At least 3 of 5 interviews confirm the pain.
## Notes
**Out of Scope:** mobile builds.
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]
}

@test "tier-3 PRD gate: enforced on graduated packages and skipped on parked packages" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/brief.md.new" <<'EOF'
---
artifact: brief
status: graduated
graduated_repo: combsmith/demo
graduated_at: 2026-12-26
---
EOF
  awk 'NR==1 && $0=="---"{skip=1;next} skip && $0=="---"{skip=0;next} !skip{print}' "$dir/brief.md" >> "$dir/brief.md.new"
  mv "$dir/brief.md.new" "$dir/brief.md"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
V.
## Target User
U.
## Functional Requirements
- FR-1: Only one (must)
## Success Metrics
- 100% pass.
## Non-Goals
None.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"GRADUATED (INCOMPLETE)"* && "$output" == *"FR-"* ]]

  local pdir="$WORK/parked-tier3"; mkdir -p "$pdir"
  cat > "$pdir/brief.md" <<'EOF'
---
artifact: brief
status: parked
parked_reason: "Paused before PRD"
---
## Problem
Pain.
## Target user
Users.
## Recommendation
Park.
EOF
  cat > "$pdir/prd.md" <<'EOF'
---
artifact: prd
status: draft
---
## Vision
Incomplete PRD allowed when parked.
EOF
  run check_package "$pdir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PARKED ⏸️"* ]]
}

@test "tier-3 PRD gate: does not treat inline backtick HTML comment tokens as unclosed comments" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Sanitize untrusted input.
## Target User
Maintainers.
## Functional Requirements
- FR-1: Strip unclosed (`<!--` to EOF) markers (`must`)
- FR-2: Normalize Unicode (`should`)
- FR-3: Audit logs (`could`)
## Success Metrics
- Recall >= 95%.
## Scope & Non-Goals
Out of scope: runtime sandboxing.
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]
}

@test "incubation-gate.sh: fails closed when jq is missing from PATH" {
  local dir; dir="$(_make_complete_pkg)"
  local nojq="$WORK/no-jq"
  mkdir -p "$nojq"
  local tool target
  for tool in basename dirname awk grep find sort; do
    target="$(command -v "$tool")"
    ln -s "$target" "$nojq/$tool"
  done
  run env PATH="$nojq" /bin/bash "$REPO_ROOT/scripts/incubation-gate.sh" "$dir"
  [ "$status" -ne 0 ]
  [[ "$output" == *"jq is required"* ]]
}

@test "tier-3 PRD gate: strips YAML frontmatter so frontmatter keys cannot satisfy checks" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
notes: "FR-1 FR-2 FR-3 must non-goals"
---
## Vision
Deliver value.
## Target User
Developers.
## Functional Requirements
No IDs or priorities in body.
## Success Metrics
- 100% pass.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"FR-"* && "$output" == *"priority"* && "$output" == *"Non-Goals"* ]]
}

@test "tier-3 PRD gate: handles multi-backtick inline spans containing HTML comment markers" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Document ``<!--`` safely.
## Target User
Maintainers.
## Functional Requirements
- FR-1: Parse ``<!--`` delimiters (must)
- FR-2: Validate nested `` `<!--` `` spans (should)
- FR-3: Audit results (could)
## Success Metrics
- Recall >= 99%.
## Scope & Non-Goals
Out of scope: runtime sandboxing.
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]
}

@test "tier-3 PRD gate: respects fence length and ignores backtick lines with trailing backticks" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Test fence tracking.
## Target User
Maintainers.
## Functional Requirements
````markdown
```text
FR-1 FR-2 FR-3 must
```
````
```inline``` FR-1 (must)
- FR-2: Real second requirement
- FR-3: Real third requirement
## Success Metrics
- Pass rate >= 95%.
## Scope & Non-Goals
Out of scope: mobile app.
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]

  # Ensure FR IDs trapped inside a 4-backtick block containing inner ``` are NOT counted
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Test nested fence isolation.
## Target User
Maintainers.
## Functional Requirements
````markdown
```text
inside inner fence
```
- FR-1: Trapped (must)
- FR-2: Trapped (should)
- FR-3: Trapped (could)
````
## Success Metrics
- Pass rate >= 95%.
## Scope & Non-Goals
Out of scope: mobile app.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"FR-"* ]]
}

@test "tier-3 PRD gate: preserves outer metrics_lvl across Metrics subheadings and requires digits" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Test subheading tracking.
## Target User
Maintainers.
## Functional Requirements
- FR-1: One (must)
- FR-2: Two (should)
- FR-3: Three (could)
## Success Metrics
### Primary Metrics
Qualitative overview only.
### Guardrails
- Zero regressions: 0 failures.
## Scope & Non-Goals
Out of scope: SaaS hosting.
EOF
  run check_package "$dir"
  [ "$status" -eq 0 ]
  [[ "$output" == *"COMPLETE ✅"* ]]

  # Qualitative arrow/url prose without digits must fail
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Test qualitative metrics rejection.
## Target User
Maintainers.
## Functional Requirements
- FR-1: One (must)
- FR-2: Two (should)
- FR-3: Three (could)
## Success Metrics
- Faster triage -> happier team (see <url>).
## Scope & Non-Goals
Out of scope: SaaS hosting.
EOF
  run check_package "$dir"
  [ "$status" -eq 1 ]
  [[ "$output" == *"Metrics"* ]]
}

@test "tier-3 PRD gate: accepts plain '## Metrics' heading and rejects '## Asymmetrics'" {
  local dir; dir="$(_make_complete_pkg)"
  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Test plain Metrics heading.
## Target User
Maintainers.
## Functional Requirements
- FR-1: One (must)
- FR-2: Two (should)
- FR-3: Three (could)
## Metrics
- Latency p95 < 100ms.
## Scope & Non-Goals
Out of scope: SaaS hosting.
EOF
  run check_prd_quality "$dir/prd.md"
  [ "$status" -eq 0 ]

  cat > "$dir/prd.md" <<'EOF'
---
artifact: prd
status: final
---
## Vision
Test non-metrics heading rejection.
## Target User
Maintainers.
## Functional Requirements
- FR-1: One (must)
- FR-2: Two (should)
- FR-3: Three (could)
## Asymmetrics
- Latency p95 < 100ms.
## Scope & Non-Goals
Out of scope: SaaS hosting.
EOF
  run check_prd_quality "$dir/prd.md"
  [ "$status" -eq 1 ]
  [[ "$output" == *"Metrics"* ]]
}
