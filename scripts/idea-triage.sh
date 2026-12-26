#!/usr/bin/env bash
set -euo pipefail
# idea-triage.sh — classify open Ideas Discussions against local ideas/* packages
# and render the "🧭 Idea Promotion Queue" markdown report.
#
# Usage:
#   scripts/idea-triage.sh [--input <discussions.json>] [--prs-input <prs.json>]
#                          [--repo <owner/name>] [--ideas-dir <dir>]
#                          [--output <file>] [--upsert-discussion]

TRIAGE_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
# shellcheck disable=SC1091
source "$TRIAGE_SCRIPT_DIR/incubation-gate.sh"

QUEUE_TITLE="🧭 Idea Promotion Queue"

usage() {
  cat >&2 <<'EOF'
Usage: scripts/idea-triage.sh [--input <discussions.json>] [--prs-input <prs.json>] [--repo <owner/name>] [--ideas-dir <dir>] [--output <file>] [--upsert-discussion]
EOF
}

# _validate_upsert_category <category-name> — refuse Ideas category; require General.
_validate_upsert_category() {
  local cat_name="${1:-}"
  local lower
  lower="$(printf '%s' "$cat_name" | tr '[:upper:]' '[:lower:]')"
  if [[ "$lower" = "ideas" ]]; then
    echo "Error: refusing to upsert '${QUEUE_TITLE}' in the 'Ideas' category; must use 'General'." >&2
    return 1
  fi
  if [[ "$lower" != "general" ]]; then
    echo "Error: unexpected category '${cat_name}'; '${QUEUE_TITLE}' must live in 'General'." >&2
    return 1
  fi
  return 0
}

# _build_packages_json <ideas-dir> — emit JSON array describing local ideas/* packages.
_build_packages_json() {
  local ideas_dir="$1"
  local rows="[]"
  [[ -d "$ideas_dir" ]] || { printf '%s\n' "$rows"; return 0; }

  local d slug slug_norm brief brief_status grepo preason src_disc has_brief has_prd art_count f
  while IFS= read -r d; do
    [[ -n "$d" ]] || continue
    slug="$(basename "$d")"
    slug_norm="$(printf '%s' "$slug" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9')"
    brief="$d/brief.md"
    brief_status="$(fm_status "$brief")"
    grepo="$(fm_field "$brief" "graduated_repo")"
    preason="$(fm_field "$brief" "parked_reason")"
    src_disc=""
    if [[ -f "$brief" ]]; then
      src_disc="$(grep -iE 'Source Discussion:' "$brief" 2>/dev/null | grep -oE '/discussions/[0-9]+' | head -1 | grep -oE '[0-9]+' || true)"
    fi
    has_brief=false
    [[ -f "$brief" ]] && has_brief=true
    has_prd=false
    [[ -f "$d/prd.md" ]] && has_prd=true
    art_count=0
    for f in brainstorm.md market-research.md brief.md prd.md; do
      [[ -f "$d/$f" ]] && art_count=$((art_count + 1))
    done

    rows="$(jq -c \
      --arg slug "$slug" \
      --arg slug_norm "$slug_norm" \
      --arg brief_status "$brief_status" \
      --arg graduated_repo "$grepo" \
      --arg parked_reason "$preason" \
      --arg src_disc "$src_disc" \
      --argjson has_brief "$has_brief" \
      --argjson has_prd "$has_prd" \
      --argjson artifact_count "$art_count" \
      '. + [{
        slug: $slug,
        slug_norm: $slug_norm,
        brief_status: $brief_status,
        graduated_repo: $graduated_repo,
        parked_reason: $parked_reason,
        source_discussion: (if $src_disc == "" then null else ($src_disc | tonumber) end),
        has_brief: $has_brief,
        has_prd: $has_prd,
        artifact_count: $artifact_count
      }]' <<< "$rows")"
  done < <(find "$ideas_dir" -mindepth 1 -maxdepth 1 -type d ! -name '_TEMPLATE' | sort)

  printf '%s\n' "$rows"
}

# _fetch_discussions <owner/repo> — paginate open Discussions via gh api graphql.
_fetch_discussions() {
  local repo="$1"
  local owner="${repo%%/*}" name="${repo#*/}"
  local all="[]" cursor="" has_next="true" resp

  # shellcheck disable=SC2016
  local query='query($owner:String!,$name:String!,$cursor:String){repository(owner:$owner,name:$name){discussions(first:100,states:[OPEN],after:$cursor){pageInfo{hasNextPage endCursor}nodes{number title url category{name} labels(first:20){nodes{name}}}}}}'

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

# _fetch_open_prs <owner/repo> — fetch open PR metadata via gh pr list.
_fetch_open_prs() {
  local repo="$1"
  gh pr list --repo "$repo" --state open --limit 100 --json number,headRefName,title,url || return 1
}

# _render_queue <discussions-json> <packages-json> <owner/repo> [prs-json]
_render_queue() {
  local disc_json="$1" pkgs_json="$2" repo="$3" prs_json="${4:-[]}"
  local today
  today="$(date -u +%Y-%m-%d)"

  printf '%s\n' "$disc_json" | jq -sr \
    --argjson pkgs "$pkgs_json" \
    --argjson prs "$prs_json" \
    --arg repo "$repo" \
    --arg title "$QUEUE_TITLE" \
    --arg today "$today" '
    def clean:
      tostring | gsub("[\\r\\n]+"; " ") | gsub("\\|"; "\\|");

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

    def pr_disc_nums($idea_nums):
      [(.title // "" | tostring
          | scan("(?:^|[^A-Za-z0-9_])#[0-9]+|/discussions/[0-9]+"; "i"))
        | scan("[0-9]+") | tonumber
        | select(($idea_nums | index(.)) != null)]
      | unique;

    def pr_slug_norm:
      ((.headRefName // "")
        | sub("^(incubate|onboard)/"; "")
        | ascii_downcase
        | gsub("[^a-z0-9]"; ""));

    def match_pkg($d):
      (($pkgs | map(select(.source_discussion != null and .source_discussion == $d.number)) | first)
        // ($pkgs | map(select(.source_discussion == null and .slug_norm != "" and .slug_norm == lead_norm($d.title))) | first));

    (map(if type == "object" then (.data.repository.discussions.nodes // [])
         elif type == "array" then .
         else [] end)
      | add // []
      | map(select(type == "object" and ((.category.name // "Ideas" | ascii_downcase) == "ideas")))
      | sort_by(.number)) as $ideas
    | ($ideas | map(.number | select(type == "number"))) as $idea_nums
    | ($prs | map(select((.headRefName // "") | test("^(incubate|onboard)/")))) as $open_prs
    |
    def match_pr($d):
      (($open_prs | map(select((pr_disc_nums($idea_nums) | index($d.number)) != null)) | sort_by(.number) | last)
        // ($open_prs | map(select(((pr_disc_nums($idea_nums) - [$d.number]) | length) == 0 and pr_slug_norm != "" and pr_slug_norm == lead_norm($d.title))) | sort_by(.number) | last));

    def brief_cell($p; $pr):
      if $p != null and $p.has_brief then "ideas/\($p.slug)/brief.md (\($p.artifact_count)/4)"
      elif $pr != null then "[Open PR #\($pr.number)](\($pr.url // "https://github.com/\($repo)/pull/\($pr.number)"))"
      else "missing"
      end;

    def bucket($labels; $p; $pr):
      if ($labels | index("idea:graduated")) != null or ($p != null and $p.brief_status == "graduated") then "graduated"
      elif ($labels | index("idea:duplicate")) != null then "duplicates"
      elif ($labels | index("idea:parked")) != null or ($p != null and $p.brief_status == "parked") then "parked"
      elif ($labels | index("idea:approved")) != null or ($p != null) or ($pr != null) then "approved"
      elif ($labels | index("idea:ripe")) != null or ($labels | index("needs-brief")) != null then "ripe"
      else "untriaged"
      end;

    def disc_link($d):
      "[#\($d.number)](\($d.url // "https://github.com/\($repo)/discussions/\($d.number)"))";

    def labels_fmt($labels):
      if ($labels | length) == 0 then "—"
      else ($labels | map("`\(.)`") | join(", "))
      end;

    def row_ripe:
      "| \(disc_link(.d)) | \(.d.title | clean) | \(labels_fmt(.labels)) | \(brief_cell(.pkg; .pr)) | \(if .pkg == null or (.pkg.has_brief | not) then "Ready for brief" else "Brief exists" end) |";

    def row_approved:
      "| \(disc_link(.d)) | \(.d.title | clean) | \(labels_fmt(.labels)) | \(brief_cell(.pkg; .pr)) | \(if .pkg != null and .pkg.has_brief then "status: `\(if (.pkg.brief_status // "") == "" then "none" else .pkg.brief_status end)`" elif .pr != null then "Open PR #\(.pr.number) (do not re-brief)" elif .pkg != null then "status: `\(if (.pkg.brief_status // "") == "" then "none" else .pkg.brief_status end)`" else "No package dir yet" end) |";

    def row_graduated:
      "| \(disc_link(.d)) | \(.d.title | clean) | \(if .pkg != null and (.pkg.graduated_repo // "") != "" then "[\(.pkg.graduated_repo)](https://github.com/\(.pkg.graduated_repo))" else "—" end) | \(brief_cell(.pkg; .pr)) |";

    def row_parked:
      "| \(disc_link(.d)) | \(.d.title | clean) | \(labels_fmt(.labels)) | \(if .pkg != null and (.pkg.parked_reason // "") != "" then (.pkg.parked_reason | clean) else "—" end) |";

    def row_simple:
      "| \(disc_link(.d)) | \(.d.title | clean) | \(labels_fmt(.labels)) |";

    def section($heading; $header; $sep; $items; row_fn):
      "## \($heading)\n\n" +
      (if ($items | length) == 0 then "_None._"
       else ([$header, $sep] + ($items | map(row_fn))) | join("\n")
       end);

    $ideas
    | map(. as $d | label_list as $l | match_pkg($d) as $p | match_pr($d) as $pr | {d: $d, labels: $l, pkg: $p, pr: $pr, bucket: bucket($l; $p; $pr)})
    | . as $all
    | {
        ripe: ($all | map(select(.bucket == "ripe"))),
        approved: ($all | map(select(.bucket == "approved"))),
        graduated: ($all | map(select(.bucket == "graduated"))),
        parked: ($all | map(select(.bucket == "parked"))),
        duplicates: ($all | map(select(.bucket == "duplicates"))),
        untriaged: ($all | map(select(.bucket == "untriaged")))
      } as $g
    | [
        "# \($title)",
        "",
        "> Updated: \($today) · Repo: `\($repo)` · Open Ideas Discussions: \($all | length)",
        "",
        "- **Ripe:** \($g.ripe | length) · **Approved / In Package:** \($g.approved | length) · **Graduated:** \($g.graduated | length) · **Parked:** \($g.parked | length) · **Duplicates:** \($g.duplicates | length) · **Untriaged:** \($g.untriaged | length)",
        "",
        section("Ripe"; "| # | Idea | Labels | Brief | Notes |"; "|---|---|---|---|---|"; $g.ripe; row_ripe),
        "",
        section("Approved / In Package"; "| # | Idea | Labels | Package | State |"; "|---|---|---|---|---|"; $g.approved; row_approved),
        "",
        section("Graduated"; "| # | Idea | Target Repo | Package |"; "|---|---|---|---|"; $g.graduated; row_graduated),
        "",
        section("Parked"; "| # | Idea | Labels | Reason |"; "|---|---|---|---|"; $g.parked; row_parked),
        "",
        section("Duplicates"; "| # | Idea | Labels |"; "|---|---|---|"; $g.duplicates; row_simple),
        "",
        section("Untriaged"; "| # | Idea | Labels |"; "|---|---|---|"; $g.untriaged; row_simple)
      ]
    | join("\n")
  '
}

# _upsert_discussion <owner/repo> <body> — create or update QUEUE_TITLE in General category.
_upsert_discussion() {
  local repo="$1" body="$2"
  local owner="${repo%%/*}" name="${repo#*/}"
  local meta repo_id cat_id cat_name existing_id

  # shellcheck disable=SC2016
  meta="$(gh api graphql \
    -f query='query($owner:String!,$name:String!){repository(owner:$owner,name:$name){id discussionCategories(first:50){nodes{id name slug}}}}' \
    -f owner="$owner" -f name="$name")" || return 1
  repo_id="$(jq -r '.data.repository.id // ""' <<< "$meta")" || return 1
  cat_id="$(jq -r '(.data.repository.discussionCategories.nodes // [])[] | select((.slug // "" | ascii_downcase) == "general") | .id // ""' <<< "$meta" | head -1)" || return 1
  cat_name="$(jq -r '(.data.repository.discussionCategories.nodes // [])[] | select((.slug // "" | ascii_downcase) == "general") | .name // ""' <<< "$meta" | head -1)" || return 1

  if [[ -z "$cat_id" ]]; then
    echo "Error: could not find 'General' discussion category in $repo" >&2
    return 1
  fi
  _validate_upsert_category "$cat_name" || return 1

  local ecursor="" ehas="true" eresp
  existing_id=""
  while [[ "$ehas" = "true" && -z "$existing_id" ]]; do
    # shellcheck disable=SC2016
    eresp="$(gh api graphql \
      -f query='query($owner:String!,$name:String!,$catId:ID!,$cursor:String){repository(owner:$owner,name:$name){discussions(first:100,states:[OPEN],categoryId:$catId,after:$cursor){pageInfo{hasNextPage endCursor}nodes{id title}}}}' \
      -f owner="$owner" -f name="$name" -f catId="$cat_id" ${ecursor:+-f cursor="$ecursor"})" || return 1
    existing_id="$(jq -r --arg t "$QUEUE_TITLE" '(.data.repository.discussions.nodes // [])[] | select(type == "object" and .title == $t) | .id // ""' <<< "$eresp" | head -1)" || return 1
    ehas="$(jq -r '.data.repository.discussions.pageInfo.hasNextPage // false' <<< "$eresp")" || return 1
    ecursor="$(jq -r '.data.repository.discussions.pageInfo.endCursor // ""' <<< "$eresp")" || return 1
    [[ -n "$ecursor" ]] || ehas="false"
  done

  if [[ -n "$existing_id" ]]; then
    local uresp
    # shellcheck disable=SC2016
    uresp="$(gh api graphql \
      -f query='mutation($id:ID!,$body:String!){updateDiscussion(input:{discussionId:$id,body:$body}){discussion{url}}}' \
      -f id="$existing_id" -f body="$body")" || return 1
    jq -r '.data.updateDiscussion.discussion.url // ""' <<< "$uresp"
  else
    local cresp
    # shellcheck disable=SC2016
    cresp="$(gh api graphql \
      -f query='mutation($repoId:ID!,$catId:ID!,$title:String!,$body:String!){createDiscussion(input:{repositoryId:$repoId,categoryId:$catId,title:$title,body:$body}){discussion{url}}}' \
      -f repoId="$repo_id" -f catId="$cat_id" -f title="$QUEUE_TITLE" -f body="$body")" || return 1
    jq -r '.data.createDiscussion.discussion.url // ""' <<< "$cresp"
  fi
}

main() {
  local input_file="" prs_input_file="" repo="combsmith/incubator" ideas_dir="$REPO_ROOT/ideas" output_file="" upsert=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --input)
        [[ $# -ge 2 ]] || { echo "Error: --input requires a file path" >&2; usage; return 1; }
        input_file="$2"
        shift 2
        ;;
      --prs-input)
        [[ $# -ge 2 ]] || { echo "Error: --prs-input requires a file path" >&2; usage; return 1; }
        prs_input_file="$2"
        shift 2
        ;;
      --repo)
        [[ $# -ge 2 ]] || { echo "Error: --repo requires owner/name" >&2; usage; return 1; }
        repo="$2"
        shift 2
        ;;
      --ideas-dir)
        [[ $# -ge 2 ]] || { echo "Error: --ideas-dir requires a directory" >&2; usage; return 1; }
        ideas_dir="$2"
        shift 2
        ;;
      --output)
        [[ $# -ge 2 ]] || { echo "Error: --output requires a file path" >&2; usage; return 1; }
        output_file="$2"
        shift 2
        ;;
      --upsert-discussion)
        upsert=1
        shift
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
    echo "Error: invalid repo '$repo' (expected owner/name)" >&2
    return 1
  fi

  local disc_json pkgs_json prs_json report
  if [[ -n "$input_file" ]]; then
    [[ -f "$input_file" ]] || { echo "Error: input file not found: $input_file" >&2; return 1; }
    disc_json="$(cat "$input_file")"
  else
    disc_json="$(_fetch_discussions "$repo")" || { echo "Error: failed to fetch discussions" >&2; return 1; }
  fi

  if [[ -n "$prs_input_file" ]]; then
    [[ -f "$prs_input_file" ]] || { echo "Error: PRs input file not found: $prs_input_file" >&2; return 1; }
    prs_json="$(cat "$prs_input_file")"
  elif [[ -n "$input_file" ]]; then
    prs_json="[]"
  else
    prs_json="$(_fetch_open_prs "$repo")" || { echo "Error: failed to fetch open pull requests" >&2; return 1; }
  fi

  pkgs_json="$(_build_packages_json "$ideas_dir")"
  report="$(_render_queue "$disc_json" "$pkgs_json" "$repo" "$prs_json")"

  if [[ -n "$output_file" ]]; then
    printf '%s\n' "$report" > "$output_file"
  else
    printf '%s\n' "$report"
  fi

  if [[ "$upsert" -eq 1 ]]; then
    local url
    url="$(_upsert_discussion "$repo" "$report")"
    echo "Upserted '${QUEUE_TITLE}': $url" >&2
  fi
}

if [[ "${BASH_SOURCE[0]:-$0}" = "$0" ]]; then
  main "$@"
fi
