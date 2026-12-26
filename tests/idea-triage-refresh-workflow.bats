#!/usr/bin/env bats
# Regression tests for .github/workflows/idea-triage-refresh.yml
# Run: bats tests/idea-triage-refresh-workflow.bats

WF="${BATS_TEST_DIRNAME}/../.github/workflows/idea-triage-refresh.yml"
EXPECTED_CHECKOUT_SHA="3d3c42e5aac5ba805825da76410c181273ba90b1"

@test "idea-triage-refresh.yml exists" {
  [ -f "$WF" ]
}

@test "idea-triage-refresh.yml parses as valid YAML with no duplicate keys and expected structure" {
  if ! command -v python3 >/dev/null 2>&1 || ! python3 -c "import yaml" >/dev/null 2>&1; then
    echo "python3 with PyYAML is required (run: python3 -m pip install -q pyyaml==6.0.3)"
    return 1
  fi
  python3 - "$WF" <<'PY'
import sys
import yaml

class StrictSafeLoader(yaml.SafeLoader):
    pass

def _construct_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping

StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping,
)

with open(sys.argv[1], encoding="utf-8") as fh:
    doc = yaml.load(fh, Loader=StrictSafeLoader)

# PyYAML parses bare `on` as boolean True
on = doc.get(True) or doc.get("on")
assert isinstance(on, dict), f"missing on block: {on!r}"
assert "workflow_dispatch" in on, "missing workflow_dispatch trigger"
sched = on.get("schedule")
assert isinstance(sched, list) and len(sched) == 1, f"expected 1 schedule entry, got {sched!r}"
assert sched[0].get("cron") == "13 14 * * 1", f"unexpected cron: {sched[0]!r}"

assert doc.get("permissions") == {}, f"top-level permissions must be empty: {doc.get('permissions')!r}"

conc = doc.get("concurrency")
assert conc == {
    "group": "idea-triage-refresh",
    "cancel-in-progress": False,
}, f"unexpected concurrency block: {conc!r}"

jobs = doc.get("jobs")
assert list(jobs.keys()) == ["refresh-queue"], f"expected single job refresh-queue, got {list(jobs.keys())}"
job = jobs["refresh-queue"]
assert job.get("runs-on") == "ubuntu-latest"
assert job.get("timeout-minutes") == 10
assert job.get("permissions") == {
    "contents": "read",
    "discussions": "write",
    "pull-requests": "read",
}
PY
}

@test "idea-triage-refresh.yml uses resilient SHA-pinned checkout with persist-credentials false" {
  grep -qE '^[[:space:]]+id:[[:space:]]*checkout$' "$WF"
  grep -qE '^[[:space:]]+continue-on-error:[[:space:]]*true$' "$WF"
  [ "$(grep -c "actions/checkout@${EXPECTED_CHECKOUT_SHA}" "$WF")" -eq 2 ]
  [ "$(grep -c "persist-credentials: false" "$WF")" -eq 2 ]
  [ "$(grep -c "steps.checkout.outcome == 'failure'" "$WF")" -eq 2 ]
  grep -qE 'run: sleep 15' "$WF"
}

@test "idea-triage-refresh.yml wraps idea-triage.sh upsert in single 15s retry with GH_TOKEN" {
  grep -qF 'GH_TOKEN: ${{ github.token }}' "$WF"
  grep -qF 'retry bash scripts/idea-triage.sh --repo "${GITHUB_REPOSITORY}" --ideas-dir ideas --upsert-discussion' "$WF"
  local helper
  helper="$(awk '/^ *retry\(\) \{/ { f = 1 } f { print } f && /^ *\}/ { exit }' "$WF")"
  [ -n "$helper" ]
  printf '%s\n' "$helper" | grep -qE '^ *sleep 15'
  ! printf '%s\n' "$helper" | grep -qE '\b(while|until|for)\b'
  [ "$(printf '%s\n' "$helper" | grep -cE '"\$@"')" -eq 2 ]
}

@test "idea-triage-refresh.yml contains no NOSONAR markers or cleartext http URLs" {
  ! grep -qi 'NOSONAR' "$WF"
  ! grep -qE 'http://' "$WF"
}
