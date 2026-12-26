#!/usr/bin/env bash
set -euo pipefail
# portfolio-telemetry.sh — report incubation funnel stage counts, conversion
# rates, and package/discussion age summaries in Markdown or JSON.
#
# Usage:
#   scripts/portfolio-telemetry.sh [--input <discussions.json>] [--repo <owner/repo>]
#                                  [--ideas-dir <dir>] [--pocs-dir <dir>]
#                                  [--format json|markdown] [--as-of <YYYY-MM-DD>]

TELEM_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
# shellcheck disable=SC1091
source "$TELEM_SCRIPT_DIR/incubation-gate.sh"

usage() {
  cat >&2 <<'EOF'
Usage: scripts/portfolio-telemetry.sh [--input <discussions.json>] [--repo <owner/repo>] [--ideas-dir <dir>] [--pocs-dir <dir>] [--format json|markdown] [--as-of <YYYY-MM-DD>]
EOF
}

# _build_packages_json <ideas-dir> — collect local ideas/* package metadata including graduated_at.
_build_packages_json() {
  local ideas_dir="$1"
  local rows="[]"
  [[ -d "$ideas_dir" ]] || { printf '%s\n' "$rows"; return 0; }

  local d slug slug_norm brief brief_status grepo gdate preason src_disc art_count f
  while IFS= read -r d; do
    [[ -n "$d" ]] || continue
    slug="$(basename "$d")"
    slug_norm="$(printf '%s' "$slug" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9')"
    brief="$d/brief.md"
    brief_status="$(fm_status "$brief")"
    grepo="$(fm_field "$brief" "graduated_repo")"
    gdate="$(fm_field "$brief" "graduated_at")"
    preason="$(fm_field "$brief" "parked_reason")"
    src_disc=""
    if [[ -f "$brief" ]]; then
      src_disc="$(grep -iE 'Source Discussion:' "$brief" 2>/dev/null | grep -oE '/discussions/[0-9]+' | head -1 | grep -oE '[0-9]+' || true)"
    fi
    art_count=0
    for f in brainstorm.md market-research.md brief.md prd.md; do
      [[ -f "$d/$f" ]] && art_count=$((art_count + 1))
    done

    rows="$(jq -c \
      --arg slug "$slug" \
      --arg slug_norm "$slug_norm" \
      --arg brief_status "$brief_status" \
      --arg graduated_repo "$grepo" \
      --arg graduated_at "$gdate" \
      --arg parked_reason "$preason" \
      --arg src_disc "$src_disc" \
      --argjson artifact_count "$art_count" \
      '. + [{
        slug: $slug,
        slug_norm: $slug_norm,
        brief_status: $brief_status,
        graduated_repo: $graduated_repo,
        graduated_at: $graduated_at,
        parked_reason: $parked_reason,
        source_discussion: (if $src_disc == "" then null else ($src_disc | tonumber) end),
        artifact_count: $artifact_count
      }]' <<< "$rows")"
  done < <(find "$ideas_dir" -mindepth 1 -maxdepth 1 -type d ! -name '_TEMPLATE' ! -name '.*' ! -name '__pycache__' | sort)

  printf '%s\n' "$rows"
}

# _build_pocs_json <pocs-dir> — emit sorted JSON array of active POC directory names.
_build_pocs_json() {
  local pocs_dir="$1"
  local rows="[]"
  [[ -d "$pocs_dir" ]] || { printf '%s\n' "$rows"; return 0; }

  local d slug
  while IFS= read -r d; do
    [[ -n "$d" ]] || continue
    slug="$(basename "$d")"
    rows="$(jq -c --arg slug "$slug" '. + [$slug]' <<< "$rows")"
  done < <(find "$pocs_dir" -mindepth 1 -maxdepth 1 -type d ! -name '_TEMPLATE' ! -name '.*' ! -name '__pycache__' | sort)

  printf '%s\n' "$rows"
}

# _fetch_discussions_with_ages <owner/repo> — paginate open Discussions including createdAt.
_fetch_discussions_with_ages() {
  local repo="$1"
  local owner="${repo%%/*}" name="${repo#*/}"
  local all="[]" cursor="" has_next="true" resp

  # shellcheck disable=SC2016
  local query='query($owner:String!,$name:String!,$cursor:String){repository(owner:$owner,name:$name){discussions(first:100,states:[OPEN],after:$cursor){pageInfo{hasNextPage endCursor}nodes{number title url createdAt category{name} labels(first:20){nodes{name}}}}}}'

  while [[ "$has_next" = "true" ]]; do
    if [[ -n "$cursor" ]]; then
      resp="$(gh api graphql -f query="$query" -f owner="$owner" -f name="$name" -f cursor="$cursor")" || return 1
    else
      resp="$(gh api graphql -f query="$query" -f owner="$owner" -f name="$name")" || return 1
    fi
    all="$(jq -sc '.[0] + (.[1].data.repository.discussions.nodes // [])' <<< "$all"$'\n'"$resp")"
    has_next="$(jq -r '.data.repository.discussions.pageInfo.hasNextPage // false' <<< "$resp")"
    cursor="$(jq -r '.data.repository.discussions.pageInfo.endCursor // ""' <<< "$resp")"
    [[ -n "$cursor" ]] || has_next="false"
  done

  printf '%s\n' "$all"
}

# _compute_telemetry_json <discussions-json> <packages-json> <pocs-json> <repo> <as-of>
_compute_telemetry_json() {
  local disc_json="$1" pkgs_json="$2" pocs_json="$3" repo="$4" as_of="$5"

  printf '%s\n' "$disc_json" | jq -s \
    --argjson pkgs "$pkgs_json" \
    --argjson pocs "$pocs_json" \
    --arg repo "$repo" \
    --arg as_of "$as_of" '
    def round1: ((. * 10) | round) / 10;

    def pct($n; $d):
      if ($d | type) != "number" or $d <= 0 then null
      else (($n / $d) * 100 | round1)
      end;

    def to_epoch:
      if . == null or . == "" then null
      else
        (tostring
          | sub("\\.[0-9]+"; "")
          | sub("[+-]00:00$"; "Z")
          | if test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$") then . + "T00:00:00Z" else . end) as $s
        | if ($s | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")) then
            ($s | try fromdateiso8601 catch null)
          elif ($s | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}[+-][0-9]{2}:[0-9]{2}$")) then
            ($s[0:19] + "Z" | try fromdateiso8601 catch null) as $base
            | ($s[19:20]) as $sign
            | (($s[20:22] | tonumber) * 3600 + ($s[23:25] | tonumber) * 60) as $off
            | if $base == null then null
              elif $sign == "+" then $base - $off
              else $base + $off
              end
          else null
          end
      end;

    def age_days($ts; $ref_epoch):
      ($ts | to_epoch) as $e
      | if $e == null or $ref_epoch == null then null
        else (($ref_epoch - $e) / 86400 | floor | if . < 0 then 0 else . end)
        end;

    def age_stats($ages):
      ($ages | map(select(. != null)) | sort) as $s
      | ($s | length) as $n
      | if $n == 0 then
          { count: 0, min_days: null, avg_days: null, median_days: null, max_days: null }
        else
          {
            count: $n,
            min_days: $s[0],
            avg_days: ((($s | add) / $n) | round1),
            median_days: (
              if ($n % 2) == 1 then $s[($n - 1) / 2]
              else (($s[($n / 2) - 1] + $s[$n / 2]) / 2 | round1)
              end
            ),
            max_days: $s[$n - 1]
          }
        end;

    def label_list:
      ((if (.labels | type) == "object" then (.labels.nodes // [])
        elif (.labels | type) == "array" then .labels
        else [] end)
        | map(if type == "string" then . else (.name // "") end)
        | map(select(length > 0)));

    def lead_norm($t):
      (($t // "" | tostring)
        | sub("^[^A-Za-z0-9]+"; "")
        | sub("[[:space:]]*(—|–|:|\\(| - ).*$"; "")
        | ascii_downcase
        | gsub("[^a-z0-9]"; ""));

    def match_pkg($d):
      (($pkgs | map(select(.source_discussion != null and .source_discussion == $d.number)) | first)
        // ($pkgs | map(select(.source_discussion == null and .slug_norm != "" and .slug_norm == lead_norm($d.title))) | first));

    def bucket($labels; $p):
      if ($labels | index("idea:graduated")) != null or ($p != null and $p.brief_status == "graduated") then "graduated"
      elif ($labels | index("idea:duplicate")) != null then "duplicates"
      elif ($labels | index("idea:parked")) != null or ($p != null and $p.brief_status == "parked") then "parked"
      elif ($labels | index("idea:approved")) != null or ($p != null) then "approved"
      elif ($labels | index("idea:ripe")) != null or ($labels | index("needs-brief")) != null then "ripe"
      else "untriaged"
      end;

    ($as_of | to_epoch) as $ref_epoch
    | (map(if type == "object" then (.data.repository.discussions.nodes // [])
           elif type == "array" then .
           else [] end)
        | add // []
        | map(select(type == "object" and ((.category.name // "Ideas" | ascii_downcase) == "ideas")))
        | sort_by(.number)) as $ideas
    | ($ideas | map(. as $d | label_list as $l | match_pkg($d) as $p | {
        number: $d.number,
        title: $d.title,
        created_at: ($d.createdAt // null),
        age_days: age_days($d.createdAt // null; $ref_epoch),
        bucket: bucket($l; $p),
        pkg_slug: ($p.slug // null)
      })) as $classified
    | ($classified | map(.pkg_slug | select(. != null)) | unique) as $matched_slugs
    | ($pkgs | map(select((.slug as $s | $matched_slugs | index($s)) == null))) as $unmatched_pkgs
    | ($classified | length) as $capture
    | ($classified | map(select(.bucket == "ripe")) | length) as $disc_ripe
    | ($classified | map(select(.bucket == "approved")) | length) as $disc_approved
    | ($classified | map(select(.bucket == "graduated")) | length) as $disc_graduated
    | ($classified | map(select(.bucket == "parked")) | length) as $disc_parked
    | ($classified | map(select(.bucket == "duplicates")) | length) as $disc_duplicates
    | ($classified | map(select(.bucket == "untriaged")) | length) as $disc_untriaged
    | ($disc_approved + ($unmatched_pkgs | map(select(.brief_status != "parked" and .brief_status != "graduated")) | length)) as $approved_total
    | ($disc_graduated + ($unmatched_pkgs | map(select(.brief_status == "graduated")) | length)) as $graduated_total
    | ($disc_parked + ($unmatched_pkgs | map(select(.brief_status == "parked")) | length)) as $parked_total
    | ($disc_ripe + $disc_approved + $disc_graduated) as $reached_ripe
    | ($disc_approved + $disc_graduated) as $reached_approved
    | ($pkgs | map(select(.artifact_count == 4 and (.brief_status == "final" or .brief_status == "graduated"))) | length) as $complete_4of4
    | ($pkgs | map(select(.brief_status == "graduated") | age_days(.graduated_at; $ref_epoch))) as $grad_ages
    | {
        repo: $repo,
        as_of: $as_of,
        stages: {
          capture: $capture,
          ripe: $disc_ripe,
          approved_package: $approved_total,
          active_poc: ($pocs | length),
          graduated: $graduated_total,
          parked: $parked_total,
          duplicates: $disc_duplicates,
          untriaged: $disc_untriaged,
          complete_4of4_packages: $complete_4of4
        },
        active_pocs: $pocs,
        local_packages_total: ($pkgs | length),
        unmatched_local_packages: ($unmatched_pkgs | map(.slug)),
        conversion_rates: {
          capture_to_ripe_pct: pct($reached_ripe; $capture),
          ripe_to_approved_package_pct: pct($reached_approved; $reached_ripe),
          approved_to_active_poc_pct: pct(($pocs | length); ($approved_total + $graduated_total)),
          approved_to_graduated_pct: pct($disc_graduated; $reached_approved),
          capture_to_parked_pct: pct($disc_parked; $capture),
          capture_to_graduated_pct: pct($disc_graduated; $capture)
        },
        age_summary: {
          open_ideas_discussions: age_stats($classified | map(.age_days)),
          graduated_packages: age_stats($grad_ages),
          by_bucket: {
            ripe: age_stats($classified | map(select(.bucket == "ripe") | .age_days)),
            approved: age_stats($classified | map(select(.bucket == "approved") | .age_days)),
            graduated: age_stats($classified | map(select(.bucket == "graduated") | .age_days)),
            parked: age_stats($classified | map(select(.bucket == "parked") | .age_days)),
            untriaged: age_stats($classified | map(select(.bucket == "untriaged") | .age_days))
          }
        }
      }
  '
}

# _render_markdown <telemetry-json>
_render_markdown() {
  local json="$1"
  jq -r '
    def fmt_pct($v):
      if $v == null then "—"
      else "\(($v | tostring) | if contains(".") then . else . + ".0" end)%"
      end;

    def fmt_num($v):
      if $v == null then "—" else ($v | tostring) end;

    def clean_code:
      tostring | gsub("[\\r\\n]+"; " ") | gsub("`"; "'"'"'") | gsub("\\|"; "\\|");

    [
      "# Portfolio Lifecycle Telemetry",
      "",
      "> As of: `\(.as_of)` · Repo: `\(.repo)` · Local packages: \(.local_packages_total) (4/4 complete: \(.stages.complete_4of4_packages))",
      "",
      "## Stage Counts",
      "",
      "| Stage | Count | Notes |",
      "|-------|------:|-------|",
      "| Capture | \(.stages.capture) | Open `Ideas` category Discussions |",
      "| Ripe | \(.stages.ripe) | Triaged `idea:ripe` / `needs-brief`, awaiting package |",
      "| Approved / 4/4 Package | \(.stages.approved_package) | `idea:approved` or active local package |",
      "| Active POC | \(.stages.active_poc) | \(if (.active_pocs | length) == 0 then "—" else (.active_pocs | map("`pocs/\(clean_code)/`") | join(", ")) end) |",
      "| Graduated | \(.stages.graduated) | Deduplicated across Discussions and `ideas/*` |",
      "| Parked | \(.stages.parked) | Deduplicated across Discussions and `ideas/*` |",
      "| Duplicates | \(.stages.duplicates) | Consolidated Discussions (`idea:duplicate`) |",
      "| Untriaged | \(.stages.untriaged) | Open `Ideas` Discussions without lifecycle label/package |",
      "",
      "## Stage Conversion Rates",
      "",
      "| Transition | Rate | Basis |",
      "|------------|-----:|-------|",
      "| Capture → Ripe+ | \(fmt_pct(.conversion_rates.capture_to_ripe_pct)) | `(ripe + approved + graduated) / capture` |",
      "| Ripe+ → Approved / Package+ | \(fmt_pct(.conversion_rates.ripe_to_approved_package_pct)) | `(approved + graduated) / (ripe + approved + graduated)` |",
      "| Approved+ → Active POC | \(fmt_pct(.conversion_rates.approved_to_active_poc_pct)) | `active_poc / (approved_total + graduated_total)` |",
      "| Approved+ → Graduated | \(fmt_pct(.conversion_rates.approved_to_graduated_pct)) | `graduated / (approved + graduated)` (Discussions) |",
      "| Capture → Parked | \(fmt_pct(.conversion_rates.capture_to_parked_pct)) | `parked / capture` (Discussions) |",
      "| Capture → Graduated | \(fmt_pct(.conversion_rates.capture_to_graduated_pct)) | `graduated / capture` (Discussions) |",
      "",
      "## Age Summary (days)",
      "",
      "| Cohort | Count | Min | Avg | Median | Max |",
      "|--------|------:|----:|----:|-------:|----:|",
      "| Open Ideas Discussions (`createdAt`) | \(.age_summary.open_ideas_discussions.count) | \(fmt_num(.age_summary.open_ideas_discussions.min_days)) | \(fmt_num(.age_summary.open_ideas_discussions.avg_days)) | \(fmt_num(.age_summary.open_ideas_discussions.median_days)) | \(fmt_num(.age_summary.open_ideas_discussions.max_days)) |",
      "| Graduated packages (`graduated_at`) | \(.age_summary.graduated_packages.count) | \(fmt_num(.age_summary.graduated_packages.min_days)) | \(fmt_num(.age_summary.graduated_packages.avg_days)) | \(fmt_num(.age_summary.graduated_packages.median_days)) | \(fmt_num(.age_summary.graduated_packages.max_days)) |",
      "| Bucket: `ripe` | \(.age_summary.by_bucket.ripe.count) | \(fmt_num(.age_summary.by_bucket.ripe.min_days)) | \(fmt_num(.age_summary.by_bucket.ripe.avg_days)) | \(fmt_num(.age_summary.by_bucket.ripe.median_days)) | \(fmt_num(.age_summary.by_bucket.ripe.max_days)) |",
      "| Bucket: `approved` | \(.age_summary.by_bucket.approved.count) | \(fmt_num(.age_summary.by_bucket.approved.min_days)) | \(fmt_num(.age_summary.by_bucket.approved.avg_days)) | \(fmt_num(.age_summary.by_bucket.approved.median_days)) | \(fmt_num(.age_summary.by_bucket.approved.max_days)) |",
      "| Bucket: `graduated` | \(.age_summary.by_bucket.graduated.count) | \(fmt_num(.age_summary.by_bucket.graduated.min_days)) | \(fmt_num(.age_summary.by_bucket.graduated.avg_days)) | \(fmt_num(.age_summary.by_bucket.graduated.median_days)) | \(fmt_num(.age_summary.by_bucket.graduated.max_days)) |",
      "| Bucket: `parked` | \(.age_summary.by_bucket.parked.count) | \(fmt_num(.age_summary.by_bucket.parked.min_days)) | \(fmt_num(.age_summary.by_bucket.parked.avg_days)) | \(fmt_num(.age_summary.by_bucket.parked.median_days)) | \(fmt_num(.age_summary.by_bucket.parked.max_days)) |",
      "| Bucket: `untriaged` | \(.age_summary.by_bucket.untriaged.count) | \(fmt_num(.age_summary.by_bucket.untriaged.min_days)) | \(fmt_num(.age_summary.by_bucket.untriaged.avg_days)) | \(fmt_num(.age_summary.by_bucket.untriaged.median_days)) | \(fmt_num(.age_summary.by_bucket.untriaged.max_days)) |"
    ] | join("\n")
  ' <<< "$json"
}

main() {
  local input_file="" repo="combsmith/incubator" ideas_dir="$REPO_ROOT/ideas" pocs_dir="$REPO_ROOT/pocs"
  local format="markdown" as_of=""
  as_of="$(date -u +%Y-%m-%d)"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --input)
        [[ $# -ge 2 ]] || { echo "Error: --input requires a file path" >&2; usage; return 1; }
        input_file="$2"
        shift 2
        ;;
      --repo)
        [[ $# -ge 2 ]] || { echo "Error: --repo requires owner/repo" >&2; usage; return 1; }
        repo="$2"
        shift 2
        ;;
      --ideas-dir)
        [[ $# -ge 2 ]] || { echo "Error: --ideas-dir requires a directory" >&2; usage; return 1; }
        ideas_dir="$2"
        shift 2
        ;;
      --pocs-dir)
        [[ $# -ge 2 ]] || { echo "Error: --pocs-dir requires a directory" >&2; usage; return 1; }
        pocs_dir="$2"
        shift 2
        ;;
      --format)
        [[ $# -ge 2 ]] || { echo "Error: --format requires json or markdown" >&2; usage; return 1; }
        format="$2"
        shift 2
        ;;
      --as-of)
        [[ $# -ge 2 ]] || { echo "Error: --as-of requires YYYY-MM-DD" >&2; usage; return 1; }
        as_of="$2"
        shift 2
        ;;
      -h|--help)
        usage
        return 0
        ;;
      *)
        echo "Error: unknown argument '$1'" >&2
        usage
        return 1
        ;;
    esac
  done

  if ! _is_valid_repo "$repo"; then
    echo "Error: invalid repo '$repo' (expected owner/repo)" >&2
    return 1
  fi
  if ! _is_valid_date "$as_of"; then
    echo "Error: invalid --as-of date '$as_of' (expected YYYY-MM-DD)" >&2
    return 1
  fi
  if [[ "$format" != "json" && "$format" != "markdown" ]]; then
    echo "Error: invalid --format '$format' (expected json or markdown)" >&2
    return 1
  fi

  local disc_json pkgs_json pocs_json telemetry_json
  if [[ -n "$input_file" ]]; then
    [[ -f "$input_file" ]] || { echo "Error: input file not found: $input_file" >&2; return 1; }
    disc_json="$(cat "$input_file")"
  else
    disc_json="$(_fetch_discussions_with_ages "$repo")" || { echo "Error: failed to fetch discussions" >&2; return 1; }
  fi

  pkgs_json="$(_build_packages_json "$ideas_dir")"
  pocs_json="$(_build_pocs_json "$pocs_dir")"
  telemetry_json="$(_compute_telemetry_json "$disc_json" "$pkgs_json" "$pocs_json" "$repo" "$as_of")"

  if [[ "$format" = "json" ]]; then
    printf '%s\n' "$telemetry_json"
  else
    _render_markdown "$telemetry_json"
  fi
}

if [[ "${BASH_SOURCE[0]:-$0}" = "$0" ]]; then
  main "$@"
fi
