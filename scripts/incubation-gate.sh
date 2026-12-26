#!/usr/bin/env bash
set -uo pipefail
# incubation-gate.sh — structural and provenance gate for an incubation idea package.
#
# Reads ideas/package-spec.json and checks that each ideas/<slug>/ directory
# contains every required artifact, each marked `status: final` in its
# frontmatter, carrying its required section headers, with no leftover template
# placeholders, and with Tier-2 provenance checks on market-sizing claims in
# market-research.md and brief.md. Also supports terminal states (`parked` and
# `graduated`) declared on brief.md.
#
# Usage:
#   scripts/incubation-gate.sh ideas/content-twin [ideas/<slug> ...]
#   scripts/incubation-gate.sh --all      # every ideas/<slug> except _TEMPLATE
#
# Env:
#   SPEC   override path to package-spec.json (default: <repo>/ideas/package-spec.json)
#
# Helpers are sourced by tests/incubation-gate.bats, graduate-idea.sh, and idea-triage.sh.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SPEC="${SPEC:-$REPO_ROOT/ideas/package-spec.json}"

# fm_field <file> <key> — echo a frontmatter scalar value (strips surrounding quotes
# and trailing YAML comments; empty if missing or no frontmatter).
fm_field() {
  local f="$1" key="$2"
  [[ -f "$f" ]] || return 0
  awk -v key="$key" '
    { sub(/\r$/, "") }
    NR==1 && $0=="---" { infm=1; next }
    infm && $0=="---" { exit }
    infm && match($0, "^" key "[[:space:]]*:") {
      val = substr($0, RSTART + RLENGTH)
      sub(/^[[:space:]]+/, "", val)
      first = substr(val, 1, 1)
      if (first == "\"" || first == "'"'"'" || first == "`") {
        q = first
        rest = substr(val, 2)
        out = ""
        for (i = 1; i <= length(rest); i++) {
          c = substr(rest, i, 1)
          if (q == "\"" && c == "\\" && i < length(rest)) {
            out = out substr(rest, i + 1, 1)
            i++
          } else if (q == "'"'"'" && c == q && substr(rest, i + 1, 1) == q) {
            out = out q
            i++
          } else if (c == q) {
            break
          } else {
            out = out c
          }
        }
        print out
      } else {
        sub(/[[:space:]]+#.*$/, "", val)
        sub(/^#.*$/, "", val)
        sub(/[[:space:]]+$/, "", val)
        print val
      }
      exit
    }
  ' "$f"
  return 0
}

# fm_status <file> — echo the frontmatter `status:` value (empty if none/no file).
fm_status() {
  fm_field "$1" "status"
}

# has_section <file> <needle> — true if a markdown header line contains <needle>
# (case-insensitive, fixed-string so section names may contain regex metachars).
has_section() {
  local file="$1" needle="$2"
  grep -E '^#{1,6}[[:space:]]' "$file" 2>/dev/null | grep -qiF "$needle"
  return "$?"
}

# has_placeholder <file> — true if unfilled template placeholders remain.
has_placeholder() {
  local file="$1"
  grep -qE 'TODO — needs discovery|TODO: needs discovery|<Idea Title>|<slug>|<YYYY-MM-DD>|<who>|<link>' "$file" 2>/dev/null
  return "$?"
}

# find_uncited_claim <file> — Tier-2 provenance guard. Scans non-code-fence,
# non-heading lines for quantitative market-sizing claims lacking a citation or
# explicit assumption/discovery marker. Echoes "<line>:<text>" and returns 0 if
# an uncited claim is found; returns 1 when clean.
find_uncited_claim() {
  local file="$1"
  [[ -f "$file" ]] || return 1
  local match
  match="$(awk '
    { sub(/\r$/, "") }
    /^[[:space:]]?[[:space:]]?[[:space:]]?(```|~~~)/ { infence = !infence; next }
    infence { next }
    /^[[:space:]]*##?#?#?#?#?[[:space:]]/ { next }
    {
      low = tolower($0)
      if (low ~ /(\$[0-9][0-9,]*(\.[0-9]+)?[[:space:]]*(billion|million|trillion|bn|b|m|k)([^a-z0-9]|$)|[0-9]+(\.[0-9]+)?%[[:space:]]+of[[:space:]]+(users|developers|orgs|organizations|companies|subscribers|parents|players|teams|repos|repositories)([^a-z0-9]|$))/) {
        if (index(low, "https://") == 0 &&
            index(low, "[assumption") == 0 &&
            index(low, "[record:") == 0 &&
            index(low, "[deep-dive:") == 0 &&
            index(low, "unknown — needs discovery") == 0 &&
            index(low, "](") == 0) {
          print NR ":" $0
          found = 1
          exit
        }
      }
    }
    END { exit (found ? 0 : 1) }
  ' "$file")"
  local rc=$?
  if [[ "$rc" -eq 0 && -n "$match" ]]; then
    printf '%s\n' "$match"
    return 0
  fi
  return 1
}

# check_prd_quality <file> — Tier-3 BMAD PRD content-quality gate.
# Enforces on prd.md in `final` and `graduated` packages:
#   (a) >= 3 unique FR-<N> functional requirement IDs
#   (b) explicit priority marker (must/should/could or P0/P1/P2, case-insensitive)
#   (c) quantifiable target in a Metrics / Success Metrics section
#   (d) explicit Non-Goals or Out of Scope section/text
# Fenced code blocks and HTML comments are stripped before checking.
# Echoes failure summary and returns 1 on failure; returns 0 when compliant.
check_prd_quality() {
  local file="$1"
  [[ -f "$file" ]] || { echo "Tier-3 PRD check failed: missing file"; return 1; }
  local err
  err="$(awk '
    {
      sub(/\r$/, "")
      if (NR == 1 && $0 == "---") {
        infm = 1
        next
      }
      if (infm) {
        if ($0 == "---") infm = 0
        next
      }
      if (!incomment && infence) {
        if (match($0, /^[[:space:]]?[[:space:]]?[[:space:]]?[`]+/) || match($0, /^[[:space:]]?[[:space:]]?[[:space:]]?[~]+/)) {
          run = substr($0, RSTART, RLENGTH)
          sub(/^[[:space:]]+/, "", run)
          ch = substr(run, 1, 1)
          rlen = length(run)
          tail = substr($0, RSTART + RLENGTH)
          if (ch == fence_char && rlen >= fence_len && tail ~ /^[[:space:]]*$/) {
            infence = 0
            fence_char = ""
            fence_len = 0
          }
        }
        next
      }
      if (!incomment && !infence) {
        if (match($0, /^[[:space:]]?[[:space:]]?[[:space:]]?[`]+/) || match($0, /^[[:space:]]?[[:space:]]?[[:space:]]?[~]+/)) {
          run = substr($0, RSTART, RLENGTH)
          sub(/^[[:space:]]+/, "", run)
          ch = substr(run, 1, 1)
          rlen = length(run)
          tail = substr($0, RSTART + RLENGTH)
          if (rlen >= 3 && (ch == "~" || index(tail, "`") == 0)) {
            infence = 1
            fence_char = ch
            fence_len = rlen
            next
          }
        }
      }
      line = $0
      out = ""
      while (length(line) > 0) {
        if (incomment) {
          endp = index(line, "-->")
          if (endp == 0) { line = ""; break }
          line = substr(line, endp + 3)
          incomment = 0
        } else {
          startp = index(line, "<!--")
          btp = index(line, "`")
          if (btp > 0 && (startp == 0 || btp < startp)) {
            blen = 0
            while (substr(line, btp + blen, 1) == "`") blen++
            rest = substr(line, btp + blen)
            found_close = 0
            search = rest
            prefix = ""
            while ((cpos = index(search, "`")) > 0) {
              clen = 0
              while (substr(search, cpos + clen, 1) == "`") clen++
              if (clen == blen) {
                out = out substr(line, 1, btp - 1) substr(line, btp, blen) prefix substr(search, 1, cpos + clen - 1)
                line = substr(search, cpos + clen)
                found_close = 1
                break
              }
              prefix = prefix substr(search, 1, cpos + clen - 1)
              search = substr(search, cpos + clen)
            }
            if (!found_close) {
              out = out substr(line, 1, btp + blen - 1)
              line = rest
            }
          } else if (startp == 0) {
            out = out line
            line = ""
            break
          } else {
            out = out substr(line, 1, startp - 1) " "
            line = substr(line, startp + 4)
            incomment = 1
          }
        }
      }
      print out
    }
  ' "$file" | awk '
    {
      low = tolower($0)

      # (a) Unique FR-<N> identifiers
      s = $0
      while (match(s, /FR-[0-9]+/)) {
        prev = (RSTART > 1) ? substr(s, RSTART - 1, 1) : ""
        nxt = substr(s, RSTART + RLENGTH, 1)
        if (prev !~ /[A-Za-z0-9_]/ && nxt !~ /[A-Za-z0-9_]/) {
          fr_id = substr(s, RSTART, RLENGTH)
          if (!(fr_id in frs)) {
            frs[fr_id] = 1
            fr_count++
          }
        }
        s = substr(s, RSTART + RLENGTH)
      }

      # (b) Explicit priority marker (must/should/could/P0/P1/P2)
      if (!has_prio && low ~ /(^|[^a-z0-9_])(must|should|could|p0|p1|p2)([^a-z0-9_]|$)/) {
        has_prio = 1
      }

      # (d) Explicit Non-Goals or Out of Scope section/text (checked on headings too)
      if (!has_nongoal && low ~ /(^|[^a-z0-9_])(non[- ]goals?|out[- ]of[- ]scope)([^a-z0-9_]|$)/) {
        has_nongoal = 1
      }

      # (c) Quantifiable target inside a Metrics / Success Metrics section
      if (match($0, /^#{1,6}[[:space:]]/)) {
        match($0, /^#+/)
        hlvl = RLENGTH
        htitle = low
        sub(/^#{1,6}[[:space:]]+/, "", htitle)
        if (in_metrics && hlvl <= metrics_lvl) {
          in_metrics = 0
        }
        if (!in_metrics && htitle ~ /(^|[^a-z0-9_])metrics([^a-z0-9_]|$)/) {
          in_metrics = 1
          metrics_lvl = hlvl
        }
        next
      }
      if (in_metrics) {
        m = $0
        sub(/^[[:space:]]*>+[[:space:]]*/, "", m)
        sub(/^[[:space:]]+/, "", m)
        if (length(m) > 0 && m ~ /[0-9]/) {
          has_metric = 1
        }
      }
    }
    END {
      errs = ""
      if (fr_count + 0 < 3) {
        errs = errs (errs == "" ? "" : "; ") "need >= 3 unique FR-<N> IDs (found " (fr_count + 0) ")"
      }
      if (!has_prio) {
        errs = errs (errs == "" ? "" : "; ") "missing priority marker (must/should/could/P0/P1/P2)"
      }
      if (!has_metric) {
        errs = errs (errs == "" ? "" : "; ") "missing quantifiable target in Metrics / Success Metrics section"
      }
      if (!has_nongoal) {
        errs = errs (errs == "" ? "" : "; ") "missing Non-Goals / Out of Scope section or text"
      }
      if (errs != "") {
        print "Tier-3 PRD check failed: " errs
        exit 1
      }
    }
  ')"
  local rc=$?
  if [[ "$rc" -ne 0 ]]; then
    printf '%s\n' "$err"
    return 1
  fi
  return 0
}

# _is_valid_date <YYYY-MM-DD> — validates calendar shape (YYYY-01..12-01..31).
_is_valid_date() {
  [[ "${1:-}" =~ ^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$ ]]
}

# _is_valid_repo <owner/repo> — validates GitHub owner/repo slug.
_is_valid_repo() {
  local slug="${1:-}"
  [[ "$slug" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || return 1
  local owner="${slug%%/*}" repo="${slug##*/}"
  [[ "$owner" != "." && "$owner" != ".." && "$repo" != "." && "$repo" != ".." ]]
}

# check_artifact <idea-dir> <artifact-index> [allow_graduated] — echo "PASS|reason" / "FAIL|reason";
# return 0 when complete, 1 otherwise.
check_artifact() {
  local dir="$1" idx="$2" mode="${3:-}"
  local file path st final
  file="$(jq -r ".required_artifacts[$idx].file" "$SPEC")"
  path="$dir/$file"
  final="$(jq -r '.final_status' "$SPEC")"

  [[ -f "$path" ]] || { echo "FAIL|missing"; return 1; }

  st="$(fm_status "$path")"
  if [[ "$mode" = "allow_graduated" ]]; then
    if [[ "$st" != "$final" && "$st" != "graduated" ]]; then
      echo "FAIL|status='${st:-none}' (need '$final' or 'graduated')"
      return 1
    fi
  else
    [[ "$st" = "$final" ]] || { echo "FAIL|status='${st:-none}' (need '$final')"; return 1; }
  fi

  local n i sec missing=()
  n="$(jq -r ".required_artifacts[$idx].required_sections | length" "$SPEC")"
  for ((i = 0; i < n; i++)); do
    sec="$(jq -r ".required_artifacts[$idx].required_sections[$i]" "$SPEC")"
    has_section "$path" "$sec" || missing+=("$sec")
  done
  [[ "${#missing[@]}" -eq 0 ]] || { echo "FAIL|missing section(s): ${missing[*]}"; return 1; }

  ! has_placeholder "$path" || { echo "FAIL|unfilled template placeholders remain"; return 1; }

  if [[ "$file" = "market-research.md" || "$file" = "brief.md" ]]; then
    local claim lineno
    if claim="$(find_uncited_claim "$path")"; then
      lineno="${claim%%:*}"
      echo "FAIL|uncited market claim on line ${lineno} (cite URL, [ASSUMPTION], or [record:...])"
      return 1
    fi
  fi

  if [[ "$file" = "prd.md" ]]; then
    local prd_err
    if ! prd_err="$(check_prd_quality "$path")"; then
      echo "FAIL|${prd_err}"
      return 1
    fi
  fi

  echo "PASS|ok"
  return 0
}

# _check_parked_package <dir> <slug> — validate a parked package (brief status: parked).
_check_parked_package() {
  local dir="$1" slug="$2" brief="$1/brief.md"
  local reason ok=1 brief_idx i sec missing=() md ph_files=()
  reason="$(fm_field "$brief" "parked_reason")"
  echo "### \`ideas/$slug\`"

  if [[ -n "$reason" ]]; then
    echo "- [x] \`brief.md\` — parked_reason present"
  else
    echo "- [ ] \`brief.md\` — missing non-empty \`parked_reason\` in frontmatter"
    ok=0
  fi

  brief_idx="$(jq -r '.required_artifacts | to_entries[] | select(.value.file=="brief.md") | .key' "$SPEC")"
  local sec_n
  sec_n="$(jq -r ".required_artifacts[$brief_idx].required_sections | length" "$SPEC")"
  for ((i = 0; i < sec_n; i++)); do
    sec="$(jq -r ".required_artifacts[$brief_idx].required_sections[$i]" "$SPEC")"
    has_section "$brief" "$sec" || missing+=("$sec")
  done
  if [[ "${#missing[@]}" -eq 0 ]]; then
    echo "- [x] \`brief.md\` — required sections present"
  else
    echo "- [ ] \`brief.md\` — missing section(s): ${missing[*]}"
    ok=0
  fi

  for md in "$dir"/*.md; do
    [[ -f "$md" ]] || continue
    if has_placeholder "$md"; then
      ph_files+=("$(basename "$md")")
    fi
  done
  if [[ "${#ph_files[@]}" -eq 0 ]]; then
    echo "- [x] placeholders — none remaining across markdown files"
  else
    echo "- [ ] placeholders — unfilled template placeholders remain in: ${ph_files[*]}"
    ok=0
  fi

  echo ""
  if [[ "$ok" -eq 1 ]]; then
    echo "**Package: PARKED ⏸️ ($reason)**"
    return 0
  fi
  echo "**Package: PARKED ❌** — fix the issues above to keep this parked package clean."
  return 1
}

# _check_graduated_package <dir> <slug> — validate a graduated package (brief status: graduated).
_check_graduated_package() {
  local dir="$1" slug="$2" brief="$1/brief.md"
  local grepo gdate meta_ok=1 n i file res pass=0
  grepo="$(fm_field "$brief" "graduated_repo")"
  gdate="$(fm_field "$brief" "graduated_at")"
  n="$(jq -r '.required_artifacts | length' "$SPEC")"
  echo "### \`ideas/$slug\`"

  if _is_valid_repo "$grepo"; then
    echo "- [x] \`graduated_repo\` — \`$grepo\`"
  else
    echo "- [ ] \`graduated_repo\` — missing or invalid (need \`owner/repo\`, got '${grepo:-none}')"
    meta_ok=0
  fi

  if _is_valid_date "$gdate"; then
    echo "- [x] \`graduated_at\` — \`$gdate\`"
  else
    echo "- [ ] \`graduated_at\` — missing or invalid (need \`YYYY-MM-DD\`, got '${gdate:-none}')"
    meta_ok=0
  fi

  for ((i = 0; i < n; i++)); do
    file="$(jq -r ".required_artifacts[$i].file" "$SPEC")"
    if res="$(check_artifact "$dir" "$i" allow_graduated)"; then
      echo "- [x] \`$file\` — ${res#*|}"
      pass=$((pass + 1))
    else
      echo "- [ ] \`$file\` — ${res#*|}"
    fi
  done

  echo ""
  if [[ "$meta_ok" -eq 1 && "$pass" -eq "$n" ]]; then
    echo "**Package: $pass/$n — GRADUATED 🎓 ($grepo)**"
    return 0
  fi
  echo "**Package: $pass/$n — GRADUATED (INCOMPLETE) ❌** — fix missing graduation metadata or artifacts."
  return 1
}

# check_package <idea-dir> — print the per-artifact checklist for one package;
# return 0 when every required artifact (or terminal state contract) passes, 1 otherwise.
check_package() {
  command -v jq >/dev/null 2>&1 || { echo "Error: jq is required" >&2; return 1; }
  local dir="$1"
  [[ -d "$dir" ]] || dir="$REPO_ROOT/$dir"
  local slug brief_status n i file res pass=0
  slug="$(basename "$dir")"
  brief_status="$(fm_status "$dir/brief.md")"

  if [[ "$brief_status" = "parked" ]]; then
    _check_parked_package "$dir" "$slug"
    return $?
  fi
  if [[ "$brief_status" = "graduated" ]]; then
    _check_graduated_package "$dir" "$slug"
    return $?
  fi

  n="$(jq -r '.required_artifacts | length' "$SPEC")"
  echo "### \`ideas/$slug\`"
  for ((i = 0; i < n; i++)); do
    file="$(jq -r ".required_artifacts[$i].file" "$SPEC")"
    if res="$(check_artifact "$dir" "$i")"; then
      echo "- [x] \`$file\` — ${res#*|}"
      pass=$((pass + 1))
    else
      echo "- [ ] \`$file\` — ${res#*|}"
    fi
  done
  echo ""
  if [[ "$pass" -eq "$n" ]]; then
    echo "**Package: $pass/$n — COMPLETE ✅**"
    return 0
  fi
  echo "**Package: $pass/$n — INCOMPLETE ❌** — this PR stays open until every box is checked."
  return 1
}

main() {
  command -v jq >/dev/null 2>&1 || { echo "Error: jq is required" >&2; return 1; }
  local -a dirs=()
  if [[ "${1:-}" = "--all" ]]; then
    while IFS= read -r d; do dirs+=("$d"); done < <(
      find "$REPO_ROOT/ideas" -mindepth 1 -maxdepth 1 -type d ! -name '_TEMPLATE' | sort
    )
  else
    dirs=("$@")
  fi

  if [[ "${#dirs[@]}" -eq 0 ]]; then
    echo "_No idea packages in scope — nothing to gate._"
    return 0
  fi

  echo "## Incubation package gate"
  echo ""
  local overall=0 dir
  for dir in "${dirs[@]}"; do
    check_package "$dir" || overall=1
    echo ""
  done
  if [[ "$overall" -eq 0 ]]; then
    echo "All packages complete — approval of this PR is the authorization to begin work."
  fi
  return "$overall"
}

# Source-guard: tests and sibling scripts source this file to reuse helpers.
if [[ "${BASH_SOURCE[0]:-$0}" = "$0" ]]; then
  main "$@"
fi
