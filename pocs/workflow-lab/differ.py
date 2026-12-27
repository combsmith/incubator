"""Callee contract diffing, semver bump classification, and blast-radius reporting (FR-10, FR-11)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from contracts import PERM_RANK, CalleeContract, CallerInvocation, perm_missing

ChangeSeverity = Literal["breaking", "additive", "compatible"]
BumpLevel = Literal["major", "minor", "patch", "none"]

_SEV_ORDER: dict[str, int] = {"breaking": 0, "additive": 1, "compatible": 2}


@dataclass(frozen=True)
class ContractChange:
    callee_id: str
    kind: str
    severity: ChangeSeverity
    bump: Literal["major", "minor", "patch"]
    target: str
    message: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bump": self.bump,
            "callee_id": self.callee_id,
            "kind": self.kind,
            "message": self.message,
            "metadata": self.metadata,
            "severity": self.severity,
            "target": self.target,
        }


@dataclass(frozen=True)
class ImpactItem:
    repo: str
    file: str
    job_id: str
    uses: str
    pinned_ref: str
    on_affected_channel: bool | None
    change_kind: str
    target: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "change_kind": self.change_kind,
            "file": self.file,
            "job_id": self.job_id,
            "on_affected_channel": self.on_affected_channel,
            "pinned_ref": self.pinned_ref,
            "reason": self.reason,
            "repo": self.repo,
            "target": self.target,
            "uses": self.uses,
        }


@dataclass
class DiffResult:
    changes: list[ContractChange] = field(default_factory=list)
    impacts: list[ImpactItem] = field(default_factory=list)
    recommended_bump: BumpLevel = "none"

    def to_dict(self) -> dict[str, Any]:
        return {
            "changes": [c.to_dict() for c in self.changes],
            "impacts": [i.to_dict() for i in self.impacts],
            "recommended_bump": self.recommended_bump,
            "schema_version": "1.0",
        }


def _diff_single(base: CalleeContract, head: CalleeContract, out: list[ContractChange]) -> None:
    cid = head.id

    # Inputs
    for name in sorted(set(base.inputs) - set(head.inputs)):
        out.append(
            ContractChange(
                callee_id=cid,
                kind="input_removed",
                severity="breaking",
                bump="major",
                target=f"inputs.{name}",
                message=f"Input '{name}' was removed",
            )
        )
    for name in sorted(set(head.inputs) - set(base.inputs)):
        h_in = head.inputs[name]
        if h_in.required:
            note = " (even with 'default:' set)" if h_in.has_default else ""
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_added_required",
                    severity="breaking",
                    bump="major",
                    target=f"inputs.{name}",
                    message=f"New required input '{name}' was added{note}",
                )
            )
        else:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_added_optional",
                    severity="additive",
                    bump="minor",
                    target=f"inputs.{name}",
                    message=f"New optional input '{name}' was added",
                )
            )
    for name in sorted(set(base.inputs) & set(head.inputs)):
        b_in, h_in = base.inputs[name], head.inputs[name]
        if not b_in.required and h_in.required:
            note = " (even with 'default:' set)" if h_in.has_default else ""
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_required_added",
                    severity="breaking",
                    bump="major",
                    target=f"inputs.{name}",
                    message=f"Optional input '{name}' became required{note}",
                )
            )
        elif b_in.required and not h_in.required:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_required_removed",
                    severity="additive",
                    bump="minor",
                    target=f"inputs.{name}",
                    message=f"Required input '{name}' became optional",
                )
            )
        if b_in.type != h_in.type:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_type_narrowed",
                    severity="breaking",
                    bump="major",
                    target=f"inputs.{name}",
                    message=f"Input '{name}' type changed from '{b_in.type}' to '{h_in.type}'",
                )
            )
        if b_in.required and h_in.required and b_in.has_default and not h_in.has_default:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_dead_default_removed",
                    severity="compatible",
                    bump="patch",
                    target=f"inputs.{name}",
                    message=f"Dead 'default:' removed from already-required input '{name}'",
                )
            )
        elif b_in.has_default != h_in.has_default or b_in.default != h_in.default:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_default_changed",
                    severity="compatible",
                    bump="patch",
                    target=f"inputs.{name}",
                    message=f"Input '{name}' default changed from {b_in.default!r} to {h_in.default!r}",
                )
            )
        if b_in.description != h_in.description:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="input_description_changed",
                    severity="compatible",
                    bump="patch",
                    target=f"inputs.{name}",
                    message=f"Input '{name}' description updated",
                )
            )

    # Outputs
    for name in sorted(set(base.outputs) - set(head.outputs)):
        out.append(
            ContractChange(
                callee_id=cid,
                kind="output_removed",
                severity="breaking",
                bump="major",
                target=f"outputs.{name}",
                message=f"Output '{name}' was removed",
            )
        )
    for name in sorted(set(head.outputs) - set(base.outputs)):
        out.append(
            ContractChange(
                callee_id=cid,
                kind="output_added",
                severity="additive",
                bump="minor",
                target=f"outputs.{name}",
                message=f"Output '{name}' was added",
            )
        )
    for name in sorted(set(base.outputs) & set(head.outputs)):
        if base.outputs[name].description != head.outputs[name].description:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="output_description_changed",
                    severity="compatible",
                    bump="patch",
                    target=f"outputs.{name}",
                    message=f"Output '{name}' description updated",
                )
            )

    # Secrets (removing/renaming even an optional secret is breaking under FR-6(b)!)
    for name in sorted(set(base.secrets) - set(head.secrets)):
        out.append(
            ContractChange(
                callee_id=cid,
                kind="secret_removed",
                severity="breaking",
                bump="major",
                target=f"secrets.{name}",
                message=f"Secret '{name}' was removed (breaks callers passing it explicitly)",
            )
        )
    for name in sorted(set(head.secrets) - set(base.secrets)):
        h_sec = head.secrets[name]
        if h_sec.required:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="secret_added_required",
                    severity="breaking",
                    bump="major",
                    target=f"secrets.{name}",
                    message=f"New required secret '{name}' was added",
                )
            )
        else:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="secret_added_optional",
                    severity="additive",
                    bump="minor",
                    target=f"secrets.{name}",
                    message=f"New optional secret '{name}' was added",
                )
            )
    for name in sorted(set(base.secrets) & set(head.secrets)):
        b_sec, h_sec = base.secrets[name], head.secrets[name]
        if not b_sec.required and h_sec.required:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="secret_required_added",
                    severity="breaking",
                    bump="major",
                    target=f"secrets.{name}",
                    message=f"Optional secret '{name}' became required",
                )
            )
        elif b_sec.required and not h_sec.required:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="secret_required_removed",
                    severity="additive",
                    bump="minor",
                    target=f"secrets.{name}",
                    message=f"Required secret '{name}' became optional",
                )
            )
        if b_sec.description != h_sec.description:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="secret_description_changed",
                    severity="compatible",
                    bump="patch",
                    target=f"secrets.{name}",
                    message=f"Secret '{name}' description updated",
                )
            )

    # Transitive effective permissions (factoring `__all__` wildcard into every scope rank)
    all_scopes = sorted(set(base.transitive_permissions) | set(head.transitive_permissions))
    for scope in all_scopes:
        b_wild_lvl = base.transitive_permissions.get("__all__", "none")
        b_scope_lvl = base.transitive_permissions.get(scope, "none")
        b_wild_rank = PERM_RANK.get(b_wild_lvl, 0)
        b_scope_rank = PERM_RANK.get(b_scope_lvl, 0)
        b_rank = max(b_scope_rank, b_wild_rank)
        b_lvl = b_wild_lvl if (b_wild_rank >= b_scope_rank and b_wild_rank > 0) else b_scope_lvl

        h_wild_lvl = head.transitive_permissions.get("__all__", "none")
        h_scope_lvl = head.transitive_permissions.get(scope, "none")
        h_wild_rank = PERM_RANK.get(h_wild_lvl, 0)
        h_scope_rank = PERM_RANK.get(h_scope_lvl, 0)
        h_rank = max(h_scope_rank, h_wild_rank)
        h_lvl = h_wild_lvl if (h_wild_rank >= h_scope_rank and h_wild_rank > 0) else h_scope_lvl

        if h_rank > b_rank:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="permission_increased",
                    severity="breaking",
                    bump="major",
                    target=f"permissions.{scope}",
                    message=f"Transitive permission '{scope}' increased from '{b_lvl}' to '{h_lvl}'",
                    metadata={"req_level": h_lvl},
                )
            )
        elif h_rank < b_rank:
            out.append(
                ContractChange(
                    callee_id=cid,
                    kind="permission_reduced",
                    severity="compatible",
                    bump="patch",
                    target=f"permissions.{scope}",
                    message=f"Transitive permission '{scope}' reduced from '{b_lvl}' to '{h_lvl}'",
                )
            )


def _recommended_bump(changes: list[ContractChange]) -> BumpLevel:
    if any(c.severity == "breaking" for c in changes):
        return "major"
    if any(c.severity == "additive" for c in changes):
        return "minor"
    if any(c.severity == "compatible" for c in changes):
        return "patch"
    return "none"


def diff_contracts(
    base_callees: dict[str, CalleeContract],
    head_callees: dict[str, CalleeContract],
) -> DiffResult:
    """Compare `base` and `head` callee contracts and classify semver bump (FR-10)."""
    changes: list[ContractChange] = []
    for cid in sorted(set(base_callees) - set(head_callees)):
        changes.append(
            ContractChange(
                callee_id=cid,
                kind="callee_removed",
                severity="breaking",
                bump="major",
                target=cid,
                message=f"Reusable workflow '{cid}' was removed",
            )
        )
    for cid in sorted(set(head_callees) - set(base_callees)):
        changes.append(
            ContractChange(
                callee_id=cid,
                kind="callee_added",
                severity="additive",
                bump="minor",
                target=cid,
                message=f"Reusable workflow '{cid}' was added",
            )
        )
    for cid in sorted(set(base_callees) & set(head_callees)):
        _diff_single(base_callees[cid], head_callees[cid], changes)

    changes.sort(key=lambda c: (c.callee_id, _SEV_ORDER[c.severity], c.target, c.kind))
    return DiffResult(changes=changes, recommended_bump=_recommended_bump(changes))


def _caller_impact_reason(inv: CallerInvocation, change: ContractChange) -> str | None:
    if change.severity != "breaking":
        return None
    name = change.target.split(".", 1)[1] if "." in change.target else change.target
    if change.kind == "callee_removed":
        return change.message
    if change.kind == "input_removed" and name in inv.with_args:
        return f"passes removed input '{name}'"
    if change.kind in {"input_added_required", "input_required_added"} and name not in inv.with_args:
        return f"omits newly required input '{name}'"
    if change.kind == "input_type_narrowed" and name in inv.with_args:
        return f"passes input '{name}' whose type may conflict ({change.message})"
    if change.kind == "output_removed":
        return f"calls callee removing output '{name}'"
    if change.kind == "secret_removed" and inv.secrets_mode == "explicit" and name in inv.secrets_map:
        return f"explicitly passes removed secret '{name}'"
    if change.kind in {"secret_added_required", "secret_required_added"}:
        if inv.secrets_mode != "inherit" and name not in inv.secrets_map:
            return f"omits newly required secret '{name}'"
    if change.kind == "permission_increased" and inv.effective_permissions is not None:
        req_level = str(change.metadata.get("req_level", "write"))
        if perm_missing(inv.effective_permissions, {name: req_level}):
            return f"caller effective permissions lack '{name}: {req_level}'"
    return None


def compute_blast_radius(
    changes: list[ContractChange],
    callers: list[CallerInvocation],
    affected_channel: str | None = None,
) -> list[ImpactItem]:
    """Identify every downstream caller affected by breaking contract changes (FR-11)."""
    impacts: list[ImpactItem] = []
    for change in changes:
        if change.severity != "breaking":
            continue
        for inv in callers:
            if inv.resolve_target_id() != change.callee_id:
                continue
            reason = _caller_impact_reason(inv, change)
            if reason is None:
                continue
            pinned_ref = inv.parsed_uses.ref if inv.parsed_uses is not None else ""
            on_chan = (pinned_ref == affected_channel) if affected_channel else None
            impacts.append(
                ImpactItem(
                    repo=inv.repo,
                    file=inv.file,
                    job_id=inv.job_id,
                    uses=inv.uses,
                    pinned_ref=pinned_ref,
                    on_affected_channel=on_chan,
                    change_kind=change.kind,
                    target=change.target,
                    reason=reason,
                )
            )
    impacts.sort(key=lambda i: (i.repo, i.file, i.job_id, i.target, i.change_kind))
    return impacts
