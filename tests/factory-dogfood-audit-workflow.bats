#!/usr/bin/env bats
# Regression tests for factory dogfooding workflows, root policies, and incubation-gate hardening.
# Run: bats tests/factory-dogfood-audit-workflow.bats

REPO_ROOT="${BATS_TEST_DIRNAME}/.."
AUDIT_WF="${REPO_ROOT}/.github/workflows/factory-dogfood-audit.yml"
GATE_WF="${REPO_ROOT}/.github/workflows/incubation-gate.yml"
WL_POLICY="${REPO_ROOT}/.workflow-lab.yml"
SG_POLICY="${REPO_ROOT}/.slopguard.yml"
WAIVERS="${REPO_ROOT}/.github/agent-firewall-waivers.yml"
EXPECTED_CHECKOUT_SHA="3d3c42e5aac5ba805825da76410c181273ba90b1"

@test "factory-dogfood-audit.yml and root policy files exist" {
  [ -f "$AUDIT_WF" ]
  [ -f "$WL_POLICY" ]
  [ -f "$SG_POLICY" ]
  [ -f "$GATE_WF" ]
}

@test "factory-dogfood-audit.yml parses as valid YAML with no duplicate keys and hardened shape" {
  if ! command -v python3 >/dev/null 2>&1 || ! python3 -c "import yaml" >/dev/null 2>&1; then
    echo "python3 with PyYAML is required (run: python3 -m pip install -q pyyaml==6.0.3)"
    return 1
  fi
  python3 - "$AUDIT_WF" "$WL_POLICY" "$SG_POLICY" "$GATE_WF" <<'PY'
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

def load(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.load(fh, Loader=StrictSafeLoader)

audit = load(sys.argv[1])
on = audit.get(True) or audit.get("on")
assert isinstance(on, dict), f"missing on block: {on!r}"
for ev in ("pull_request", "issues", "issue_comment", "discussion", "discussion_comment", "workflow_dispatch"):
    assert ev in on, f"missing trigger {ev}"

assert audit.get("permissions") == {}, f"top-level permissions must be empty: {audit.get('permissions')!r}"
assert "edited" in on["pull_request"]["types"], "PR title/body edits must be audited"
conc = audit.get("concurrency")
assert isinstance(conc, dict) and conc.get("cancel-in-progress") is False

jobs = audit.get("jobs")
assert set(jobs.keys()) == {"agent-firewall-audit", "slopguard-pr-diff"}

af = jobs["agent-firewall-audit"]
assert af.get("timeout-minutes") == 10
assert af.get("permissions") == {"contents": "read", "pull-requests": "read"}
assert "workflow_dispatch" in str(af.get("if", ""))

sg = jobs["slopguard-pr-diff"]
assert sg.get("timeout-minutes") == 10
assert sg.get("permissions") == {"contents": "read"}
assert sg.get("if") == "github.event_name == 'pull_request'"
scan = next(s for s in sg["steps"] if s.get("uses") == "./pocs/slopguard")
assert (scan["with"]["base"], scan["with"]["head"]) == ("HEAD^1", "HEAD"), "diff and manifests must share one base snapshot"
sg_checkout = next(s for s in sg["steps"] if s.get("uses", "").startswith("actions/checkout@"))
assert (sg_checkout.get("with") or {}).get("fetch-depth") == 0, "slopguard checkout needs history so HEAD^1 resolves"

for jname, jdoc in jobs.items():
    for step in jdoc.get("steps", []):
        run_body = step.get("run")
        if isinstance(run_body, str):
            assert "${{" not in run_body, f"raw expression found in {jname} run block"
        assert step.get("continue-on-error") is not True, f"continue-on-error forbidden in {jname}"

wl_pol = load(sys.argv[2])
assert wl_pol.get("require_top_level_permissions_empty") is True
assert "combsmith" in wl_pol.get("enterprise_owners", [])

sg_pol = load(sys.argv[3])
assert "combsmith" in sg_pol.get("trusted_orgs", [])

gate = load(sys.argv[4])
gate_job = gate["jobs"]["gate"]
assert isinstance(gate_job.get("timeout-minutes"), int) and 5 <= gate_job["timeout-minutes"] <= 20
for step in gate_job.get("steps", []):
    uses = step.get("uses", "")
    if uses.startswith("actions/checkout@"):
        assert (step.get("with") or {}).get("persist-credentials") is False
    run_body = step.get("run")
    if isinstance(run_body, str):
        assert "${{" not in run_body, "raw expression found in incubation-gate.yml run block"
PY
}

@test "factory-dogfood-audit.yml uses SHA-pinned checkouts with persist-credentials false" {
  python3 - "$AUDIT_WF" "$EXPECTED_CHECKOUT_SHA" <<'PY'
import sys

import yaml

with open(sys.argv[1], encoding="utf-8") as fh:
    jobs = yaml.safe_load(fh)["jobs"]
for name, job in jobs.items():
    assert "continue-on-error" not in job, f"continue-on-error forbidden on {name}"
    steps = job["steps"]
    assert all("continue-on-error" not in s for s in steps), f"continue-on-error forbidden in {name}"
    checkouts = [s for s in steps if s.get("uses", "").startswith("actions/checkout@")]
    assert len(checkouts) == 1, f"{name} must check out exactly once"
    assert checkouts[0]["uses"] == f"actions/checkout@{sys.argv[2]}", f"{name} checkout is not the pinned SHA"
    assert (checkouts[0].get("with") or {}).get("persist-credentials") is False, f"{name} persists credentials"
PY
}

@test "factory-dogfood-audit.yml contains no suppression markers or cleartext scheme URLs" {
  local sup="no""sonar"
  local scheme="ht""tp://"
  run grep -i "$sup" "$AUDIT_WF"
  [ "$status" -ne 0 ]
  run grep -F "$scheme" "$AUDIT_WF"
  [ "$status" -ne 0 ]
}

@test "workflow-lab and agent-firewall Layer 1 pass cleanly on live workflows" {
  python3 -c "import sys, yaml; assert sys.version_info >= (3, 11)"
  run python3 "$REPO_ROOT/pocs/workflow-lab" check "$REPO_ROOT" --repo combsmith/incubator --fail-on warning
  [ "$status" -eq 0 ]
  run python3 "$REPO_ROOT/pocs/agent-firewall" audit-workflows --workflows-dir "$REPO_ROOT/.github/workflows" --waivers "$WAIVERS"
  [ "$status" -eq 0 ]
}
