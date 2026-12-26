#!/usr/bin/env bash
set -euo pipefail
# graduate-idea.sh — transition a complete 4/4 incubation package to `graduated`,
# optionally exporting planning artifacts to a product repo checkout.
#
# Usage:
#   scripts/graduate-idea.sh <ideas/slug> <owner/repo> [--date YYYY-MM-DD] [--export-dir <dir>]

GRAD_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
# shellcheck disable=SC1091
source "$GRAD_SCRIPT_DIR/incubation-gate.sh"

usage() {
  cat >&2 <<'EOF'
Usage: scripts/graduate-idea.sh <ideas/slug> <owner/repo> [--date YYYY-MM-DD] [--export-dir <dir>]
EOF
}

# update_brief_frontmatter <brief.md> <owner/repo> <YYYY-MM-DD>
# Updates or inserts status, graduated_repo, and graduated_at while preserving
# all other frontmatter keys and the document body verbatim.
update_brief_frontmatter() {
  local brief="$1" repo="$2" gdate="$3"
  local tmp
  tmp="$(mktemp "${brief}.XXXXXX")"
  awk -v repo="$repo" -v gdate="$gdate" '
    { sub(/\r$/, "") }
    function emit_missing() {
      if (!seen_status) print "status: graduated"
      if (!seen_repo) print "graduated_repo: " repo
      if (!seen_date) print "graduated_at: " gdate
    }
    NR==1 && $0=="---" {
      infm=1
      hasfm=1
      print
      next
    }
    infm && $0=="---" {
      emit_missing()
      infm=0
      print
      next
    }
    infm && /^[[:space:]]*status[[:space:]]*:/ {
      print "status: graduated"
      seen_status=1
      next
    }
    infm && /^[[:space:]]*graduated_repo[[:space:]]*:/ {
      print "graduated_repo: " repo
      seen_repo=1
      next
    }
    infm && /^[[:space:]]*graduated_at[[:space:]]*:/ {
      print "graduated_at: " gdate
      seen_date=1
      next
    }
    { print }
    END {
      if (infm) {
        emit_missing()
        print "---"
      } else if (!hasfm) {
        exit 2
      }
    }
  ' "$brief" > "$tmp" || { rm -f "$tmp"; return 1; }
  mv "$tmp" "$brief"
}

main() {
  local idea_arg="" target_repo="" grad_date="" export_dir=""
  grad_date="$(date -u +%Y-%m-%d)"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --date)
        [[ $# -ge 2 ]] || { echo "Error: --date requires a value" >&2; usage; return 1; }
        grad_date="$2"
        shift 2
        ;;
      --export-dir)
        [[ $# -ge 2 ]] || { echo "Error: --export-dir requires a value" >&2; usage; return 1; }
        export_dir="$2"
        shift 2
        ;;
      -h|--help)
        usage
        return 0
        ;;
      --*)
        echo "Error: unknown option '$1'" >&2
        usage
        return 1
        ;;
      *)
        if [[ -z "$idea_arg" ]]; then
          idea_arg="$1"
        elif [[ -z "$target_repo" ]]; then
          target_repo="$1"
        else
          echo "Error: unexpected positional argument '$1'" >&2
          usage
          return 1
        fi
        shift
        ;;
    esac
  done

  if [[ -z "$idea_arg" || -z "$target_repo" ]]; then
    echo "Error: <ideas/slug> and <owner/repo> are required" >&2
    usage
    return 1
  fi

  local dir="$idea_arg"
  if [[ ! -d "$dir" ]]; then
    dir="$REPO_ROOT/$idea_arg"
  fi
  if [[ ! -d "$dir" ]]; then
    echo "Error: idea directory not found: $idea_arg" >&2
    return 1
  fi

  if ! _is_valid_repo "$target_repo"; then
    echo "Error: invalid repository '$target_repo' (expected owner/repo)" >&2
    return 1
  fi

  if ! _is_valid_date "$grad_date"; then
    echo "Error: invalid date '$grad_date' (expected YYYY-MM-DD)" >&2
    return 1
  fi

  local brief="$dir/brief.md"
  local current_status
  current_status="$(fm_status "$brief")"
  if [[ "$current_status" = "parked" ]]; then
    echo "Error: cannot graduate a parked package ($dir). Un-park and complete 4/4 artifacts first." >&2
    return 1
  fi

  local gate_report
  if [[ "$current_status" = "graduated" ]]; then
    local n i file res pass=0 failed=0
    n="$(jq -r '.required_artifacts | length' "$SPEC")"
    gate_report=""
    for ((i = 0; i < n; i++)); do
      file="$(jq -r ".required_artifacts[$i].file" "$SPEC")"
      if res="$(check_artifact "$dir" "$i" allow_graduated)"; then
        pass=$((pass + 1))
      else
        gate_report+="- [ ] \`$file\` — ${res#*|}"$'\n'
        failed=1
      fi
    done
    if [[ "$failed" -ne 0 ]]; then
      echo "Error: package is not complete ($pass/$n required before graduation):" >&2
      printf '%s' "$gate_report" >&2
      return 1
    fi
  elif ! gate_report="$(check_package "$dir")"; then
    echo "Error: package is not complete (4/4 required before graduation):" >&2
    printf '%s\n' "$gate_report" >&2
    return 1
  fi

  update_brief_frontmatter "$brief" "$target_repo" "$grad_date"

  local slug
  slug="$(basename "$dir")"
  local -a exported=()
  if [[ -n "$export_dir" ]]; then
    local dest="$export_dir/_bmad-output/planning-artifacts"
    mkdir -p "$dest"
    local artifact
    for artifact in brief.md market-research.md prd.md brainstorm.md ost.md; do
      if [[ -f "$dir/$artifact" ]]; then
        cp "$dir/$artifact" "$dest/$artifact"
        exported+=("$artifact")
      fi
    done
  fi

  cat <<EOF
## Graduation Summary — \`ideas/$slug\`

- **Status:** \`graduated\`
- **Product Repository:** https://github.com/$target_repo
- **Graduated At:** $grad_date
- **Source Package:** \`ideas/$slug/\`
EOF
  if [[ -n "$export_dir" ]]; then
    echo "- **Exported Planning Artifacts (\`$export_dir/_bmad-output/planning-artifacts/\`):** ${exported[*]}"
  fi
  cat <<'EOF'

### Next Steps
1. Commit the updated `brief.md` frontmatter and open/merge the graduation PR.
2. Add the `idea:graduated` label on the source Ideas Discussion.
3. Track execution in the target product repository.
EOF
}

if [[ "${BASH_SOURCE[0]:-$0}" = "$0" ]]; then
  main "$@"
fi
